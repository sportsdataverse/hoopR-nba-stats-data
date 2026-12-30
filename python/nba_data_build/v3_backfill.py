"""Program V (design §9) v3 backfill: compile D26b-named season parquets into staging.

Builds the four v3 families -- ``schedule`` / ``play_by_play`` / ``possessions`` /
``lineups`` -- for a range of seasons entirely from the committed raw store
(``hoopR-nba-stats-raw``), no network. Output goes to a **staging** directory
(default ``{repo}/v3_staging``, gitignored) with the D26b cutover names::

    nba_schedule_2006.parquet        # 2005-06 season -- END-year, no _v3
    nba_play_by_play_2006.parquet
    nba_possessions_2006.parquet
    nba_lineups_2006.parquet

``--league 20`` builds the G League the same way, as ``nbagl_*_{season}.parquet``, from
hoopR-nba-stats-raw's ``nbagl_stats/json`` store. Its games come from ``scheduleleaguev2``
alone (``leaguegamelog`` leaves out the cup), without the preseason and all-star games that
store never captures. The gate and the cutover know only ``nba_*``: :mod:`.nbagl_release` checks
these files against the box scores and publishes them.

The committed tree is untouched until the section-9.3 gate (:mod:`.v3_gate`)
passes; the cutover move + tag swap (D26d) is a separate operator decision.

Season convention: CLI seasons are **END years** (2006 = the 2005-06 season),
matching every raw-store directory -- per-game and season-level alike
(``leaguegamelog``, ``scheduleleaguev2``) since the 2026-09-30 re-key.

Game universe: **every** season type, not just the two ``leaguegamelog`` was
captured at. ``leaguegamelog`` (regular-season + playoffs) stays the metadata
source where it has a game; ``scheduleleaguev2`` supplies the ids it never
covered -- preseason (``001``), All-Star (``003``), play-in (``005``) and the
NBA Cup final (``006``). Older eras legitimately lack the later types (no
play-in before 2020-21, no NBA Cup before 2023-24).

Resumability is two-level: the per-game frame cache lives in
``{repo}/.nba_pipeline_cache/{key}/`` (named for the retired ``pipeline_cli``), and a season whose
four staged parquets and build summary already exist is skipped entirely unless ``--rebuild``.
Both levels are keyed on the installed sportsdataverse-py
(:func:`~nba_data_build.cache_guard.cache_key`: version + git commit + ``PIPELINE_VERSION``): a
game cached, or a season staged, by any other engine is rebuilt, never reused. ``--rebuild``
ignores the per-game cache too and recompiles every game of the seasons it builds. Each season
logs its cache key and hit/miss counts, and the summary records them.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Union

import polars as pl

from .cache_guard import cache_key, identity_pinned, lock_problem, newest_dirs, sdv_identity
from .process.datasets import (
    ProcessedGame,
    _coerce_id_dtypes,
    _read_game_cache,
    identity_cache_dir,
    write_game_cache,
)
from .process.from_raw import process_game
from .scrape.raw_store import resolve_raw_path, store_root

FAMILIES = ("schedule", "play_by_play", "possessions", "lineups")

#: ProcessedGame attribute backing each non-schedule family.
_FRAME_OF = {
    "play_by_play": "enriched_pbp",
    "possessions": "possessions",
    "lineups": "lineups",
}


def with_possession_flags(poss: pl.DataFrame, pbp: pl.DataFrame) -> pl.DataFrame:
    """BB-D7's ``seconds_to_first_shot`` / ``is_transition`` / ``is_garbage_time`` and BB-D44's 2-for-1 columns.

    sportsdataverse-py's :func:`~sportsdataverse.nba.nba_possession_flags.add_possession_flags`,
    over the season's possessions and the play-by-play they came from. Flags already on the
    frame are recomputed, so a rebuilt season carries the installed window.
    The 2-for-1 columns (sportsdataverse-py's
    :func:`~sportsdataverse.nba.nba_possession_flags.add_two_for_one_flags`) follow, null outside
    the end-of-period window and for a game played in halves.
    """
    from sportsdataverse.nba.nba_possession_flags import (
        POSSESSION_FLAGS_SCHEMA,
        TWO_FOR_ONE_SCHEMA,
        add_possession_flags,
        add_two_for_one_flags,
    )

    if "possession_start_type" not in poss.columns:  # the empty-season placeholder frame
        return poss
    bare = poss.drop(*POSSESSION_FLAGS_SCHEMA, *TWO_FOR_ONE_SCHEMA, strict=False)
    # BB-D44 after BB-D7: two_for_one_summary reads is_garbage_time beside the 2-for-1 columns
    return add_two_for_one_flags(add_possession_flags(bare, pbp), pbp)


#: The only two season types ``leaguegamelog`` was ever captured at. Everything
#: else (preseason / All-Star / play-in / NBA Cup final) reaches the universe via
#: :func:`schedule_from_league_schedule` instead.
_GAMELOG_VARIANTS = ("regular-season", "playoffs")

#: game-id digit 3 -> ``season_type`` slug. The two gamelog slugs are kept verbatim
#: so existing rows don't change value; the four new ones follow the same style.
#: (The sibling raw-repo ``schedule_master`` uses underscored labels -- a
#: pre-existing divergence, not introduced here.)
SEASON_TYPE_OF_PREFIX = {
    "1": "preseason",
    "2": "regular-season",
    "3": "all-star",
    "4": "playoffs",
    "5": "play-in",
    "6": "nba-cup",
}

#: The same digit in a G League id. ``5`` is the cup, not a play-in: the tip-off tournament and
#: the winter showcase. Preseason (``1``) and all-star (``3``) games are never captured, so they
#: are left out here too.
GLEAGUE_SEASON_TYPE_OF_PREFIX = {
    "1": None,
    "2": "regular-season",
    "3": None,
    "4": "playoffs",
    "5": "cup",
}

#: League id -> (staged file prefix, season types, first END-year season with plays).
LEAGUES: dict[str, tuple[str, Mapping[str, Optional[str]], int]] = {
    "00": ("nba", SEASON_TYPE_OF_PREFIX, 1997),
    "20": ("nbagl", GLEAGUE_SEASON_TYPE_OF_PREFIX, 2010),
}

#: ``gameStatus`` in ``scheduleleaguev2`` meaning the game was played to a final.
_GAME_STATUS_FINAL = 3


def _log(msg: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{stamp}] {msg}", flush=True)


def repo_root_default() -> Path:
    """Repo root inferred from this file (…/python/nba_data_build/v3_backfill.py)."""
    return Path(__file__).resolve().parents[2]


def season_paths(staging: Union[str, Path], season_end: int, league: str = "00") -> dict[str, Path]:
    """D26b staged parquet path per family for one END-year season."""
    staging = Path(staging)
    prefix = LEAGUES[league][0]
    return {fam: staging / f"{prefix}_{fam}_{season_end}.parquet" for fam in FAMILIES}


def summary_path(staging: Union[str, Path], season_end: int, league: str = "00") -> Path:
    """Per-season build summary JSON (the gate's only view of per-game outcomes)."""
    return Path(staging) / f"{LEAGUES[league][0]}_build_summary_{season_end}.json"


#: Counts a summary must carry to be usable. A partial one is worse than none:
#: every missing count reads as 0, which is exactly the "reports success while
#: knowing nothing" failure this summary exists to prevent.
_SUMMARY_COUNTS = (
    "games_indexed",
    "games_failed",
    "games_uncaptured",
    "games_no_pbp",
    "games_processed",
)


def read_summary(
    staging: Union[str, Path], season_end: int, league: str = "00"
) -> Optional[dict[str, Any]]:
    """The season's persisted build summary, or ``None`` when absent or invalid.

    Invalid means unreadable, not a dict, for the wrong season, or missing any
    of the five per-game counts -- never a partially-populated dict, whose
    absent counts would silently read as zero.
    """
    path = summary_path(staging, season_end, league)
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(loaded, dict) or loaded.get("season") != season_end:
        return None
    if any(not isinstance(loaded.get(k), int) for k in _SUMMARY_COUNTS):
        return None
    return loaded


# Bump only affected seasons for producer-side schedule changes. Missing
# revisions denote original checkpoints. Per-game caches remain independent.
_SCHEDULE_REVISIONS = {("00", 2013): 1}  # Canceled Boston–Indiana game.


def season_done(staging: Union[str, Path], season_end: int, key: str, league: str = "00") -> bool:
    """True when all four staged parquets **and** a valid build summary for *key* exist.

    The summary is part of the checkpoint on purpose: a season staged without
    one is a season whose per-game failures nobody can see, and the gate treats
    it as unverified rather than passing it. The summary must also record the
    same :func:`~nba_data_build.cache_guard.cache_key` as *key*: a season staged by
    another sportsdataverse-py (or before summaries carried a key) is not done.
    """
    if not all(p.exists() for p in season_paths(staging, season_end, league).values()):
        return False
    summary = read_summary(staging, season_end, league)
    return (
        summary is not None
        and summary.get("cache_key") == key
        and summary.get("schedule_revision", 0) == _SCHEDULE_REVISIONS.get((league, season_end), 0)
    )


def _read_gamelog(
    raw_root: Union[str, Path], season_end: int
) -> list[tuple[str, list[str], list[list[Any]]]]:
    """(season_type, headers, team rows) per captured leaguegamelog variant."""
    out = []
    for variant in _GAMELOG_VARIANTS:
        path = (
            Path(raw_root)
            / "nba_stats"
            / "json"
            / "leaguegamelog"
            / str(season_end)
            / f"{variant}.json"
        )
        if not path.exists():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        for rs in payload.get("resultSets") or []:
            headers = [str(h).upper() for h in rs.get("headers") or []]
            if "GAME_ID" in headers:
                out.append((variant, headers, rs.get("rowSet") or []))
                break
    return out


_SCHEDULE_SCHEMA: dict[str, type[pl.DataType]] = {
    "game_id": pl.Utf8,
    "season": pl.Int64,
    "season_type": pl.Utf8,
    "game_date": pl.Utf8,
    "matchup": pl.Utf8,
    "home_team_id": pl.Int64,
    "home_team_abbreviation": pl.Utf8,
    "home_team_name": pl.Utf8,
    "home_pts": pl.Int64,
    "home_wl": pl.Utf8,
    "away_team_id": pl.Int64,
    "away_team_abbreviation": pl.Utf8,
    "away_team_name": pl.Utf8,
    "away_pts": pl.Int64,
    "away_wl": pl.Utf8,
}


def boxscore_home_team_id(raw_root: Union[str, Path], game_id: str) -> Optional[int]:
    """Official home TEAM_ID from the game's ``boxscoretraditionalv3`` capture.

    The fallback for neutral-site games, whose ``leaguegamelog`` rows carry
    ``TEAM @ OPP`` on BOTH sides so ``MATCHUP`` can't name a host. Returns
    ``None`` when the boxscore isn't captured or can't be read.

    Args:
        raw_root: Raw-store root (``hoopR-nba-stats-raw``).
        game_id: Zero-filled Utf8 game id.

    Returns:
        The home team id, or ``None`` when unresolvable.
    """
    from sportsdataverse.nba.nba_lineups import boxscore_home_away

    path = resolve_raw_path(raw_root, "boxv3", game_id)
    if path is None:
        return None
    try:
        home, _away = boxscore_home_away(json.loads(Path(path).read_text(encoding="utf-8")))
        return int(home)
    except (json.JSONDecodeError, OSError, KeyError, TypeError, ValueError):
        return None


def schedule_from_gamelog(raw_root: Union[str, Path], season_end: int) -> pl.DataFrame:
    """Game-level schedule pivoted from the raw ``leaguegamelog`` team rows.

    One row per game; the home side is the team whose MATCHUP contains ``vs.``.
    Neutral-site games (NBA Cup finals, Mexico City / Paris) get ``@`` on BOTH
    rows, so those fall back to the boxscore's official home designation --
    without it the home side of the game is written as all-null.
    Utf8 zero-filled ``game_id``; ``season`` is the END year. Empty frame with
    the documented schema when nothing was captured.
    """
    games: dict[str, dict[str, Any]] = {}
    for variant, headers, rows in _read_gamelog(raw_root, season_end):
        idx = {h: i for i, h in enumerate(headers)}

        def col(row: list[Any], name: str) -> Any:
            i = idx.get(name)
            return row[i] if i is not None and i < len(row) else None

        for row in rows:
            gid_raw = col(row, "GAME_ID")
            if gid_raw is None:
                continue
            gid = str(gid_raw).zfill(10)
            rec = games.setdefault(
                gid,
                {
                    "game_id": gid,
                    "season": season_end,
                    "season_type": variant,
                    "game_date": None,
                    "matchup": None,
                    "_sides": [],
                },
            )
            rec["game_date"] = rec["game_date"] or col(row, "GAME_DATE")
            pts = col(row, "PTS")
            rec["_sides"].append(
                {
                    "matchup": str(col(row, "MATCHUP") or ""),
                    "team_id": col(row, "TEAM_ID"),
                    "team_abbreviation": col(row, "TEAM_ABBREVIATION"),
                    "team_name": col(row, "TEAM_NAME"),
                    "pts": int(pts) if pts is not None else None,
                    "wl": col(row, "WL"),
                }
            )

    for gid, rec in games.items():
        sides = rec.pop("_sides")
        hosts = [s for s in sides if " vs. " in s["matchup"]]
        if len(hosts) == 1:
            home = hosts[0]
        elif len(sides) > 1:
            hid = boxscore_home_team_id(raw_root, gid)
            # ponytail: an unresolvable neutral game still keeps both teams
            # (row order) rather than nulling a whole side.
            home = next((s for s in sides if hid is not None and s["team_id"] == hid), sides[0])
        else:
            home = None
        for s in sides:
            side = "home" if s is home else "away"
            rec[f"{side}_team_id"] = s["team_id"]
            rec[f"{side}_team_abbreviation"] = s["team_abbreviation"]
            rec[f"{side}_team_name"] = s["team_name"]
            rec[f"{side}_pts"] = s["pts"]
            rec[f"{side}_wl"] = s["wl"]
        if home is not None:
            rec["matchup"] = home["matchup"] or None
        # The league kept an unplayed 0-0 in both team logs after the
        # cancellation. Keep the scheduled fixture, with no final score.
        # https://pr.nba.com/pacers-celtics-game-canceled/
        if (
            gid == "0021201214"
            and season_end == 2013
            and rec["game_date"] == "2013-04-16"
            and rec.get("home_team_id") == 1610612738
            and rec.get("away_team_id") == 1610612754
            and len(sides) == 2
            and all(s["pts"] == 0 and s["wl"] is None for s in sides)
        ):
            rec["home_pts"] = rec["away_pts"] = None

    rows_out = [
        {k: g.get(k) for k in _SCHEDULE_SCHEMA}
        for g in sorted(games.values(), key=lambda g: str(g["game_id"]))
    ]
    return pl.DataFrame(rows_out, schema=_SCHEDULE_SCHEMA)


def schedule_from_league_schedule(
    raw_root: Union[str, Path], season_end: int, league: str = "00"
) -> pl.DataFrame:
    """Game-level schedule from the raw ``scheduleleaguev2`` capture.

    Unlike ``leaguegamelog`` (captured only at ``regular-season`` / ``playoffs``),
    this payload carries **every** game type -- preseason (``001``), All-Star
    (``003``), play-in (``005``) and the NBA Cup final (``006``) included. Points
    are filled only for games played to a final *and* carrying a score, so a
    not-yet-played scheduled game doesn't land a fake 0-0; W/L is filled only
    when the two scores actually decide the game (a 0-0 "Final" -- a cancelled
    or unscored row -- stays null on both sides rather than inventing a loser).

    Args:
        raw_root: Raw-store root (``hoopR-nba-stats-raw``).
        season_end: Season **END** year (2026 = 2025-26), which is also the
            payload's file name.
        league: ``"00"`` NBA or ``"20"`` G League; picks the store and the season types
            (:data:`LEAGUES`).

    Returns:
        One row per game in ``_SCHEDULE_SCHEMA``; empty frame when uncaptured.
    """
    path = store_root(raw_root, league) / "scheduleleaguev2" / f"{season_end}.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return pl.DataFrame([], schema=_SCHEDULE_SCHEMA)

    rows_out: list[dict[str, Any]] = []
    for day in (payload.get("leagueSchedule") or {}).get("gameDates") or []:
        for game in day.get("games") or []:
            gid_raw = game.get("gameId")
            if gid_raw is None:
                continue
            gid = str(gid_raw).zfill(10)
            types = LEAGUES[league][1]
            season_type = types.get(gid[2])
            if gid[2] not in types and game.get("gameStatus") == _GAME_STATUS_FINAL:
                _log(f"  season {season_end} game {gid} LEFT OUT: finished, unknown season type")
            if season_type is None:
                # ponytail: type digit 9 is an arena hold (57 of them league-wide:
                # no teams, no score, never final, never captured), not a game.
                # G League preseason and all-star games are never captured either.
                continue
            home, away = game.get("homeTeam") or {}, game.get("awayTeam") or {}
            final = game.get("gameStatus") == _GAME_STATUS_FINAL
            hs, as_ = home.get("score"), away.get("score")
            hp = int(hs) if final and hs is not None else None
            ap = int(as_) if final and as_ is not None else None
            # ponytail: five payload rows are "Final" at 0-0 -- cancellations
            # (0010700107 "Canceled", 0011300114 "CNCL") and unscored exhibition
            # /All-Star rows. A tie is neither a W nor an L, so don't invent one.
            decided = hp is not None and ap is not None and hp != ap
            home_won = decided and hp > ap

            def name(team: dict[str, Any]) -> Optional[str]:
                parts = [team.get("teamCity"), team.get("teamName")]
                joined = " ".join(str(p) for p in parts if p)
                return joined or None

            rows_out.append(
                {
                    "game_id": gid,
                    "season": season_end,
                    "season_type": season_type,
                    "game_date": (str(game.get("gameDateEst") or "")[:10]) or None,
                    "matchup": (
                        f"{home.get('teamTricode')} vs. {away.get('teamTricode')}"
                        if home.get("teamTricode") and away.get("teamTricode")
                        else None
                    ),
                    "home_team_id": home.get("teamId"),
                    "home_team_abbreviation": home.get("teamTricode"),
                    "home_team_name": name(home),
                    "home_pts": hp,
                    "home_wl": ("W" if home_won else "L") if decided else None,
                    "away_team_id": away.get("teamId"),
                    "away_team_abbreviation": away.get("teamTricode"),
                    "away_team_name": name(away),
                    "away_pts": ap,
                    "away_wl": ("L" if home_won else "W") if decided else None,
                }
            )
    rows_out.sort(key=lambda r: str(r["game_id"]))
    return pl.DataFrame(rows_out, schema=_SCHEDULE_SCHEMA)


def season_schedule(raw_root: Union[str, Path], season_end: int) -> pl.DataFrame:
    """The season's full game universe: gamelog rows plus every other game type.

    ``leaguegamelog`` stays the metadata source wherever it has the game (it
    carries real W/L and the neutral-site home resolution); ``scheduleleaguev2``
    supplies only the game ids it never covered. Season convention is **END**
    year throughout.
    """
    gamelog = schedule_from_gamelog(raw_root, season_end)
    extra = schedule_from_league_schedule(raw_root, season_end).join(
        gamelog.select("game_id"), on="game_id", how="anti"
    )
    if extra.is_empty():
        return gamelog
    return pl.concat([gamelog, extra]).sort("game_id")


def build_season(
    raw_root: Union[str, Path],
    season_end: int,
    staging: Union[str, Path],
    cache_root: Union[str, Path],
    *,
    rebuild: bool = False,
    identity: Optional[dict[str, Any]] = None,
    allow_unpinned: bool = False,
    league: str = "00",
) -> dict[str, Any]:
    """Build one season's four staged parquets from the raw store.

    Skips entirely (``status="skipped"``) when the four parquets already exist,
    were staged under the installed sdv-py's cache key, and ``rebuild`` is False.
    The per-game cache is read only under that same key, and not at all when
    ``rebuild`` is True. An unpinned sdv-py (a local checkout or directory
    install, :func:`~nba_data_build.cache_guard.identity_pinned`) rebuilds as if
    ``rebuild`` were True unless ``allow_unpinned``. Per-game failures cost that
    game, not the season.

    Args:
        raw_root: Raw-store root (``{raw_root}/nba_stats/json``, G League ``nbagl_stats/json``).
        season_end: END-year season (2006 = 2005-06).
        staging: Staging directory for the four parquets and the build summary.
        cache_root: Per-game cache root; entries live under ``{cache_root}/{key}/``.
        rebuild: Rebuild even when the season is staged, recompiling every game
            instead of reading the per-game cache.
        identity: The sdv-py identity to key on. Defaults to the installed one
            (:func:`~nba_data_build.cache_guard.sdv_identity`).
        allow_unpinned: Reuse the cache and staged seasons even when the identity
            is not pinned (``--allow-unpinned-cache``).
        league: ``"00"`` NBA or ``"20"`` G League (:data:`LEAGUES`).

    Returns:
        The season's build summary (also written beside the parquets), including
        ``cache_key``, ``sdv_pinned``, ``cache_hits`` and ``cache_misses``.

    Raises:
        FileNotFoundError: The G League schedule capture is missing or lists no game.
    """
    ident = sdv_identity() if identity is None else identity
    key = cache_key(ident)
    pinned = identity_pinned(ident)
    reuse = pinned or allow_unpinned
    if not reuse and not rebuild:
        _log(
            f"season {season_end}: sdv-py {key} is not pinned to a commit or archive hash -- "
            "rebuilding without the cache (--allow-unpinned-cache to reuse it)"
        )
    if not rebuild and reuse and season_done(staging, season_end, key, league):
        # Carry the prior run's counts through: a skipped season whose summary
        # records failures must still fail the CLI exit code, not read as zero.
        prior = read_summary(staging, season_end, league) or {}
        return {**prior, "season": season_end, "status": "skipped"}
    prior = read_summary(staging, season_end, league)
    if not rebuild and reuse and prior is not None and prior.get("cache_key") != key:
        _log(
            f"season {season_end} staged under cache key {prior.get('cache_key')} != {key} "
            "-- rebuilding"
        )

    # Drop the checkpoint first: a rebuild that fails part-way (after the schedule and pbp are
    # rewritten) must not leave a summary that marks the mixed old/new season done.
    summary_path(staging, season_end, league).unlink(missing_ok=True)
    t0 = time.time()
    if league == "00":
        sched = season_schedule(raw_root, season_end)
    else:
        sched = schedule_from_league_schedule(raw_root, season_end, league)
        if sched.is_empty():
            # its only schedule source: staging four empty files as "built" would skip the season
            # for good once the capture arrives
            raise FileNotFoundError(
                f"no games in {store_root(raw_root, league)}/scheduleleaguev2/{season_end}.json"
            )
    game_ids = sched["game_id"].to_list()

    processed: list[ProcessedGame] = []
    uncaptured: list[str] = []
    no_pbp: list[str] = []
    failed: list[str] = []
    start_year = season_end - 1
    hits = misses = 0
    for n, gid in enumerate(game_ids, 1):
        if resolve_raw_path(raw_root, "pbpv3", gid) is None:
            uncaptured.append(gid)
            continue
        pg = (
            None
            if rebuild or not reuse
            else _read_game_cache(
                cache_root, start_year, gid, identity=ident, allow_unpinned=allow_unpinned
            )
        )
        if pg is not None:
            hits += 1
        else:
            misses += 1
            try:
                pg = process_game(raw_root, gid)
                write_game_cache(cache_root, start_year, pg, identity=ident)
            except Exception as exc:  # noqa: BLE001 - one bad game must not kill the season
                failed.append(gid)
                _log(f"  season {season_end} game {gid} FAILED: {type(exc).__name__}: {exc}")
                continue
        if pg.enriched_pbp.is_empty():
            # Captured, valid, and genuinely without plays upstream (pre-2010-11
            # preseason, All-Star exhibitions, the 2005 phantom placeholders).
            # ``process_game`` only ever yields an empty pbp frame for an empty
            # ``actions[]``, so this survives the cache round trip. It gets its
            # schedule row like any other game and contributes no pbp/possession/
            # lineup rows -- counted here, never folded into ``games_processed``.
            no_pbp.append(gid)
            continue
        processed.append(pg)
        if n % 100 == 0:
            _log(f"  season {season_end}: {n}/{len(game_ids)} games ({len(failed)} failed)")
    _log(
        f"  season {season_end} cache key={key}: {hits} hit, {misses} miss"
        + (" (--rebuild: cache not read)" if rebuild else "")
        + ("" if reuse else " (unpinned sdv-py: cache not read)")
    )

    paths = season_paths(staging, season_end, league)
    Path(staging).mkdir(parents=True, exist_ok=True)
    rows: dict[str, int] = {}
    # play_by_play is built before possessions (_FRAME_OF order): the flags read it
    built: dict[str, pl.DataFrame] = {}

    sched.write_parquet(paths["schedule"])
    rows["schedule"] = sched.height

    for fam, attr in _FRAME_OF.items():
        frames = [getattr(pg, attr) for pg in processed]
        frames = [f for f in frames if isinstance(f, pl.DataFrame) and not f.is_empty()]
        if frames:
            df = pl.concat(frames, how="diagonal_relaxed")
            df = _coerce_id_dtypes(df)
            if "season" not in df.columns:
                df = df.with_columns(pl.lit(season_end, dtype=pl.Int64).alias("season"))
        else:
            df = pl.DataFrame({"game_id": pl.Series([], dtype=pl.Utf8)})
        if fam == "possessions":
            df = with_possession_flags(df, built["play_by_play"])
        built[fam] = df
        df.write_parquet(paths[fam])
        rows[fam] = df.height

    summary = {
        "season": season_end,
        "status": "built",
        # games_failed leads: a season is only as good as its worst game, and a
        # zero-uncaptured/nonzero-failed season used to read as green (D26c).
        "games_failed": len(failed),
        "games_indexed": len(game_ids),
        "games_uncaptured": len(uncaptured),
        "games_no_pbp": len(no_pbp),
        "games_processed": len(processed),
        "failed_sample": failed[:5],
        "no_pbp_sample": no_pbp[:5],
        "rows": rows,
        "cache_key": key,
        "schedule_revision": _SCHEDULE_REVISIONS.get((league, season_end), 0),
        "sdv_pinned": pinned,
        "cache_hits": hits,
        "cache_misses": misses,
        "secs": round(time.time() - t0, 1),
    }
    # The gate reads this back (v3_gate.gate_build): the per-game outcome counts
    # are not recoverable from the parquets alone.
    summary_path(staging, season_end, league).write_text(json.dumps(summary), encoding="utf-8")
    return summary


def _log_cache_identity(
    cache_root: Union[str, Path], *, rebuild: bool, allow_unpinned: bool
) -> None:
    """Log the cache identity in use and any cache content it will never read."""
    ident = sdv_identity()
    key = cache_key(ident)
    _log(
        f"sdv-py identity: version={ident['sdv_version']} source={ident['sdv_source']} "
        f"commit={ident['sdv_commit']} archive={ident['sdv_archive']} "
        f"PIPELINE_VERSION={ident['pipeline_version']} -> cache key {key} "
        f"({identity_cache_dir(cache_root, ident)}){' [--rebuild: not read]' if rebuild else ''}"
    )
    unlocked = lock_problem(ident)
    if unlocked:
        _log(f"WARNING: {unlocked}; the gate and cutover will refuse what this run stages")
    if not identity_pinned(ident):
        _log(
            f"WARNING: sportsdataverse-py is not pinned (source={ident['sdv_source']}): "
            + (
                "--allow-unpinned-cache set, so the cache and staged seasons ARE reused and "
                "edits to that code do NOT change the key"
                if allow_unpinned
                else "every season is rebuilt and the cache is not read"
            )
        )
    root = Path(cache_root)
    if root.is_dir():
        dirs = [(p.name, p.stat().st_mtime) for p in root.iterdir() if p.is_dir()]
        legacy = [d for d in dirs if d[0].startswith("games_")]
        others = [d for d in dirs if d[0].startswith("sdv-") and d[0] != key]
        if legacy:
            _log(f"ignoring {len(legacy)} unkeyed legacy cache dirs under {root} (never read)")
        if others:
            _log(
                f"ignoring {len(others)} cache dirs of other sdv-py identities "
                f"(newest: {newest_dirs(others)})"
            )


def main(argv: Optional[list[str]] = None) -> int:
    """CLI: ``python -m nba_data_build.v3_backfill -s 1997 -e 2026``."""
    ap = argparse.ArgumentParser(
        prog="nba_data_build.v3_backfill",
        description="Program V v3 backfill (D26/D26b): raw store -> staged season parquets.",
    )
    ap.add_argument(
        "--league", choices=sorted(LEAGUES), default="00", help='"00" NBA (default), "20" G League'
    )
    ap.add_argument(
        "-s",
        "--start-season",
        type=int,
        default=None,
        help="first END-year season (default: 1997, G League 2010)",
    )
    ap.add_argument("-e", "--end-season", type=int, default=2026, help="last END-year season")
    ap.add_argument(
        "--raw-root", default=None, help="hoopR-nba-stats-raw checkout (default: sibling)"
    )
    ap.add_argument("--staging", default=None, help="staging dir (default: {repo}/v3_staging)")
    ap.add_argument(
        "--cache-dir",
        default=None,
        help="per-game cache root; entries go under {key}/ (default: {repo}/.nba_pipeline_cache)",
    )
    ap.add_argument(
        "--rebuild",
        action="store_true",
        help="rebuild seasons whose staged parquets exist, ignoring the per-game cache",
    )
    ap.add_argument(
        "--allow-unpinned-cache",
        action="store_true",
        help="reuse the cache and staged seasons even when sdv-py is a local or directory "
        "install (no commit or archive hash): edits to that code then go unnoticed",
    )
    args = ap.parse_args(argv)

    start = LEAGUES[args.league][2] if args.start_season is None else args.start_season
    repo = repo_root_default()
    raw_root = Path(args.raw_root) if args.raw_root else repo.parent / "hoopR-nba-stats-raw"
    staging = Path(args.staging) if args.staging else repo / "v3_staging"
    cache_root = Path(args.cache_dir) if args.cache_dir else repo / ".nba_pipeline_cache"

    store = store_root(raw_root, args.league)
    if not store.is_dir():
        _log(f"raw store not found at {store} -- pass --raw-root")
        return 2

    _log(
        f"v3 backfill league {args.league} seasons {start}-{args.end_season} "
        f"raw={raw_root} staging={staging} cache={cache_root}"
    )
    _log_cache_identity(cache_root, rebuild=args.rebuild, allow_unpinned=args.allow_unpinned_cache)
    failures = 0
    failed_games = 0
    for season in range(start, args.end_season + 1):
        try:
            summary = build_season(
                raw_root,
                season,
                staging,
                cache_root,
                rebuild=args.rebuild,
                allow_unpinned=args.allow_unpinned_cache,
                league=args.league,
            )
        except Exception as exc:  # noqa: BLE001 - keep the range going, report at exit
            failures += 1
            _log(f"season {season} ERROR: {type(exc).__name__}: {exc}")
            continue
        n_failed = int(summary.get("games_failed") or 0)
        failed_games += n_failed
        prefix = f"season {season} GAMES_FAILED={n_failed}" if n_failed else f"season {season}"
        _log(f"{prefix}: {summary}")
    # A nonzero game-level failure count is an exit-code-worthy result, not a
    # line buried in the log next to a green games_uncaptured=0.
    _log(f"done ({failures} season-level failures, {failed_games} game-level failures)")
    return 1 if failures or failed_games else 0


if __name__ == "__main__":
    sys.exit(main())
