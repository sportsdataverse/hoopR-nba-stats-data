"""Section-9.3 gate: diff staged v3 seasons against legacy + the raw store.

For every requested END-year season, one build finding plus the two comparable
families:

``build``
    The backfill's persisted per-season summary
    (``nba_build_summary_{E}.json``): DIFF when any indexed game failed to
    build, MISSING_SUMMARY when the season was never built (or was built by a
    version that didn't record one). The parquets can't answer this -- a game
    that raised is simply absent from them -- so an unread summary is the
    difference between "0 games failed" and "nobody counted".

``build_empty``
    DIFF for a season whose summary passes every ``build`` check but records
    0 games built. Its own family so that ``--allow-diff SEASON:build_empty``
    explains an empty season without also waiving failed games, a stale or
    unpinned engine, or an unlocked sdv-py (all ``build``). A season that built
    no game and failed some gets both a ``build`` and a ``build_empty`` DIFF, so
    it needs both waivers.

``schedule``
    Staged ``nba_schedule_{E}.parquet`` vs legacy
    ``nba_stats/schedules/parquet/schedule_{E}.parquet`` (a family RETIRED
    2026-09-30, so today every season takes the no-legacy path): game counts,
    game-id set symmetric difference, and per-game home/away score
    reconciliation. Both the set diff and the score reconciliation are
    **core-to-core** (game-id type digit in {2, 4}): legacy non-core games are
    reported as *explained* exclusions and staged non-core games (preseason /
    all-star / play-in / NBA Cup, which the backfill now compiles) are reported
    as ``staged_noncore``. Neither is ever a diff -- only a core game present on
    one side and absent on the other, or a core score disagreement, is.

``play_by_play``
    Staged ``nba_play_by_play_{E}.parquet`` vs legacy
    ``play_by_play_{E-1}-{yy}.parquet`` game-id sets, plus a final-score
    reconciliation of the staged pbp (max ``score_home``/``score_away`` per
    game) against the staged schedule.

Seasons with **no legacy counterpart** (pbp 2023+; any missing legacy file)
are validated against the raw store instead: staged games vs captured
``playbyplayv3/{E}/*.json`` files, and a min-events-per-game floor.

Exit is nonzero when any season/family verdict is DIFF (unexplained).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Optional, Union

import polars as pl

#: v3 scope: regular season (2) + playoffs (4). Other game-id type digits
#: (1=preseason, 3=all-star, 5=play-in, 6=IST) are explained exclusions.
CORE_TYPE_DIGITS = frozenset({"2", "4"})

MIN_EVENTS_PER_GAME = 1


def _ids(df: pl.DataFrame, col: str = "game_id") -> set[str]:
    if col not in df.columns:
        return set()
    return {str(v).zfill(10) for v in df[col].cast(pl.Utf8).drop_nulls().unique().to_list()}


def core_ids(ids: "set[str]") -> "set[str]":
    """Subset of ids whose game-type digit is in the v3 scope."""
    return {g for g in ids if len(g) >= 3 and g[2] in CORE_TYPE_DIGITS}


def legacy_schedule_path(repo_root: Union[str, Path], season_end: int) -> Path:
    """The retired (R-produced) legacy season schedule, END-year named.

    The whole ``schedules/parquet/schedule_{E}`` family was retired 2026-09-30,
    so this path no longer exists: :func:`run_gate` reads it as ``None`` and
    :func:`gate_schedule` reports ``NO_LEGACY`` (staged games vs raw captures),
    which is not a failing verdict.
    """
    return (
        Path(repo_root) / "nba_stats" / "schedules" / "parquet" / f"schedule_{season_end}.parquet"
    )


def legacy_pbp_path(repo_root: Union[str, Path], season_end: int) -> Path:
    """The archived R-era v2 play-by-play (``play_by_play_v2_{END}``; was ``play_by_play_{span}``).

    Built from the ``playbyplayv2`` endpoint (v2 columns), so it is distinct from the
    v3 ``nba_play_by_play_{END}`` on ``nba_stats_pbp``. No release tag carries it, so it
    lives in ``archive/`` outside the tag-keyed ``nba_stats/{key}/`` tree (2026-09-30).
    """
    return (
        Path(repo_root) / "archive" / "nba_stats_pbp_v2" / f"play_by_play_v2_{season_end}.parquet"
    )


def legacy_schedule_scores(df: pl.DataFrame) -> pl.DataFrame:
    """``game_id, home_pts, away_pts`` from the legacy (R-produced) schedule."""
    return df.select(
        pl.col("game_id").cast(pl.Utf8).str.zfill(10),
        pl.col("home_team_score").cast(pl.Int64, strict=False).alias("home_pts"),
        pl.col("away_team_score").cast(pl.Int64, strict=False).alias("away_pts"),
    )


def staged_schedule_scores(df: pl.DataFrame) -> pl.DataFrame:
    return df.select(
        pl.col("game_id").cast(pl.Utf8).str.zfill(10),
        pl.col("home_pts").cast(pl.Int64, strict=False),
        pl.col("away_pts").cast(pl.Int64, strict=False),
    )


def pbp_final_scores(df: pl.DataFrame) -> pl.DataFrame:
    """Per-game final score from staged pbp (max running score per game)."""
    if not {"game_id", "score_home", "score_away"} <= set(df.columns):
        return pl.DataFrame(schema={"game_id": pl.Utf8, "home_pts": pl.Int64, "away_pts": pl.Int64})
    return (
        df.select(
            pl.col("game_id").cast(pl.Utf8).str.zfill(10),
            pl.col("score_home").cast(pl.Int64, strict=False),
            pl.col("score_away").cast(pl.Int64, strict=False),
        )
        .group_by("game_id")
        .agg(
            pl.col("score_home").max().alias("home_pts"),
            pl.col("score_away").max().alias("away_pts"),
        )
    )


def core_only(df: pl.DataFrame) -> pl.DataFrame:
    """Rows whose (zero-filled) ``game_id`` type digit is in the v3 scope."""
    return df.filter(pl.col("game_id").str.slice(2, 1).is_in(list(CORE_TYPE_DIGITS)))


def compare_scores(a: pl.DataFrame, b: pl.DataFrame) -> "tuple[int, int, list[str]]":
    """(games compared, mismatches, sample mismatched ids) on the id overlap.

    Only rows where both sides carry both scores are compared -- a null score
    is a coverage note, not a mismatch.
    """
    j = a.join(b, on="game_id", how="inner", suffix="_b")
    j = j.filter(
        pl.col("home_pts").is_not_null()
        & pl.col("away_pts").is_not_null()
        & pl.col("home_pts_b").is_not_null()
        & pl.col("away_pts_b").is_not_null()
    )
    bad = j.filter(
        (pl.col("home_pts") != pl.col("home_pts_b")) | (pl.col("away_pts") != pl.col("away_pts_b"))
    )
    return j.height, bad.height, bad["game_id"].head(5).to_list()


def _finding(season: int, family: str, verdict: str, detail: str) -> dict[str, Any]:
    return {"season": season, "family": family, "verdict": verdict, "detail": detail}


def gate_build(
    season: int,
    summary: Optional[dict[str, Any]],
    *,
    key: str,
    unlocked: Optional[str] = None,
) -> dict[str, Any]:
    """One season's build-family finding: did every indexed game build, with this engine?

    The parquets cannot answer this -- a game that raised mid-build simply isn't
    in them, which is indistinguishable from a game that was never scheduled. So
    the gate reads the backfill's persisted per-season summary
    (:func:`~nba_data_build.v3_backfill.read_summary`) and fails the season when
    any game failed. A season with **no** summary is unverified, not fine.

    The summary must also record *key*, the installed sdv-py's
    :func:`~nba_data_build.cache_guard.cache_key`, and a pinned identity: a season
    staged by another engine (or before summaries carried a key), or by a local
    checkout, is ``DIFF`` -- so the cutover, which runs this gate, never publishes
    it beside seasons the current engine built. Matching the installed engine is
    not enough when that engine is stale: *unlocked* (from
    :func:`~nba_data_build.cache_guard.lock_problem`) makes every season ``DIFF``
    unless the installed sdv-py is the git commit ``uv.lock`` pins.

    A season that passes all of that but built no game (``games_processed == 0``)
    is reported under its own family, ``build_empty`` (``DIFF``), so the
    allowlist key ``SEASON:build_empty`` waives only that case.

    Args:
        season: END-year season.
        summary: The season's build summary dict, or ``None`` when absent.
        key: The installed sdv-py's cache key.
        unlocked: Why the installed sdv-py is not the locked one, or ``None``.

    Returns:
        A ``build`` finding whose verdict is ``OK`` / ``DIFF`` / ``MISSING_SUMMARY``,
        or a ``build_empty`` ``DIFF``.
    """
    if summary is None:
        return _finding(
            season,
            "build",
            "MISSING_SUMMARY",
            f"no nba_build_summary_{season}.json -- rerun the backfill for this season",
        )
    failed = int(summary.get("games_failed") or 0)
    detail = (
        f"games_indexed={summary.get('games_indexed')} "
        f"games_failed={failed} "
        f"games_uncaptured={summary.get('games_uncaptured')} "
        f"games_no_pbp={summary.get('games_no_pbp')} "
        f"games_processed={summary.get('games_processed')}"
    )
    if failed:
        detail += f" failed_sample={summary.get('failed_sample')}"
    if unlocked:
        detail = f"{unlocked} (or --allow-unlocked-sdv); {detail}"
        return _finding(season, "build", "DIFF", detail)
    staged_key = summary.get("cache_key")
    if staged_key != key:
        detail = (
            f"staged by sdv-py {staged_key}, installed is {key} -- rerun the backfill for "
            f"this season (--rebuild -s {season} -e {season}); {detail}"
        )
        return _finding(season, "build", "DIFF", detail)
    if summary.get("sdv_pinned") is not True:
        detail = (
            f"staged by an unpinned sdv-py ({staged_key}: no commit or archive hash) -- rerun "
            f"the backfill for this season from a locked install; {detail}"
        )
        return _finding(season, "build", "DIFF", detail)
    if not failed and int(summary.get("games_processed") or 0) == 0:
        # A season that built no game can read green everywhere else: with no legacy
        # file, the schedule and pbp checks compare against raw captures, which pass
        # when nothing in scope was captured (or only empty-play placeholders were),
        # and the cutover drops empty families before publishing. Only an explained
        # --allow-diff SEASON:build_empty passes it; every other build check passed
        # to reach here, so that key waives nothing else.
        detail = (
            f"0 games built -- check the raw store for this season, or explain it with "
            f"--allow-diff {season}:build_empty; {detail}"
        )
        return _finding(season, "build_empty", "DIFF", detail)
    return _finding(season, "build", "DIFF" if failed else "OK", detail)


def gate_build_empty_with_failures(season: int, summary: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """The ``build_empty`` finding for a season that built no game AND failed some.

    :func:`gate_build` reports such a season under ``build`` (its failed games), so a
    ``SEASON:build`` waiver alone would pass a season that built nothing. This second
    finding makes it need ``SEASON:build_empty`` too. ``None`` when the season built a
    game, failed none (``gate_build`` then reports ``build_empty`` itself), or has no
    summary.
    """
    if summary is None:
        return None
    failed = int(summary.get("games_failed") or 0)
    if not failed or int(summary.get("games_processed") or 0) != 0:
        return None
    return _finding(
        season,
        "build_empty",
        "DIFF",
        f"0 games built ({failed} failed) -- a {season}:build waiver explains the failures only; "
        f"explain the empty season with --allow-diff {season}:build_empty",
    )


def gate_schedule(
    season: int,
    staged: Optional[pl.DataFrame],
    legacy: Optional[pl.DataFrame],
    raw_game_count: Optional[int],
) -> dict[str, Any]:
    """One season's schedule-family finding."""
    if staged is None:
        return _finding(season, "schedule", "MISSING_STAGED", "staged parquet absent")
    staged_set = _ids(staged)
    if legacy is None:
        detail = f"staged_games={len(staged_set)} raw_pbp_files={raw_game_count}"
        return _finding(season, "schedule", "NO_LEGACY", detail)
    legacy_all = _ids(legacy)
    legacy_core = core_ids(legacy_all)
    explained = len(legacy_all) - len(legacy_core)
    staged_core = core_ids(staged_set)
    missing = sorted(legacy_core - staged_set)
    extra = sorted(staged_core - legacy_core)
    # Core-to-core here too: v3's non-core scores come from ``scheduleleaguev2``
    # and legacy's from the R gamelog chain, so a non-core disagreement is a
    # cross-source note, not a v3 regression -- it must not set the verdict.
    n_cmp, n_bad, bad_ids = compare_scores(
        core_only(staged_schedule_scores(staged)), core_only(legacy_schedule_scores(legacy))
    )
    detail = (
        f"staged={len(staged_set)} staged_noncore={len(staged_set) - len(staged_core)} "
        f"legacy_core={len(legacy_core)} "
        f"legacy_excluded_noncore={explained} missing_in_v3={len(missing)} "
        f"extra_in_v3={len(extra)} scores_compared={n_cmp} score_mismatch={n_bad}"
    )
    if missing:
        detail += f" missing_sample={missing[:5]}"
    if extra:
        detail += f" extra_sample={extra[:5]}"
    if n_bad:
        detail += f" mismatch_sample={bad_ids}"
    verdict = "OK" if not missing and not extra and n_bad == 0 else "DIFF"
    return _finding(season, "schedule", verdict, detail)


def gate_pbp(
    season: int,
    staged_pbp: Optional[pl.DataFrame],
    staged_sched: Optional[pl.DataFrame],
    legacy_pbp: Optional[pl.DataFrame],
    raw_ids: "Optional[set[str]]",
) -> dict[str, Any]:
    """One season's pbp-family finding."""
    if staged_pbp is None:
        return _finding(season, "play_by_play", "MISSING_STAGED", "staged parquet absent")
    staged_games = _ids(staged_pbp)
    events_per_game = (
        staged_pbp.group_by(pl.col("game_id").cast(pl.Utf8)).agg(pl.len())["len"]
        if "game_id" in staged_pbp.columns and staged_pbp.height
        else pl.Series([], dtype=pl.UInt32)
    )
    min_events = int(events_per_game.min()) if len(events_per_game) else 0

    # Internal consistency: staged pbp final scores vs staged schedule scores.
    n_cmp = n_bad = 0
    bad_ids: list[str] = []
    if staged_sched is not None:
        n_cmp, n_bad, bad_ids = compare_scores(
            pbp_final_scores(staged_pbp), staged_schedule_scores(staged_sched)
        )

    if legacy_pbp is not None:
        legacy_core = core_ids(_ids(legacy_pbp))
        staged_core = core_ids(staged_games)
        missing = sorted(legacy_core - staged_games)
        extra = sorted(staged_core - legacy_core)
        detail = (
            f"staged_games={len(staged_games)} "
            f"staged_noncore={len(staged_games) - len(staged_core)} "
            f"legacy_core_games={len(legacy_core)} "
            f"missing_in_v3={len(missing)} extra_in_v3={len(extra)} "
            f"min_events={min_events} scores_vs_sched={n_cmp} score_mismatch={n_bad}"
        )
        if missing:
            detail += f" missing_sample={missing[:5]}"
        if extra:
            detail += f" extra_sample={extra[:5]}"
        if n_bad:
            detail += f" mismatch_sample={bad_ids}"
        ok = not missing and not extra and n_bad == 0 and min_events >= MIN_EVENTS_PER_GAME
        return _finding(season, "play_by_play", "OK" if ok else "DIFF", detail)

    # No legacy: validate against the raw store (games/season, events/game).
    raw_ids = raw_ids or set()
    # Core-to-core, like every other check here: a non-core capture with no pbp (the
    # NBA Cup final placeholder 006..., a preseason game before 2010-11) is reported,
    # never a diff.
    uncompiled = sorted(core_ids(raw_ids) - staged_games)
    noncore_uncompiled = len(raw_ids - staged_games) - len(uncompiled)
    phantom = sorted(staged_games - raw_ids)
    detail = (
        f"staged_games={len(staged_games)} raw_captured={len(raw_ids)} "
        f"uncompiled={len(uncompiled)} noncore_uncompiled={noncore_uncompiled} "
        f"phantom={len(phantom)} min_events={min_events} "
        f"scores_vs_sched={n_cmp} score_mismatch={n_bad}"
    )
    if uncompiled:
        detail += f" uncompiled_sample={uncompiled[:5]}"
    if phantom:
        detail += f" phantom_sample={phantom[:5]}"
    ok = (
        not uncompiled
        and not phantom
        and n_bad == 0
        and (min_events >= MIN_EVENTS_PER_GAME or not staged_games)
    )
    return _finding(season, "play_by_play", "NO_LEGACY_OK" if ok else "DIFF", detail)


def _read_optional(path: Path) -> Optional[pl.DataFrame]:
    return pl.read_parquet(path) if path.exists() else None


def raw_captured_ids(raw_root: Union[str, Path], season_end: int) -> "set[str]":
    d = Path(raw_root) / "nba_stats" / "json" / "playbyplayv3" / str(season_end)
    if not d.is_dir():
        return set()
    return {p.stem[:10] for p in d.glob("*.json")}


def run_gate(
    seasons: "list[int]",
    staging: Union[str, Path],
    repo_root: Union[str, Path],
    raw_root: Union[str, Path],
    *,
    allow_unlocked: bool = False,
) -> "tuple[list[dict[str, Any]], int]":
    """Gate every season; returns (findings, exit_code).

    ``allow_unlocked`` skips the check that the installed sdv-py is the ``uv.lock``
    commit (:func:`~nba_data_build.cache_guard.lock_problem`); the staged-key check
    still runs.
    """
    from . import cache_guard
    from .v3_backfill import read_summary, season_paths

    key = cache_guard.cache_key()
    unlocked = None if allow_unlocked else cache_guard.lock_problem()
    findings: list[dict[str, Any]] = []
    for season in seasons:
        paths = season_paths(staging, season)
        staged_sched = _read_optional(paths["schedule"])
        staged_pbp = _read_optional(paths["play_by_play"])
        raw_ids = raw_captured_ids(raw_root, season)
        summary = read_summary(staging, season)
        findings.append(gate_build(season, summary, key=key, unlocked=unlocked))
        empty_with_failures = gate_build_empty_with_failures(season, summary)
        if empty_with_failures is not None:
            findings.append(empty_with_failures)
        findings.append(
            gate_schedule(
                season,
                staged_sched,
                _read_optional(legacy_schedule_path(repo_root, season)),
                len(raw_ids) or None,
            )
        )
        findings.append(
            gate_pbp(
                season,
                staged_pbp,
                staged_sched,
                _read_optional(legacy_pbp_path(repo_root, season)),
                raw_ids,
            )
        )
    bad = {"DIFF", "MISSING_STAGED", "MISSING_SUMMARY"}
    exit_code = 1 if any(f["verdict"] in bad for f in findings) else 0
    return findings, exit_code


def main(argv: Optional[list[str]] = None) -> int:
    """CLI: ``python -m nba_data_build.v3_gate -s 1997 -e 2026``."""
    ap = argparse.ArgumentParser(
        prog="nba_data_build.v3_gate",
        description="Program V section-9.3 gate: staged v3 vs legacy + raw store.",
    )
    ap.add_argument("-s", "--start-season", type=int, default=1997)
    ap.add_argument("-e", "--end-season", type=int, default=2026)
    ap.add_argument("--staging", default=None, help="default: {repo}/v3_staging")
    ap.add_argument("--repo-root", default=None)
    ap.add_argument("--raw-root", default=None, help="default: sibling hoopR-nba-stats-raw")
    ap.add_argument(
        "--allow-unlocked-sdv",
        action="store_true",
        help="do not require the installed sportsdataverse-py to be the uv.lock commit",
    )
    args = ap.parse_args(argv)

    from .v3_backfill import repo_root_default

    repo = Path(args.repo_root) if args.repo_root else repo_root_default()
    staging = Path(args.staging) if args.staging else repo / "v3_staging"
    raw_root = Path(args.raw_root) if args.raw_root else repo.parent / "hoopR-nba-stats-raw"

    seasons = list(range(args.start_season, args.end_season + 1))
    findings, exit_code = run_gate(
        seasons, staging, repo, raw_root, allow_unlocked=args.allow_unlocked_sdv
    )
    print(f"{'season':>6} {'family':<14} {'verdict':<14} detail")
    for f in findings:
        print(f"{f['season']:>6} {f['family']:<14} {f['verdict']:<14} {f['detail']}")
    print(f"gate: {'FAIL' if exit_code else 'PASS'} ({len(findings)} findings)")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
