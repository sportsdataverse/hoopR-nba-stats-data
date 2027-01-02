"""CLI entrypoint for nba_model_publish.

Usage::

    python -m nba_model_publish impact \\
        --seasons 1997:2026 \\
        --out out/impact \\
        [--lineup-source auto] \\
        [--cache-dir /data/nba_possessions] \\
        [--tag nba_player_impact] \\
        [--repo sportsdataverse/sportsdataverse-data] \\
        [--publish] [--dry-run]

    python -m nba_model_publish upload \\
        --dir out/impact \\
        --tag impact-staging \\
        [--pattern "*.parquet"] \\
        [--repo sportsdataverse/sportsdataverse-data] \\
        [--dry-run]

``impact`` compiles each season's possessions (cached + resumable via the
per-game parquet cache), runs the impact model suite, and writes one
``nba_player_impact_{season}.parquet`` per season plus a model-card sidecar.
Requires live stats.nba.com access (droplet + proxy host — cloud IPs hang).

**Publishing is opt-in.** ``impact`` builds only unless ``--publish`` is
passed; ``--dry-run`` plans the uploads without performing them and wins over
``--publish`` when both are given. This matches
``nba_data_build.leaguedash_cli``. The daily droplet cron and the runbook
recovery lines pass ``--publish`` explicitly — see
``scripts/P0_DROPLET_RUNBOOK.md``.

``upload`` publishes an already-built directory to a staging tag without
recomputation. It cannot replace the canonical impact tag. With
``--dry-run`` it is fully network-free (hermetic).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from nba_data_build.publish import upload_artifacts

from . import gates
from .gates import check_publish_floors

_REPO_DEFAULT = "sportsdataverse/sportsdataverse-data"

_IMPACT_RELEASE_NOTES = (
    "NBA player-impact model outputs (RAPM / adj-RAPM / SPM / BPM / DARKO / WAR; "
    "one parquet per season, one row per player-season-season_type (Regular "
    "Season + Playoffs; PlayIn excluded); stats.nba.com-sourced; Python-built "
    "by hoopR-nba-stats-data/python/nba_model_publish)."
)


_CURRENT_RELEASE_NOTES = (
    "NBA current impact (BB-D39): each player's expected offense / defense impact per 100 "
    "possessions as of opening night, every 7 days after and (season in progress) the latest "
    "game day and the day after it, from the games before the date only (box prior v2 plus a Kalman-filtered "
    "deviation; sportsdataverse nba_current_impact). Zero is league average: on each date the ratings average "
    "zero over the possessions of the 365 days before it. "
    "One parquet per season, one row per player per as-of date; Python-built by "
    "hoopR-nba-stats-data/python/nba_model_publish."
)


def _parse_seasons(spec: str) -> list[int]:
    """Parse a ``"start:end"`` (inclusive) or single ``"year"`` season spec.

    Args:
        spec: Either ``"2022:2024"`` (inclusive range) or a single ``"2023"``.

    Returns:
        Ascending list of seasons.

    Raises:
        argparse.ArgumentTypeError: On malformed input or an inverted range.
    """
    try:
        if ":" in spec:
            lo_s, hi_s = spec.split(":", 1)
            lo, hi = int(lo_s), int(hi_s)
        else:
            lo = hi = int(spec)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"invalid --seasons {spec!r}: expected 'YYYY' or 'YYYY:YYYY'"
        ) from exc
    if hi < lo:
        raise argparse.ArgumentTypeError(
            f"invalid --seasons {spec!r}: end {hi} precedes start {lo}"
        )
    return list(range(lo, hi + 1))


SEASON_TYPES: tuple[str, ...] = ("Regular Season", "Playoffs")


def _parse_season_types(spec: str) -> list[str]:
    """Comma-separated stats.nba.com SeasonType strings -> validated list.

    Only "Regular Season" and "Playoffs" are supported. "PlayIn" is a real
    third SeasonType (2020+, ~4-6 games/yr) but is deliberately out of scope --
    see docs/superpowers/specs/2026-07-17-nba-player-impact-playoffs-design.md.

    Args:
        spec: e.g. ``"Regular Season,Playoffs"``.

    Returns:
        Season types in canonical build order (RS before PO).

    Raises:
        argparse.ArgumentTypeError: On an unknown or empty season type, or on
            "Playoffs" without "Regular Season" (see below).
    """
    parts = [p.strip() for p in spec.split(",") if p.strip()]
    if not parts:
        raise argparse.ArgumentTypeError("--season-types must not be empty")
    unknown = [p for p in parts if p not in SEASON_TYPES]
    if unknown:
        raise argparse.ArgumentTypeError(
            f"invalid --season-types {unknown!r}: expected any of {list(SEASON_TYPES)}"
        )
    # canonical order: the PO pass reuses fitted values from the RS pass
    canonical = [t for t in SEASON_TYPES if t in parts]
    if "Playoffs" in canonical and "Regular Season" not in canonical:
        # A Playoffs pass structurally cannot run alone: it reuses the SPM
        # `coef` and `pts_per_win` fitted by the Regular Season pass in the
        # same invocation. Without RS, the builder hits a bare
        # `assert coef is not None` deep in the build -- and asserts vanish
        # under `python -O`, which would let coef=None reach nba_spm instead
        # of failing loudly. Reject this here, at parse time, where the
        # error is clear and unconditional.
        raise argparse.ArgumentTypeError(
            "--season-types 'Playoffs' requires 'Regular Season' in the same "
            "run: the Playoffs pass reuses the SPM coef and pts_per_win fitted "
            "by the Regular Season pass, so it cannot run alone. Pass "
            "'Regular Season,Playoffs' (or 'Regular Season' alone)."
        )
    return canonical


def _add_repo_dry(p: argparse.ArgumentParser) -> None:
    """Attach the shared ``--repo`` + ``--dry-run`` options to a subparser."""
    p.add_argument(
        "--repo",
        default=_REPO_DEFAULT,
        help="Target GitHub repository (owner/name).",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Build/plan but do not upload.",
    )


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="nba_model_publish")
    sub = ap.add_subparsers(dest="cmd", required=True)

    imp = sub.add_parser(
        "impact",
        help="Build + upload per-season NBA player-impact tables (RAPM/adj-RAPM/SPM/BPM/DARKO/WAR).",
    )
    imp.add_argument(
        "--seasons",
        required=True,
        type=_parse_seasons,
        help="Season end-years, 2024 = 2023-24. Range 'YYYY:YYYY' (inclusive, "
        "e.g. '1997:2026') or a single 'YYYY'; seasons are built earliest-to-"
        "latest so multi-season priors flow forward.",
    )
    imp.add_argument(
        "--out",
        required=True,
        help="Output directory for nba_player_impact_{season}.parquet files.",
    )
    imp.add_argument(
        "--lineup-source",
        default="auto",
        help="Passed through to compile_nba_season (default 'auto').",
    )
    imp.add_argument(
        "--cache-dir",
        default=None,
        help="Possession per-game parquet cache directory "
        "(default: $SDV_PY_NBA_CACHE_DIR or ~/.sdv_py_nba_cache/possessions).",
    )
    imp.add_argument(
        "--delay-s",
        type=float,
        default=float(os.environ.get("SDV_NBA_DELAY_S", "0.6")),
        help="Sleep between live per-game fetches, seconds "
        "(default: $SDV_NBA_DELAY_S or 0.6). The stats.nba.com request budget "
        "(~250 req/10min) is SHARED with the R daily scraper -- use ~7 for an "
        "unattended multi-season backfill.",
    )
    imp.add_argument(
        "--season-types",
        type=_parse_season_types,
        default=list(SEASON_TYPES),
        help="Comma-separated season types to build "
        '(default: "Regular Season,Playoffs"). Rows are tagged with a '
        "season_type column. Pass 'Regular Season' alone to reproduce a "
        "regular-season-only build for diffing. PlayIn is not supported.",
    )
    imp.add_argument(
        "--replacement-level",
        type=float,
        default=-2.0,
        help="WAR replacement level, points per 100 possessions "
        "(default -2.0, the basketball-reference VORP convention).",
    )
    imp.add_argument(
        "--no-proxy",
        action="store_true",
        help="Fetch stats.nba.com DIRECTLY instead of through the ProxyBonanza pool. "
        "Only correct from a residential IP -- stats.nba.com HANGS (does not error) on "
        "datacenter/cloud IPs, so an unattended/droplet run without a proxy will stall, "
        "not fail loudly. Default: rotate through the pool (PROXY_ENDPOINT/_KEY/_PKG).",
    )
    imp.add_argument(
        "--raw-store-dir",
        default=os.environ.get("SDV_PY_NBA_RAW_JSON_DIR"),
        metavar="DIR_OR_URL",
        help="Read committed hoopR-nba-stats-raw JSON instead of the live API: a local "
        "nba_stats/json checkout OR an http(s):// base such as "
        "https://raw.githubusercontent.com/sportsdataverse/hoopR-nba-stats-raw/main/nba_stats/json "
        "(or a CDN mirror). Removes the ~1GB clone and serves every season-level "
        "surface from the committed tree -- per-game payloads, game discovery, "
        "playerindex, biostats, and both the team and player leaguegamelog captures "
        "-- so a cloud runner needs no proxy for a season already in the store. "
        "Defaults to $SDV_PY_NBA_RAW_JSON_DIR.",
    )
    imp.add_argument(
        "--oracle-dir",
        default=None,
        help="Directory holding the published oracle CSVs (rapm_ryan_davis.csv, "
        "*_EPM_data.csv) for the concurrent-validity floors; defaults to "
        "$SDV_PY_NBA_ORACLE_DIR. Absent -> those gates report SKIPPED (never PASS).",
    )
    imp.add_argument(
        "--possessions-from-release",
        action="store_true",
        help="Read each season's possessions from the published nba_stats_possessions release instead of "
        "compiling them game by game. Seconds a season instead of minutes to hours, so a full-history "
        "rebuild fits on a GitHub runner. The nightly default fits this public snapshot with auto "
        "lineups. An explicit lineup override uses the raw compiler.",
    )
    imp.add_argument(
        "--no-history",
        action="store_true",
        help="Do not seed a build that starts after 1997 from the published earlier seasons. The first "
        "season built then has no adj-RAPM prior and null BOBAN columns, and cannot be published.",
    )
    imp.add_argument("--tag", default="nba_player_impact", help="GitHub release tag.")
    imp.add_argument(
        "--publish",
        action="store_true",
        help="Upload the built seasons to --tag. WITHOUT this flag the run builds "
        "only and touches no release -- publishing is opt-in so an ad-hoc or "
        "exploratory build cannot rewrite a live release by accident. The daily "
        "droplet cron passes it (scripts/P0_DROPLET_RUNBOOK.md).",
    )
    _add_repo_dry(imp)

    g = sub.add_parser(
        "gates",
        help="Evaluate the publish floors against a built directory or the published release.",
    )
    g.add_argument("--seasons", default="1997:2026", help="END years, e.g. 2024 or 2024:2026.")
    g.add_argument(
        "--dir", default=None, help="Built artifact directory (default: read the release)."
    )
    g.add_argument("--from-release", action="store_true", help="Read the published release assets.")
    g.add_argument(
        "--oracle-dir", default=None, help="Oracle CSV directory (default $SDV_PY_NBA_ORACLE_DIR)."
    )
    g.add_argument("--json-out", default=None, help="Write the full report JSON here.")

    sc = sub.add_parser(
        "spm-coefficients",
        help="Rebuild the SPM coefficient sidecar from published seasons + the committed raw store.",
    )
    sc.add_argument("--seasons", default="1997:2026", help="END years, e.g. 2024 or 2024:2026.")
    sc.add_argument(
        "--raw-store-dir", required=True, help="Local hoopR-nba-stats-raw checkout (offline)."
    )
    sc.add_argument("--out", required=True, help="Directory to write the sidecar into.")

    sm = sub.add_parser(
        "spm-merge",
        help="Make a built dir's SPM sidecar the canonical one: the release's records + --seasons from the build.",
    )
    sm.add_argument("--dir", required=True, help="Built artifact directory (holds the build's sidecar).")
    sm.add_argument("--seasons", required=True, help="The seasons being PUBLISHED (END years), e.g. 2026.")
    sm.add_argument("--tag", default="nba_player_impact", help="GitHub release tag.")
    sm.add_argument("--repo", default=_REPO_DEFAULT, help="GitHub repo owning the release.")

    cm = sub.add_parser(
        "card-merge",
        help="Make a built dir's model card the canonical one: the release's card + --seasons from the build.",
    )
    cm.add_argument("--dir", required=True, help="Built artifact directory (holds the build's card).")
    cm.add_argument("--seasons", required=True, help="The seasons being PUBLISHED (END years), e.g. 2026.")
    cm.add_argument("--tag", default="nba_player_impact", help="GitHub release tag.")
    cm.add_argument("--repo", default=_REPO_DEFAULT, help="GitHub repo owning the release.")

    da = sub.add_parser(
        "d38-append",
        help="Append a rebuild's BB-D38 columns to the PUBLISHED nba_player_impact seasons (other columns untouched).",
    )
    da.add_argument("--seasons", required=True, type=_parse_seasons, help="END years.")
    da.add_argument("--built", required=True, help="An `impact` build directory of those seasons.")
    da.add_argument("--out", required=True, help="Output directory.")
    da.add_argument("--tag", default="nba_player_impact", help="GitHub release tag.")
    da.add_argument("--publish", action="store_true", help="Upload parquet + rds + csv to --tag.")
    _add_repo_dry(da)

    ci = sub.add_parser(
        "current-impact",
        help="Build (+ upload) the BB-D39 current rating, nba_current_impact_{season}.parquet.",
    )
    ci.add_argument(
        "--seasons", required=True, type=_parse_seasons, help="END years to write, 2007 or later."
    )
    ci.add_argument("--out", required=True, help="Output directory.")
    ci.add_argument("--lineup-source", default="auto", help="Passed to compile_nba_season.")
    ci.add_argument("--cache-dir", default=None, help="Possession per-game parquet cache directory.")
    ci.add_argument(
        "--raw-store-dir",
        default=os.environ.get("SDV_PY_NBA_RAW_JSON_DIR") or None,
        required=not os.environ.get("SDV_PY_NBA_RAW_JSON_DIR"),
        help="Committed hoopR-nba-stats-raw JSON (local dir or http(s) base). Offline only: "
        "a capture missing from the store fails the run (no proxy path).",
    )
    ci.add_argument(
        "--possessions-from-release",
        action="store_true",
        help="Read the published nba_stats_possessions files of --repo instead of compiling every season from "
        "the raw store's per-game captures (an http(s) --raw-store-dir is enough: it serves the season-level "
        "captures and the last game days the release does not hold yet). --cache-dir is not used.",
    )
    ci.add_argument(
        "--stat-memory",
        action="store_true",
        help="Build the per-stat version (prior_informed.py) instead of the published one. For local builds and "
        "--dry-run: --publish is refused until it has passed its 2026-27 test.",
    )
    ci.add_argument("--tag", default="nba_current_impact", help="GitHub release tag.")
    ci.add_argument("--publish", action="store_true", help="Upload the built seasons to --tag.")
    _add_repo_dry(ci)

    # Stages 10-13 (python/nba_model_publish/value_stages.py): offline, opt-in publish.
    for name, help_ in (
        (
            "shot-value",
            "Build (+ upload) nba_shot_value_{season} / nba_shot_xfg_{season} (stage 10).",
        ),
        ("tracking-value", "Build (+ upload) nba_tracking_value_{season} (stage 11)."),
        ("playtype", "Build (+ upload) nba_playtype_{season} (stage 12)."),
        (
            "play-context",
            "Build (+ upload) nba_play_context_{team,player,lineup,shots}_{season} (stage 13).",
        ),
    ):
        vs = sub.add_parser(name, help=help_)
        vs.add_argument(
            "--seasons",
            required=True,
            type=_parse_seasons,
            help="END years, e.g. 2025 or 2016:2026.",
        )
        vs.add_argument(
            "--out",
            required=True,
            help="Output directory (empty, or holding only this stage's files).",
        )
        if name == "shot-value":
            vs.add_argument(
                "--shots-dir",
                default=None,
                help="Committed shots parquet dir (default: this repo's nba_stats/shots/parquet).",
            )
        vs.add_argument(
            "--raw-store-dir",
            default=os.environ.get("SDV_PY_NBA_RAW_JSON_DIR") or None,
            required=not os.environ.get("SDV_PY_NBA_RAW_JSON_DIR"),
            help="Committed hoopR-nba-stats-raw nba_stats/json, a LOCAL checkout (http roots are "
            "refused). Offline only: a capture missing from the store fails the run. shot-value "
            "reads only its game log (game count and shot coverage; required).",
        )
        if name == "play-context":
            vs.add_argument(
                "--lineup-source",
                default="auto",
                help="Passed to compile_nba_season (as stage 01).",
            )
            vs.add_argument(
                "--cache-dir",
                default=None,
                help="Per-game possession cache root (default: $SDV_PY_NBA_CACHE_DIR or "
                "~/.sdv_py_nba_cache); the stage uses its own subdir keyed by the sdv-py commit "
                "and the raw store's last rewrite.",
            )
            vs.add_argument(
                "--lineup-min-poss",
                type=int,
                default=None,
                help="Lineups listed need this many possessions (default 50).",
            )
        vs.add_argument(
            "--allow-partial",
            action="store_true",
            help="Exempt the newest requested season from the row floors (the in-season nightly).",
        )
        vs.add_argument(
            "--tag", default=None, help="GitHub release tag (default: the stage's own)."
        )
        vs.add_argument(
            "--publish", action="store_true", help="Upload the built seasons + card to --tag."
        )
        _add_repo_dry(vs)

    # Stage 14 (python/nba_model_publish/game_stints.py): reads the published releases, opt-in publish.
    gs = sub.add_parser(
        "game-stints",
        help="Build (+ upload) per-game player stints, lineup units and on/off, "
        "nba_game_{stints,units,on_off}_{season} (stage 14).",
    )
    gs.add_argument(
        "--seasons",
        required=True,
        type=_parse_seasons,
        help="END years, 1997 or later, e.g. 2026 or 2016:2026.",
    )
    gs.add_argument("--out", required=True, help="Output directory, empty or not there yet.")
    gs.add_argument(
        "--publish",
        action="store_true",
        help="Upload every built season to its table's release tag (new tags: the first publish is the owner's call).",
    )
    _add_repo_dry(gs)

    # Stages 15 to 17 (best_stretches.py, college_to_pro.py, timeout_habits.py): whole-history tables, opt-in publish.
    for name, text in (
        ("best-stretches", "Rate every NBA player over one to five straight seasons (stage 15)."),
        ("college-to-pro", "Link men's college seasons to the NBA draft and careers (stage 16)."),
        ("timeout-habits", "How each NBA team and coach uses timeouts, by season (stage 17)."),
    ):
        wh = sub.add_parser(name, help=text)
        wh.add_argument("--out", required=True, help="Output directory.")
        wh.add_argument(
            "--inputs", required=True, help="Download folder; files already there are not fetched again."
        )
        wh.add_argument(
            "--last-season", type=int, default=None, help="Last END year (default: the last finished season)."
        )
        wh.add_argument("--publish", action="store_true", help="Upload the table and its card.")
        _add_repo_dry(wh)

    up = sub.add_parser(
        "upload",
        help="Upload an already-built artifact directory to a release (no recompute; --dry-run is fully network-free).",
    )
    up.add_argument(
        "--dir",
        required=True,
        dest="artifacts_dir",
        help="Directory containing the built artifacts.",
    )
    up.add_argument("--tag", required=True, help="GitHub release tag.")
    up.add_argument(
        "--pattern",
        default="*.parquet",
        help="Glob (relative to --dir) selecting the assets to upload.",
    )
    _add_repo_dry(up)

    return ap


def _print_result(res: dict, repo: str, tag: str, dry_run: bool) -> None:
    suffix = " (dry-run)" if dry_run else ""
    failed = res.get("failed") or []
    failed_part = f" failed={len(failed)}" if failed else ""
    print(
        f"publish: uploaded={res['uploaded']} files={len(res['files'])}{failed_part} -> {repo}:{tag}{suffix}"
    )


def _resolve_proxy_provider(no_proxy: bool, raw_store_dir: str | None = None):
    """Build the rotating proxy provider, or ``None`` for a direct (residential) run.

    Proxy is the DEFAULT: stats.nba.com hangs rather than errors on datacenter IPs,
    so an unattended run that silently forgot its proxy would stall for hours instead
    of failing. Refusing to start beats hanging. ``--no-proxy`` is the explicit opt-out.

    A configured ``raw_store_dir`` is the other opt-out, and the one CI uses. The
    store answers the fetches, so demanding proxy credentials up front would abort
    exactly the runs this exists to enable -- a GitHub Actions build with the
    committed captures and no ``PROXY_*`` secrets. Missing proxies therefore warn
    instead of exiting; a genuine store miss still needs the network, so the
    warning says so rather than implying the run is guaranteed offline.
    """
    if no_proxy:
        print("impact: --no-proxy -- fetching stats.nba.com directly (residential IP only)")
        return None

    from nba_data_build.scrape.proxy import RoundRobin, load_proxies

    proxies = load_proxies()
    if not proxies and raw_store_dir:
        print(
            "impact: no proxies configured -- proceeding because --raw-store-dir is set, "
            "so the committed captures serve the fetches. A season-level capture MISSING "
            "from the store fails the run instead of calling stats.nba.com unproxied, "
            "which would hang on a datacenter IP."
        )
        return None
    if not proxies:
        raise SystemExit(
            "impact: no proxies available (PROXY_ENDPOINT / PROXY_KEY / PROXY_PKG unset "
            "or the vendor API is unreachable). stats.nba.com HANGS on datacenter IPs, so "
            "this would stall rather than fail. Set the proxy env vars, pass --raw-store-dir "
            "to serve the fetches from committed captures, or pass --no-proxy "
            "if you are on a residential IP."
        )
    print(f"impact: rotating through {len(proxies)} proxies")
    return RoundRobin(proxies).next


#: Left in a folder built with ``SDV_BOX_PRIOR_HEIGHT_FREE=1``: nothing in a folder that holds it is uploaded.
HEIGHT_FREE_MARK = "BOX_PRIOR_HEIGHT_FREE_NOT_PUBLISHED"


def _keep_height_free_unpublished(args) -> None:
    """Stop any upload of a build made without height, and mark the folder such a build writes.

    The box prior columns and the current rating built with ``prior_informed.HEIGHT_FREE_ENV`` are for
    comparison only (models/REGISTRY.md): publishing them is an owner decision and a republish of every season.
    """
    from .prior_informed import HEIGHT_FREE_ENV, height_free

    folder = getattr(args, "out", None) or getattr(args, "artifacts_dir", None)
    # Every folder the command reads built files from: `d38-append --built` uploads columns of another build.
    read = [f for f in (folder, getattr(args, "built", None), getattr(args, "dir", None)) if f is not None]
    marked = next((f for f in read if (Path(f) / HEIGHT_FREE_MARK).exists()), None)
    uploads = getattr(args, "publish", False) or (args.cmd == "upload" and not args.dry_run)
    if uploads and (height_free() or marked is not None):
        why = f"{HEIGHT_FREE_ENV}=1 is set" if height_free() else f"{marked} holds a build made without height"
        raise SystemExit(
            f"{args.cmd}: {why}, and that version is not published (models/REGISTRY.md). "
            f"Unset {HEIGHT_FREE_ENV} and build into a fresh folder to publish."
        )
    if height_free() and args.cmd in ("impact", "current-impact", "d38-append"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        (Path(folder) / HEIGHT_FREE_MARK).write_text(f"built with {HEIGHT_FREE_ENV}=1; not for upload\n")
        print(f"{args.cmd}: {HEIGHT_FREE_ENV}=1, box priors without height and position; build only")


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    _keep_height_free_unpublished(args)
    if args.cmd == "impact":
        from sportsdataverse.nba.nba_stats import nba_stats_leaguegamelog

        from .builders import (
            FIRST_SEASON,
            _store_backed,
            blank_boban_seasons,
            build_nba_player_impact,
            published_history,
        )

        history, compile_season = None, None
        captured = None
        if min(args.seasons) > FIRST_SEASON and not args.no_history:
            history = published_history(min(args.seasons), repo=args.repo, tag=gates.TAG)
            print(f"impact: history seeded from {len(history)} published seasons, {min(history)}-{max(history)}")
        if args.possessions_from_release:
            from .prior_informed import release_possessions

            if not args.raw_store_dir:
                raise SystemExit("impact: --possessions-from-release needs --raw-store-dir (the game logs)")
            if args.lineup_source != "auto":  # the card would name lineups the release does not hold
                raise SystemExit("impact: the released possessions hold 'auto' lineups only")
            game_log = _store_backed(
                "leaguegamelog", nba_stats_leaguegamelog, None, args.raw_store_dir, False
            )

            from .alignment import capture_reader

            captured = {}
            read = capture_reader(captured)

            def compile_season(season, season_type):
                return release_possessions(
                    season, game_log, repo=args.repo, season_type=season_type, read=read
                )

        provider = _resolve_proxy_provider(args.no_proxy, args.raw_store_dir)
        built = build_nba_player_impact(
            args.seasons,
            args.out,
            proxy_provider=provider,
            lineup_source=args.lineup_source,
            cache_dir=args.cache_dir,
            delay_s=args.delay_s,
            season_types=args.season_types,
            replacement_level=args.replacement_level,
            raw_store_dir=args.raw_store_dir,
            # No proxy and no --no-proxy: a store miss must fail, not go live.
            allow_live=provider is not None or args.no_proxy,
            history=history,
            compile_season=compile_season,
        )
        total_rows = sum(b["rows"] for b in built)
        if built:
            # Publish floors (models/REGISTRY.md). Runs on EVERY invocation, not
            # only the publishing ones: a build whose gates fail must be visible
            # in the ad-hoc run that produced it, not first at upload time.
            check_publish_floors(
                Path(args.out),
                [b["season"] for b in built],
                oracle_dir=args.oracle_dir,
                replacement_level=args.replacement_level,
            )
        if not (args.publish or args.dry_run):
            # Publishing is opt-in: return before upload_artifacts is reached at
            # all, rather than relying on a dry_run kwarg deeper down.
            print(
                f"publish: skipped seasons={len(built)} rows={total_rows} -> {args.out} "
                f"(pass --publish to upload to {args.repo}:{args.tag}, "
                f"or --dry-run to plan the upload)"
            )
            return 0
        blank = blank_boban_seasons(Path(args.out), [b["season"] for b in built])
        if blank:
            raise SystemExit(
                f"publish: BLOCKED, BOBAN is empty for seasons {blank}: the build had no earlier seasons to "
                "learn from (drop --no-history, or build from 1997)"
            )
        if not built:
            print("impact: no seasons built, nothing to publish")
            return 0
        # Both json sidecars on the release are canonical: the SPM sidecar (one
        # record per published season) and the card (every published season plus
        # the full-history gates). A partial build overlays its seasons instead of
        # replacing them -- before ANY upload, so an unreadable release copy blocks
        # the publish rather than half-completing it. Runs on --dry-run too: the
        # merged files are part of the plan (the lines they print are the preview).
        from .alignment import stamp
        from .builders import CARD_NAME, SPM_SIDECAR_NAME, merge_model_card, merge_spm_coefficients
        from .release_guard import ReleaseGuard

        seasons = [b["season"] for b in built]
        stamp(Path(args.out), seasons, args.repo, args.lineup_source, captured)
        out = Path(args.out)
        guard = ReleaseGuard(args.repo, args.tag)
        merge_spm_coefficients(out, seasons, guard.read(SPM_SIDECAR_NAME))
        merge_model_card(out, seasons, guard.read(CARD_NAME))
        guard.check(out, seasons, phase="data")
        res = upload_artifacts(
            args.out,
            args.tag,
            args.repo,
            seasons=[b["season"] for b in built],
            # all three formats ship to the tag (2026-07 decision; was
            # parquet-only at launch)
            exts=("parquet", "rds", "csv"),
            notes=_IMPACT_RELEASE_NOTES,
            dry_run=args.dry_run,
        )
        if res.get("failed"):
            print(f"impact: data upload failed, withholding card: {res['failed']}")
            return 1
        if not args.dry_run:
            guard.check(out, seasons, phase="sidecars")
        card_res = upload_artifacts(
            args.out,
            args.tag,
            args.repo,
            # Both json sidecars: the model card and the additive SPM coefficient
            # vector (feature names + coefficients + train-time fit metrics).
            pattern="*.json",
            notes=_IMPACT_RELEASE_NOTES,
            dry_run=args.dry_run,
        )
        suffix = " (dry-run)" if args.dry_run else ""
        failed = card_res.get("failed") or []
        if not args.dry_run and not failed:
            guard.check(out, seasons, phase="finished")
        failed_part = f" failed={len(failed)}" if failed else ""
        print(
            f"publish: seasons={len(built)} rows={total_rows} "
            f"uploaded={res['uploaded'] + card_res['uploaded']} "
            f"files={len(res['files']) + len(card_res['files'])}"
            f"{failed_part} -> {args.repo}:{args.tag}{suffix}"
        )
        return 1 if failed else 0
    elif args.cmd == "gates":
        import json as _json

        seasons = _parse_seasons(args.seasons)
        odir = args.oracle_dir or os.environ.get(gates.ORACLE_DIR_ENV)
        frames = (
            gates.load_frames_from_release(seasons)
            if (args.from_release or not args.dir)
            else gates.load_frames_from_dir(Path(args.dir), seasons)
        )
        report = gates.gate_report(frames, oracle_dir=Path(odir) if odir else None)
        print(gates.format_report(report))
        if args.json_out:
            Path(args.json_out).write_text(_json.dumps(report, indent=2), encoding="utf-8")
        return 1 if any(c["status"] == "FAIL" for c in report["checks"]) else 0
    elif args.cmd == "spm-coefficients":
        from .builders import spm_coefficients_from_frames, write_spm_coefficients

        frames = gates.load_frames_from_release(_parse_seasons(args.seasons))
        records = spm_coefficients_from_frames(frames, raw_store_dir=args.raw_store_dir)
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        path = write_spm_coefficients(out, records)
        print(f"spm-coefficients: {len(records)} seasons -> {path}")
    elif args.cmd == "spm-merge":
        from .builders import merge_spm_coefficients, published_spm_coefficients

        merge_spm_coefficients(
            Path(args.dir), _parse_seasons(args.seasons), published_spm_coefficients(args.repo, args.tag)
        )
    elif args.cmd == "card-merge":
        from .builders import merge_model_card, published_model_card

        merge_model_card(
            Path(args.dir), _parse_seasons(args.seasons), published_model_card(args.repo, args.tag)
        )
    elif args.cmd == "d38-append":
        if args.tag == gates.TAG and args.publish and not args.dry_run:
            raise SystemExit(
                "d38-append cannot replace stamped impact files. Build locally and use "
                "upload with a separate tag, or run impact --publish for a full release."
            )
        import io

        import polars as pl
        import requests
        from nba_data_build.reshape.io import RDS_CLASS
        from sportsdataverse._rds import write_rds

        from .prior_informed import append_d38

        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        for s in args.seasons:
            name = f"nba_player_impact_{s}"  # the dataset's file name, whatever --tag says
            url = f"https://github.com/{args.repo}/releases/download/{args.tag}/{name}.parquet"
            r = requests.get(url, timeout=120)
            r.raise_for_status()
            built = pl.read_parquet(Path(args.built) / f"{name}.parquet")
            f = append_d38(pl.read_parquet(io.BytesIO(r.content)), built)
            f.write_parquet(out / f"{name}.parquet")
            f.write_csv(out / f"{name}.csv")
            write_rds(f, out / f"{name}.rds", cls=list(RDS_CLASS))
            print(f"d38-append: season={s} rows={f.height} -> {out}")
        if not (args.publish or args.dry_run):
            print("publish: skipped (pass --publish or --dry-run)")
            return 0
        res = upload_artifacts(
            out,
            args.tag,
            args.repo,
            seasons=args.seasons,
            exts=("parquet", "rds", "csv"),
            notes=_IMPACT_RELEASE_NOTES,
            dry_run=args.dry_run,
        )
        _print_result(res, args.repo, args.tag, args.dry_run)
        return 1 if res.get("failed") else 0
    elif args.cmd == "current-impact":
        from sportsdataverse.nba import compile_nba_season
        from sportsdataverse.nba.nba_possessions import nba_possessions
        from sportsdataverse.nba.nba_stats import (
            nba_stats_leaguedashplayerbiostats,
            nba_stats_leaguegamelog,
            nba_stats_playerindex,
        )

        from .builders import _store_backed, skip_empty_capture
        from .prior_informed import build_nba_current_impact, release_possessions

        raw = args.raw_store_dir
        if not raw:  # an empty value would make every fetch live and unproxied
            raise SystemExit("current-impact: --raw-store-dir is empty")
        if args.stat_memory and args.publish:
            raise SystemExit(
                "current-impact: --stat-memory cannot be published: it has not passed its 2026-27 test "
                "(models/REGISTRY.md)"
            )

        def store(endpoint, fn):
            return _store_backed(endpoint, fn, None, raw, False)

        leaguegamelog = store("leaguegamelog", nba_stats_leaguegamelog)

        def build_game(gid):
            return nba_possessions(
                gid, lineup_source=args.lineup_source, raw_store_dir=raw, raw_store_readonly=True
            )

        def compile_season(s):
            if args.possessions_from_release:
                return release_possessions(s, leaguegamelog, repo=args.repo, build_game=build_game)
            return compile_nba_season(
                s,
                season_type="Regular Season",
                lineup_source=args.lineup_source,
                cache_dir=args.cache_dir,
                delay_s=0.0,
                raw_store_dir=raw,
                raw_store_readonly=True,
            )

        stale: list[int] = []
        built = build_nba_current_impact(
            args.seasons,
            args.out,
            # A season not started yet (its game log captured with 0 rows) comes back as None and is not
            # written; a capture that is missing still fails the run, and so does one still empty past its
            # due date (Nov 15 of the start year; see stale_empty_log_warning).
            compile_season=skip_empty_capture(
                compile_season, raw, "Regular Season", label="current-impact", stale=stale
            ),
            leaguegamelog=leaguegamelog,
            playerindex=store("playerindex", nba_stats_playerindex),
            biostats=store("leaguedashplayerbiostats", nba_stats_leaguedashplayerbiostats),
            stat_memory=args.stat_memory,
        )
        if stale:
            # Past the due date an empty log is a data fault: fail before any upload, so the cron alert fires.
            print(f"current-impact: FAILED, game log empty past its due date: seasons={stale}")
            return 1
        if not built:
            print("current-impact: no season built (no games yet); nothing to publish")
            return 0
        if not (args.publish or args.dry_run):
            print(f"publish: skipped seasons={len(built)} -> {args.out} (pass --publish or --dry-run)")
            return 0
        res = upload_artifacts(
            args.out,
            args.tag,
            args.repo,
            seasons=[b["season"] for b in built],
            exts=("parquet", "rds", "csv"),
            notes=_CURRENT_RELEASE_NOTES,
            dry_run=args.dry_run,
        )
        _print_result(res, args.repo, args.tag, args.dry_run)
        return 1 if res.get("failed") else 0
    elif args.cmd in ("shot-value", "tracking-value", "playtype", "play-context"):
        from . import value_stages

        return value_stages.run(args.cmd, args)
    elif args.cmd == "game-stints":
        from . import game_stints

        return game_stints.run(args)
    elif args.cmd == "best-stretches":
        from . import best_stretches

        return best_stretches.run(args)
    elif args.cmd == "college-to-pro":
        from . import college_to_pro

        return college_to_pro.run(args)
    elif args.cmd == "timeout-habits":
        from . import timeout_habits

        return timeout_habits.run(args)
    elif args.cmd == "upload":
        if args.tag == gates.TAG and not args.dry_run:
            raise SystemExit(
                "Generic upload cannot replace the impact release. Rerun impact --publish "
                "for the affected seasons to validate data and merge both sidecars."
            )
        res = upload_artifacts(
            args.artifacts_dir,
            args.tag,
            args.repo,
            pattern=args.pattern,
            dry_run=args.dry_run,
        )
        _print_result(res, args.repo, args.tag, args.dry_run)
        return 1 if res.get("failed") else 0
    return 0
