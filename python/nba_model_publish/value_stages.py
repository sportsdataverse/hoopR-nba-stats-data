"""Stages 10-13: NBA shot value, tracking value, play type and play context.

Four sdv-py model outputs, each built OFFLINE per season END year and published to its
own ``sportsdataverse-data`` tag:

* ``shot-value`` (``nba_shot_value``, 1997+): the bundled shot-make booster
  (``add_shot_make_prob``) over this repo's committed shots tree
  (``nba_stats/shots/parquet/shots_{END}.parquet``, the ``nba_stats_shots`` release
  source), then ``shooter_talent`` + ``shot_selection_quality``.
* ``tracking-value`` (``nba_tracking_value``, 2014+): the six ``nba_tracking_*`` value
  functions fed the raw store's ``leaguedashptstats`` captures, positions from its
  ``playerindex``.
* ``playtype`` (``nba_playtype``, 2016+): ``nba_playtype_ratings`` on team totals summed
  from the raw store's PLAYER-level ``synergyplaytypes`` captures, schedule from its
  team ``leaguegamelog``.
* ``play-context`` (``nba_play_context``, 1997+): ``add_play_context`` per game from the
  raw store's ``playbyplayv3``, lineups from stage 01's ``compile_nba_season``
  possessions (same raw store, same per-game cache), rolled up to team / player /
  lineup tables plus the per-shot frame.

No code path here calls stats.nba.com: a raw-store miss raises.

Guards (twin of wehoop-wnba-stats-data's stage-09 ``current-impact``):

* the newest requested season with no input is skipped with a message until its due date
  (Nov 15 of the start year, :func:`builders.stale_empty_log_warning`'s rule), and raises
  after it; an earlier season with no input raises. An input that scores to 0 rows is not
  "no input": it meets the row floors below;
* every output table has a per-season row floor (below); a season under it raises. Under
  ``--allow-partial`` (the in-season nightly) the newest season's count and team floors are
  waived only until its due date, then count floors scale with the games played so far; a
  waived season whose tables are all empty, or whose team / per-game table is empty, writes
  nothing (an empty count-floor table, such as no lineup yet at ``lineup_min_poss``, is written);
* level checks (xfg vs make rate, lineup coverage, Synergy points vs box points) raise in
  every season;
* nothing built -> exit 0 and upload nothing; no upload without ``--publish``
  (``--dry-run`` builds and plans only); an ``--out`` holding other tables' files is
  refused before any build.
"""

from __future__ import annotations

import datetime as _dt
import functools
import hashlib
import json
import math
import os
import re
import subprocess
from importlib.metadata import distribution
from importlib.metadata import version as _pkg_version
from pathlib import Path
from typing import Any, Callable, Optional

import polars as pl
from nba_data_build.publish import upload_artifacts
from nba_data_build.reshape.io import RDS_CLASS
from sportsdataverse._rds import write_rds
from sportsdataverse.errors import RawStoreMissError
from sportsdataverse.nba.nba_possessions import _is_url_root, _resolve_store_root
from sportsdataverse.nba.nba_stats_parsers import parse_nba_stats_result_sets

REPO_ROOT = Path(__file__).resolve().parents[2]
#: The committed shots tree the daily processor writes (the nba_stats_shots release source).
SHOTS_DIR = REPO_ROOT / "nba_stats" / "shots" / "parquet"

TRACKING_MEASURES: tuple[str, ...] = (
    "Rebounding",
    "Passing",
    "Drives",
    "CatchShoot",
    "PullUpShot",
    "Possessions",
    "Defense",
)

#: Release-body text per tag (used only when the release has to be created).
NOTES = {
    "nba_shot_value": (
        "NBA shot value: per-player shooter talent and shot-selection quality (sdv-py nba_shot_value) "
        "and per-shot make chance (xfg / xpoints) from the bundled shot-make booster. One parquet "
        "per season per table; Python-built by hoopR-nba-stats-data/python/nba_model_publish."
    ),
    "nba_tracking_value": (
        "NBA tracking value: rebounding / passing / drive / shot-diet / touch / rim-protection value "
        "over expected per player-season (sdv-py nba_tracking_value) from the leaguedashptstats "
        "captures. Python-built by hoopR-nba-stats-data/python/nba_model_publish."
    ),
    "nba_playtype": (
        "NBA play-type-adjusted team ratings (sdv-py nba_playtype_ratings) from Synergy play-type "
        "totals and the season schedule. Python-built by hoopR-nba-stats-data/python/nba_model_publish."
    ),
    "nba_play_context": (
        "NBA play context (CTG-style transition / halfcourt / putback splits; sdv-py nba_play_context): "
        "team, player on/off, lineup and per-shot tables per regular season. Python-built by "
        "hoopR-nba-stats-data/python/nba_model_publish."
    ),
}


# ---------------------------------------------------------------------------
# Floors and level checks. Each sits strictly outside the value observed on real data,
# measured 2026-12-13 on the committed trees / the local hoopR-nba-stats-raw checkout
# (ec07b487, 2026-12-12). A floor is a regression detector: never loosen one to make a
# build pass; a re-derivation records the new observation here.
# ---------------------------------------------------------------------------

#: nba_shot_value: players with >= 50 located regular-season attempts.
#: Observed min 344 (1999, lockout) over the complete seasons 1997-2026; 2025: 469.
MIN_SHOT_VALUE_PLAYERS = 300
#: nba_shot_xfg rows (all season types) per regular-season game in the game log.
#: Observed min 156.0 regular-season scored shots per game (1999); 2025: 178.5. Through 2010 the feed files
#: most rim attempts at (0, 0), "location not recorded": sdv-py scores the dunks, layups and tip-ins among
#: them from 2 ft (their x_legacy / y_legacy stay 0 here) and leaves the other 1% to 2% out.
MIN_SHOT_XFG_PER_GAME = 140
#: Share of the game log's expected games (:func:`expected_games`) present in the shots tree,
#: every season. Observed 1.0 for 1997-2026 and 2027 to 2026-12-13 (8 games missing, all on the
#: log's newest night); 2013's one gap is BOS-IND 0021201214, canceled and logged without a result.
MIN_SHOT_GAME_COVERAGE = 1.0
#: Days a newest-night game may lag (:func:`expected_games`): the capture lands the morning after.
NEWEST_NIGHT_LAG_DAYS = 2
#: |mean booster xfg - make rate| over regular-season scored shots, before recentering, by era.
#: Observed 2019-2027: -0.0010 (2024) .. 0.0205 (2019); 2020 0.0170, 2021 0.0075, 2022 0.0097,
#: 2023 -0.0003, 2025 0.0012, 2026 0.0002, 2027 0.0115 (to 2026-12-12). Observed 1997-2018:
#: up to 0.0414 (2012); 2011 0.0268, 2018 0.0182. Waived before an in-progress season's due
#: date (a few hundred shots are noisy); applies to a partial season past it.
MAX_XFG_GAP_FROM_2019 = 0.03
MAX_XFG_GAP_BEFORE_2019 = 0.10
#: nba_tracking_value: player rows (outer join of the six families).
#: Observed min 476 (2016) over 2014-2026; 2025: 569.
MIN_TRACKING_PLAYERS = 400
#: Synergy offensive points summed over a team's player rows / its game-log PTS. Per team for a
#: complete season: observed 0.7631 (2024) .. 0.9814 (2020) over 2016-2026; the ceiling leaves
#: room above the 2020 bubble (double counting would show near 2x). League-wide (all teams'
#: Synergy pts / all box pts) for a partial season past its due date: complete seasons
#: 0.8538 (2024) .. 0.9598 (2016). Early in a season the player-level captures miss most
#: points (2027 replay: 30 of 30 teams outside the band at 28 games on 2026-10-24, 25 at 88
#: games on 11-01, 1 at 146 on 11-09, 0 at 197 on 11-16 with min 0.7108), so the band is
#: skipped before the due date.
PLAYTYPE_PTS_RATIO_BAND = (0.70, 1.05)
# The play-context floors below were measured on the committed stage-01 regular-season
# possessions (nba_stats/possessions, rows with five known offensive players) and the
# committed shots tree; not on a published play-context build (none exists yet).
#: nba_play_context_player: (player, offense) rows. Observed min 456 (2003).
MIN_PLAY_CONTEXT_PLAYERS = 400
#: nba_play_context_lineup: lineups with >= LINEUP_MIN_POSS possessions. Observed min 470 (1999).
#: An in-progress season's floor scales linearly with games past the due date. Lineups past
#: 50 possessions grow faster than games, but linear still passes every observed value then:
#: at 200 regular-season games 2025 / 2026 / 2027 had 85 / 79 / 90 (floor 66), at 355 games
#: 190 / 183 / 182 (floor 116). At 150 games 2026 had 47 against 49, but 150 games fall before
#: Nov 15 (2026 had 191 games by Nov 16), where floors are waived.
MIN_PLAY_CONTEXT_LINEUPS = 400
#: nba_play_context_shots rows per regular-season game. Observed min 156.4 located FGA per
#: game (1999) in the committed shots tree (the play-context frame keeps unlocated ones too).
MIN_PLAY_CONTEXT_SHOTS_PER_GAME = 140
#: Share of play-context possessions that carry five known offensive players.
#: Observed 1.0 in every season 1997-2027 of the committed stage-01 possessions.
MIN_LINEUP_COVERAGE = 0.97

#: lineup_play_context min_poss. Convention, not fitted: CTG's 50-possession display cut
#: for lineup tables (sdv-py's lineup_play_context default is 0).
LINEUP_MIN_POSS = 50


#: Regular-season games in a full season (used only to scale an in-progress season's floors).
#: Shortened seasons (lockouts 1999 and 2012, the 2020 bubble, the 72-game 2021), as
#: counted in the raw store's regular-season game logs.
_SHORT_SEASON_GAMES = {1999: 725, 2012: 990, 2020: 1059, 2021: 1080}


def _full_games(season: int) -> int:
    return _SHORT_SEASON_GAMES.get(season, 1189 if season <= 2004 else 1230)


#: Teams in the league: 29 through 2003-04, 30 from 2004-05 (Charlotte Bobcats).
def teams_in(season: int) -> int:
    return 29 if season <= 2004 else 30


# ---------------------------------------------------------------------------
# Raw store
# ---------------------------------------------------------------------------


def store_json(raw_store_dir: str, rel: str) -> Optional[dict]:
    """A committed season-level capture as its raw ``{resultSets: ...}`` dict; ``None`` when absent.

    ``raw_store_dir`` is a LOCAL ``nba_stats/json`` checkout: an http(s) root is refused, since a
    transport failure there would read as "not captured". Unlike ``nba_raw_store_season_frame``
    this keeps "absent" apart from "captured with 0 rows".
    """
    root = _resolve_store_root(rel.split("/", 1)[0], raw_store_dir)
    if not root:
        return None
    if _is_url_root(root):
        raise ValueError(f"value stages read a local raw store only, got {root}")
    path = Path(root) / rel
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _need(raw_store_dir: str, rel: str) -> dict:
    payload = store_json(raw_store_dir, rel)
    if payload is None:
        raise RawStoreMissError(
            f"{rel} is not in the raw store ({raw_store_dir}); offline by contract"
        )
    return payload


def _frame(payload: dict) -> pl.DataFrame:
    out = parse_nba_stats_result_sets(payload)
    return out if isinstance(out, pl.DataFrame) else pl.DataFrame()


def _season_str(end: int) -> str:
    return f"{end - 1}-{end % 100:02d}"


def _git(path: str, *args: str) -> Optional[str]:
    """``git -C path *args`` stdout (stripped), or ``None`` when *path* is not a git checkout."""
    try:
        r = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


@functools.lru_cache(maxsize=None)
def _git_sha(path: str) -> Optional[str]:
    """HEAD of the git checkout holding *path*, or ``None`` when it is not one."""
    return _git(path, "rev-parse", "HEAD") or None


def _pc_cache_dir(cache_root: Optional[str], raw: str) -> tuple[Path, bool]:
    """Play-context's per-game possession cache, scoped to the compiler and to raw-store rewrites.

    The compiler keys a game by (game_id, lineup_source, its PIPELINE_VERSION), which a code change
    on sdv-py main need not bump, so the scope holds the installed sdv-py commit (the version when
    not installed from git). Raw captures are added nightly but also deleted or rewritten (665563cbbb
    deleted 2,734 empty payloads), so it holds the last commit that modified or deleted a
    playbyplayv3 / gamerotation file. Resume is off (``raw_nogit``) when the store is not a git
    checkout, or a shallow one (its history cannot show a rewrite). Rotations that land after a
    game was compiled from a fallback are handled by evicting that game (:func:`_builder`). The
    root defaults to stage 01's, but the scope keeps the two apart.
    """
    rewrite = None
    if _git(raw, "rev-parse", "--is-shallow-repository") == "false":
        rewrite = _git(
            raw,
            "log",
            "-1",
            "--diff-filter=MD",
            "--format=%H",
            "--",
            "playbyplayv3",
            "gamerotation",
        )
    try:
        vcs = json.loads(distribution("sportsdataverse").read_text("direct_url.json") or "{}")
    except (OSError, ValueError):
        vcs = {}
    sdv = (vcs.get("vcs_info") or {}).get("commit_id", "")[:12] or _pkg_version("sportsdataverse")
    root = cache_root or os.environ.get("SDV_PY_NBA_CACHE_DIR") or Path.home() / ".sdv_py_nba_cache"
    scope = f"play_context-sdv_{sdv}-raw_{rewrite or 'none' if rewrite is not None else 'nogit'}"
    return Path(root) / scope, rewrite is not None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _game_log(raw_store_dir: Optional[str], season: int) -> Optional[pl.DataFrame]:
    """The season's regular-season TEAM game log (two rows per game), or ``None`` when not captured."""
    if not raw_store_dir:
        return None
    payload = store_json(raw_store_dir, f"leaguegamelog/{season}/regular-season.json")
    if payload is None:
        return None
    log = _frame(payload)
    if log.height == 0:
        return log
    log = log.with_columns(pl.col("game_id").cast(pl.Utf8), pl.col("team_id").cast(pl.Int64))
    per_game = log.group_by("game_id").len()
    if per_game["len"].min() != 2 or per_game["len"].max() != 2:
        raise ValueError(f"leaguegamelog/{season}: expected 2 team rows per game")
    return log


# ---------------------------------------------------------------------------
# Stage 10: shot value
# ---------------------------------------------------------------------------


def _logit_shift(p: pl.Series, target: float) -> float:
    """The constant ``d`` with ``mean(sigmoid(logit(p) + d)) == target`` (bisection; monotone in d)."""
    lg = (p.clip(1e-6, 1 - 1e-6) / (1 - p.clip(1e-6, 1 - 1e-6))).log()
    lo, hi = -5.0, 5.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if (1 / (1 + (-(lg + mid)).exp())).mean() < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def shot_value_tables(
    season: int, shots_dir: Path = SHOTS_DIR, raw_store_dir: Optional[str] = None
) -> Optional[tuple[dict[str, pl.DataFrame], dict]]:
    """``({nba_shot_value, nba_shot_xfg}, meta)`` for one season, or ``None`` when its shots file is absent.

    The booster's ``xfg`` is kept as ``xfg_booster``; ``xfg`` is recentered per season (one logit shift)
    so its regular-season mean equals the observed make rate, and talent / xpoints read the recentered value.
    """
    from sportsdataverse.nba.nba_shot_value import (
        add_shot_make_prob,
        shooter_talent,
        shot_selection_quality,
    )

    path = Path(shots_dir) / f"shots_{season}.parquet"
    if not path.is_file():
        return None
    made = pl.col("shot_result") == "Made"
    scored = (
        add_shot_make_prob(pl.read_parquet(path))
        .filter(pl.col("xfg").is_not_null() & pl.col("person_id").is_not_null())
        .rename({"xfg": "xfg_booster"})
    )
    if scored.height == 0:
        return None
    rs_mask = pl.col("season_type_id") == "2"
    rs_raw = scored.filter(rs_mask)
    make_rate = float((rs_raw["shot_result"] == "Made").mean())
    gap = float(rs_raw["xfg_booster"].mean()) - make_rate  # gated in _gate (era band, due date)
    shift = _logit_shift(rs_raw["xfg_booster"], make_rate)
    p = pl.col("xfg_booster").clip(1e-6, 1 - 1e-6)
    scored = scored.with_columns(xfg=1 / (1 + (-((p / (1 - p)).log() + shift)).exp())).with_columns(
        pl.col("season").cast(pl.Int64),
        player_id=pl.col("person_id").cast(pl.Int64),
        shot_made_flag=made.cast(pl.Int64),
        base_fg_pct=pl.col("xfg"),
        xpoints=pl.col("xfg") * pl.col("shot_value"),
        actual_points=made.cast(pl.Float64) * pl.col("shot_value"),
    )
    # Talent and selection read regular-season attempts only; the per-shot table keeps every type.
    rs = scored.filter(rs_mask)
    ident = (
        rs.sort("game_id", "period")
        .group_by("player_id", "team_id", maintain_order=True)
        .agg(pl.len().alias("_n"), pl.col("player_name").last())
        .sort("player_id", "_n", "team_id", descending=[False, True, False])
        .unique("player_id", keep="first", maintain_order=True)
        .select("player_id", "player_name", "team_id")
    )
    value = (
        shooter_talent(rs)
        .join(
            shot_selection_quality(rs).drop("n_att"),
            on="player_id",
            how="full",
            coalesce=True,
        )
        .join(ident, on="player_id", how="left")
        .select(
            pl.lit(season, pl.Int64).alias("season"),
            "player_id",
            "player_name",
            "team_id",
            pl.exclude("player_id", "player_name", "team_id"),
        )
        .sort("talent_pct", "player_id", descending=[True, False], nulls_last=True)
    )
    xfg = scored.select(
        "game_id", "season", "season_type_id", "period", "clock", "team_id", "person_id",
        "shot_value", "shot_distance", "x_legacy", "y_legacy", "action_type", "sub_type",
        "shot_result", "xfg_booster", "xfg", "xpoints",
    )  # fmt: skip
    meta = {
        **_coverage_meta(_game_log(raw_store_dir, season), set(_game_ids(rs["game_id"]))),
        "xfg_gap_before_recenter": round(gap, 5),
        "xfg_logit_shift": round(shift, 5),
        "rs_make_rate": round(make_rate, 5),
        "inputs": {"shots_parquet_sha256": _sha256(path)}
        | ({"raw_store_sha": _git_sha(raw_store_dir)} if raw_store_dir else {}),
    }
    return {f"nba_shot_value_{season}": value, f"nba_shot_xfg_{season}": xfg}, meta


# ---------------------------------------------------------------------------
# Stage 11: tracking value
# ---------------------------------------------------------------------------


def _tracking_get(raw_store_dir: str, season: int) -> Callable[..., dict]:
    """``_get_fn`` for sdv-py's ``nba_tracking_*``: the season's committed Totals capture, raising on a miss."""

    def get(
        *,
        pt_measure_type: str,
        season: str,
        per_mode_simple: str,
        player_or_team: str,
        **_: Any,
    ) -> dict:
        if player_or_team != "Player" or per_mode_simple != "Totals":
            raise RawStoreMissError(
                f"leaguedashptstats {player_or_team}/{per_mode_simple} is not captured"
            )
        end = int(str(season)[:4]) + 1
        return _need(
            raw_store_dir,
            f"leaguedashptstats/{end}/regular-season_{pt_measure_type.lower()}_totals.json",
        )

    return get


#: Family prefix for each tracking function's value columns that would collide (``pts``).
_TRACKING_RENAMES = {"pts": "touch_pts"}
_TRACKING_IDENT = ("player_name", "position_bucket", "gp", "min")


def tracking_value_table(
    season: int, raw_store_dir: str
) -> Optional[tuple[dict[str, pl.DataFrame], dict]]:
    """``({nba_tracking_value}, meta)`` for one season; ``None`` when the season has no tracking capture yet."""
    from sportsdataverse.nba import nba_player_positions
    from sportsdataverse.nba.nba_tracking_value import (
        nba_tracking_drive_value,
        nba_tracking_pass_value,
        nba_tracking_reb_oe,
        nba_tracking_rim_protect_value,
        nba_tracking_shot_diet_value,
        nba_tracking_touch_value,
    )

    first = store_json(
        raw_store_dir,
        f"leaguedashptstats/{season}/regular-season_rebounding_totals.json",
    )
    if first is None or _frame(first).height == 0:
        return None
    get = _tracking_get(raw_store_dir, season)
    playerindex = _frame(_need(raw_store_dir, f"playerindex/{season}.json"))
    positions = nba_player_positions(_season_str(season), fetch=lambda **_: playerindex)
    kw = {"positions": positions, "_get_fn": get}
    frames = [
        nba_tracking_reb_oe(season, **kw),
        nba_tracking_pass_value(season, fetch_potential_assists=False, **kw),
        nba_tracking_drive_value(season, **kw),
        nba_tracking_shot_diet_value(season, **kw),
        nba_tracking_touch_value(season, **kw),
        nba_tracking_rim_protect_value(season, source="leaguedash", **kw),
    ]
    keys = ["season", "player_id", "team_id"]
    ident = (
        pl.concat(
            [f.select(*keys, *[c for c in _TRACKING_IDENT if c in f.columns]) for f in frames],
            how="diagonal_relaxed",
        )
        .group_by(keys, maintain_order=True)
        .agg(pl.all().drop_nulls().first())
    )
    missing = [c for c in _TRACKING_IDENT if c not in ident.columns]
    if missing:
        raise ValueError(f"tracking-value: season {season} ident columns missing: {missing}")
    out = ident
    for f in frames:
        f = f.rename({k: v for k, v in _TRACKING_RENAMES.items() if k in f.columns})
        values = [c for c in f.columns if c not in (*keys, *_TRACKING_IDENT, "league_id", "source")]
        right = f.select(*keys, *values)
        if not right.select(keys).is_unique().all():  # m:1, or the left join fans rows out
            raise ValueError(f"tracking-value: season {season} a family repeats a {keys} key")
        n = out.height
        out = out.join(right, on=keys, how="left")
        if out.height != n or any(c.endswith("_right") for c in out.columns):
            raise ValueError(f"tracking-value: season {season} family join changed the frame")
    out = out.with_columns(
        pl.col("season").cast(pl.Int64), pl.col("player_id", "team_id").cast(pl.Int64)
    )
    log = _game_log(raw_store_dir, season)
    meta = {
        "games": log["game_id"].n_unique() if log is not None and log.height else None,
        "inputs": {"raw_store_sha": _git_sha(raw_store_dir)},
    }
    return {f"nba_tracking_value_{season}": out.sort("player_id")}, meta


# ---------------------------------------------------------------------------
# Stage 12: play type
# ---------------------------------------------------------------------------


def _synergy_team_totals(raw_store_dir: str, season: int, grouping: str) -> Optional[pl.DataFrame]:
    """Team (team_id, play_type) poss / pts summed from the PLAYER-level capture; ``None`` when all empty."""
    from sportsdataverse.nba.nba_playtype_constants import SYNERGY_PLAY_TYPES

    frames = [
        _frame(
            _need(
                raw_store_dir,
                f"synergyplaytypes/{season}/regular-season_{pt.lower()}_{grouping}_totals.json",
            )
        )
        for pt in SYNERGY_PLAY_TYPES
    ]
    frames = [f for f in frames if f.height]
    if not frames:
        return None
    return (
        pl.concat(frames, how="diagonal_relaxed")
        .group_by(pl.col("team_id").cast(pl.Int64), "play_type")
        .agg(pl.col("poss").cast(pl.Float64).sum(), pl.col("pts").cast(pl.Float64).sum())
    )


def _schedule(log: pl.DataFrame) -> pl.DataFrame:
    """(team_id, opp_team_id) per team game, from the team game log's opponent pairs."""
    games = log.select("game_id", "team_id")
    return (
        games.join(games.rename({"team_id": "opp_team_id"}), on="game_id")
        .filter(pl.col("team_id") != pl.col("opp_team_id"))
        .select("team_id", "opp_team_id")
    )


#: Play types Synergy publishes no defensive player rows for: every team, every season 2016-2027
#: in the raw store. sdv-py still returns an adj_def_ppp value for them; the stage nulls it.
NO_DEFENSIVE_SYNERGY = ("Transition", "Cut", "OffRebound", "Misc")


def _game_ids(col: pl.Series) -> list[int]:
    """Game ids as ints ("0022500001" and 22500001 compare equal)."""
    return col.cast(pl.Utf8).cast(pl.Int64).unique().to_list()


def expected_games(game_log: pl.DataFrame, built: set[int]) -> set[int]:
    """The logged games a build must cover: every game with a result, minus a game missing from
    *built* that is dated on the log's newest ``game_date`` while that night is within
    ``NEWEST_NIGHT_LAG_DAYS`` of today (its capture may not have landed). Exactly one night's lag
    is tolerated, and only while it is recent: an older missing game, or a complete season's
    final night once it has passed, is expected.

    A logged game with no result on either row (``wl`` null: 2013's canceled BOS-IND,
    0021201214) was never played. A log without ``game_date`` raises: the newest night cannot be
    told.
    """
    if "game_date" not in game_log.columns:
        raise ValueError("game log has no game_date: cannot tell its newest night")
    played = game_log.filter(pl.col("wl").is_not_null()) if "wl" in game_log.columns else game_log
    logged = set(_game_ids(played["game_id"]))
    last = game_log["game_date"].max()
    lag = _dt.timedelta(days=NEWEST_NIGHT_LAG_DAYS)
    if _dt.date.fromisoformat(str(last)[:10]) < _today() - lag:
        return logged
    newest = game_log.filter(pl.col("game_date") == last)["game_id"]
    return logged - ((logged - built) & set(_game_ids(newest)))


def _coverage_meta(game_log: Optional[pl.DataFrame], built: set[int]) -> dict:
    """``games`` (logged), ``built_games`` (the per-game floors' divisor: expected | built, so a
    built game the log lacks counts too) and ``game_coverage`` (built & expected / expected, gated
    in ``_gate``); without a log, the built games and no coverage."""
    if game_log is None or game_log.height == 0:
        return {"games": len(built), "built_games": len(built), "game_coverage": None}
    expected = expected_games(game_log, built)
    # rows but nothing to cover (every wl null, or every game a recent newest-night miss)
    if not expected:
        raise ValueError(f"game log expects no games but {len(built)} were built: not measurable")
    return {
        "games": len(set(_game_ids(game_log["game_id"]))),
        "built_games": len(expected | built),
        "game_coverage": round(len(built & expected) / len(expected), 5),
    }


def _round(x: Any) -> Optional[float]:
    return None if x is None else round(float(x), 4)


def playtype_table(
    season: int, raw_store_dir: str
) -> Optional[tuple[dict[str, pl.DataFrame], dict]]:
    """``({nba_playtype}, meta)`` for one season; ``None`` when its synergy or game-log capture is absent or empty."""
    from sportsdataverse.nba.nba_playtype import nba_playtype_ratings
    from sportsdataverse.nba.nba_playtype_constants import SYNERGY_PLAY_TYPES

    log = _game_log(raw_store_dir, season)
    if log is None or log.height == 0:
        return None
    if (
        store_json(
            raw_store_dir,
            f"synergyplaytypes/{season}/regular-season_transition_offensive_totals.json",
        )
        is None
    ):
        return None
    off = _synergy_team_totals(raw_store_dir, season, "offensive")
    dfn = _synergy_team_totals(raw_store_dir, season, "defensive")
    if off is None and dfn is None:
        return None
    if off is None or dfn is None:
        raise ValueError(f"playtype: season {season} one Synergy side is captured empty")
    ratio = (
        off.group_by("team_id")
        .agg(pl.col("pts").sum())
        .join(
            log.group_by("team_id").agg(pl.col("pts").cast(pl.Float64).sum().alias("box_pts")),
            on="team_id",
            how="full",
            coalesce=True,
        )
        .with_columns(ratio=pl.col("pts") / pl.col("box_pts"))
    )
    lo, hi = PLAYTYPE_PTS_RATIO_BAND
    # A team missing from either side has a null ratio and counts as outside the band.
    out_band = ratio.filter(~pl.col("ratio").is_between(lo, hi) | pl.col("ratio").is_null())
    ratings = nba_playtype_ratings(
        _season_str(season), off_team=off, def_team=dfn, schedule=_schedule(log)
    )
    totals = ["adj_off", "adj_def", "adj_net"]
    expected = totals + [
        f"adj_{side}_ppp_{pt}" for side in ("off", "def") for pt in SYNERGY_PLAY_TYPES
    ]
    # sdv-py drops a play type's columns when its offensive rows are all missing, and fills a
    # missing defensive play type with numbers: checked on the input instead.
    absent = [c for c in expected if c not in ratings.columns]
    if set(absent) & set(totals):
        raise ValueError(f"playtype: season {season} no team adjusted ratings {absent}")
    adj = [c for c in expected if c in ratings.columns]
    if ratings.select(pl.any_horizontal(pl.col(adj).is_nan()).any()).item():
        raise ValueError(f"playtype: season {season} NaN adjusted ratings")
    if ratings.select(pl.any_horizontal(pl.col(totals).is_null()).any()).item():
        raise ValueError(f"playtype: season {season} null team adjusted ratings {totals}")
    # A per-play-type cell is null exactly where that side has no Synergy row for the team:
    # sdv-py's own nulls must sit there, and its filled values there are nulled.
    for col in adj:
        if col in totals:
            continue
        side, pt = col.removeprefix("adj_").split("_ppp_", 1)
        frame = off if side == "off" else dfn
        have = frame.filter(pl.col("play_type") == pt)["team_id"].unique().to_list()
        if set(have) & set(ratings.filter(pl.col(col).is_null())["team_id"].to_list()):
            raise ValueError(f"playtype: season {season} null {col} for a team with input")
        ratings = ratings.with_columns(
            pl.when(pl.col("team_id").is_in(have)).then(pl.col(col)).alias(col)
        )
    # (team, play type) pairs with no Synergy row, per side, over the game log's teams, leaving
    # out NO_DEFENSIVE_SYNERGY on defense: complete seasons 2016-2026 have none; early in a
    # season no player has passed the capture minimum yet.
    teams = log["team_id"].unique().to_list()
    missing = 0
    for frame, pts in (
        (off, SYNERGY_PLAY_TYPES),
        (dfn, [pt for pt in SYNERGY_PLAY_TYPES if pt not in NO_DEFENSIVE_SYNERGY]),
    ):
        have = set(zip(frame["team_id"].to_list(), frame["play_type"].to_list()))
        missing += sum((t, pt) not in have for t in teams for pt in pts)
    abbr = (
        log.sort("game_date").unique("team_id", keep="last").select("team_id", "team_abbreviation")
    )
    out = ratings.join(abbr, on="team_id", how="left").select(
        pl.lit(season, pl.Int64).alias("season"),
        "team_id",
        "team_abbreviation",
        pl.exclude("team_id", "team_abbreviation"),
    )
    meta = {
        "games": log["game_id"].n_unique(),
        # min / max over the teams on both sides (missing teams are in out_of_band_teams)
        "synergy_pts_ratio_min": _round(ratio["ratio"].min()),
        "synergy_pts_ratio_max": _round(ratio["ratio"].max()),
        "synergy_pts_ratio_league": round(float(ratio["pts"].sum() / ratio["box_pts"].sum()), 4),
        "synergy_pts_out_of_band_teams": sorted(out_band["team_id"].to_list()),
        "missing_play_type_cells": missing,
        "absent_play_type_columns": absent,
        "inputs": {"raw_store_sha": _git_sha(raw_store_dir)},
    }
    return {f"nba_playtype_{season}": out}, meta


# ---------------------------------------------------------------------------
# Stage 13: play context
# ---------------------------------------------------------------------------

_OFF = [f"off_player_{i}" for i in range(1, 6)]
#: Columns both frames get from build_possessions over the same payload: a matched possession must agree.
_DRIFT_COLS = ("offense_team_id", "start_order_index", "end_order_index", "points")


def play_context_tables(
    season: int,
    *,
    compile_season: Callable[[int], Optional[pl.DataFrame]],
    fetch_pbp: Callable[[str], dict],
    lineup_min_poss: int = LINEUP_MIN_POSS,
    game_log: Optional[pl.DataFrame] = None,
) -> Optional[tuple[dict[str, pl.DataFrame], dict]]:
    """``({team, player, lineup, shots}, meta)`` play-context tables for one regular season.

    Args:
        season: END year.
        compile_season: END year -> stage 01's regular-season possessions (``compile_nba_season``,
            lineups attached), or ``None`` when the season has no games yet.
        fetch_pbp: game id -> the raw ``playbyplayv3`` payload (raw store, read-only).
        lineup_min_poss: ``lineup_play_context`` min_poss.
        game_log: the captured regular-season game log (``game_id``, ``game_date``, ``wl``). The
            compiler logs and skips a game it cannot build, so coverage and the per-game floors are
            measured against :func:`expected_games`.
    """
    from sportsdataverse.nba import (
        add_play_context,
        build_play_context_shots,
        lineup_play_context,
        player_play_context,
        team_play_context,
    )
    from sportsdataverse.nba.nba_enhanced_pbp import enhanced_pbp_from_payload
    from sportsdataverse.nba.nba_play_context import (
        _ctg_filtered,
        _league_non_transition_ppp,
    )

    poss = compile_season(season)
    if poss is None or poss.height == 0:
        return None
    ctx_frames, shot_frames = [], []
    for gid in poss["game_id"].unique().sort().to_list():
        enh = enhanced_pbp_from_payload(fetch_pbp(gid))
        ctx = add_play_context(enh)
        ctx_frames.append(ctx)
        shot_frames.append(build_play_context_shots(ctx, enh))
    ctx = pl.concat(ctx_frames, how="diagonal_relaxed")
    # add_play_context and compile_nba_season both number possessions with build_possessions over the
    # same payload, so (game_id, possession_number) carries the lineups across. Any disagreement on a
    # matched possession means the numbering drifted, and the join would credit the wrong players.
    keys = ["game_id", "possession_number"]
    lineups = poss.select(*keys, *[pl.col(c).alias(f"_l_{c}") for c in _DRIFT_COLS], *_OFF)
    for k in keys:
        if ctx.schema[k] != lineups.schema[k]:
            raise TypeError(
                f"play-context: {k} dtype {ctx.schema[k]} vs {lineups.schema[k]} before the lineup join"
            )
    if not lineups.select(keys).is_unique().all():
        raise ValueError(f"play-context: season {season} lineups repeat a {keys} key")
    joined = ctx.join(lineups, on=keys, how="left")
    if joined.height != ctx.height:
        raise ValueError(f"play-context: season {season} lineup join changed the row count")
    matched = pl.col("_l_offense_team_id").is_not_null()
    drift = joined.filter(
        matched & pl.any_horizontal([pl.col(c).ne_missing(pl.col(f"_l_{c}")) for c in _DRIFT_COLS])
    ).height
    if drift:
        raise ValueError(
            f"play-context: season {season} {drift} possessions disagree between play context and "
            f"lineups on {_DRIFT_COLS}"
        )
    joined = joined.drop([f"_l_{c}" for c in _DRIFT_COLS])
    with_lineup = joined.filter(pl.all_horizontal(pl.col(_OFF).is_not_null()))
    coverage = with_lineup.height / joined.height
    if coverage < MIN_LINEUP_COVERAGE:
        raise ValueError(
            f"play-context: season {season} lineup coverage {coverage:.4f} < {MIN_LINEUP_COVERAGE}"
        )
    # ONE league baseline for every rollup (the on/off and lineup tables would otherwise each compute
    # their own from a subset), from the season-wide CTG-filtered possessions.
    league = _league_non_transition_ppp(_ctg_filtered(joined), None)
    kw = {"league_non_transition_ppp": league}
    season_col = pl.lit(season, pl.Int64).alias("season")
    tables = {
        f"nba_play_context_team_{season}": team_play_context(joined, **kw),
        f"nba_play_context_player_{season}": player_play_context(with_lineup, **kw),
        f"nba_play_context_lineup_{season}": lineup_play_context(
            with_lineup, min_poss=lineup_min_poss, **kw
        ),
        f"nba_play_context_shots_{season}": pl.concat(shot_frames, how="diagonal_relaxed"),
    }
    meta = {
        **_coverage_meta(game_log, set(_game_ids(poss["game_id"]))),
        "lineup_coverage": round(coverage, 5),
        "lineup_min_poss": lineup_min_poss,
        "league_non_transition_ppp": round(league, 3),
    }
    return {k: v.select(season_col, pl.all()) for k, v in tables.items()}, meta


# ---------------------------------------------------------------------------
# Shared driver
# ---------------------------------------------------------------------------

#: Floor kinds: "count" (absolute; scaled by games / full games for an in-progress season past
#: its due date), "per_game" (rows >= value x ``built_games``: the expected games plus any built
#: game the log lacks, see :func:`expected_games`; else ``games``), "teams" (exactly teams_in(season)).
STAGES: dict[str, dict[str, Any]] = {
    "shot-value": {
        "tag": "nba_shot_value",
        "first": 1997,
        "floors": {
            "nba_shot_value": ("count", MIN_SHOT_VALUE_PLAYERS),
            "nba_shot_xfg": ("per_game", MIN_SHOT_XFG_PER_GAME),
        },
        "inputs": "hoopR-nba-stats-data nba_stats/shots/parquet/shots_{season}.parquet (the nba_stats_shots "
        "release source) + the raw store's leaguegamelog for the game count",
        "caveats": [
            "The shot-make booster was trained on 2022-23..2024-25 regular seasons and walk-forward checked "
            "2019-2026: 2023-2025 are in-sample, and xfg for seasons before 2019 is an extrapolation.",
            "xfg is recentered per season (one logit shift, recorded as xfg_logit_shift) so the regular-season "
            "mean equals the observed make rate; the booster's raw value is xfg_booster. talent_pct, exp_makes "
            "and xpoints read the recentered xfg.",
            "sub_type (the shot's play-by-play label, e.g. 'Driving Finger Roll Layup') is written after the "
            "play and the booster reads it, so xfg credits part of the shooter's skill to the shot.",
            "Through 2009-10 the feed files most rim attempts at (0, 0), location not recorded: dunks, layups and tip-ins "
            "there are scored from 2 ft (x_legacy and y_legacy stay 0), and the other 1% to 2% are left out.",
            "zone_value_map is not published: the shots table carries no shot_zone columns.",
            "talent / selection read regular-season attempts only (season_type_id '2'), min 50 attempts; "
            "nba_shot_xfg keeps every season type. team_id is the team with the player's most attempts.",
        ],
    },
    "tracking-value": {
        "tag": "nba_tracking_value",
        "first": 2014,
        "floors": {"nba_tracking_value": ("count", MIN_TRACKING_PLAYERS)},
        "inputs": "hoopR-nba-stats-raw leaguedashptstats/{season}/regular-season_*_totals.json + "
        "playerindex/{season}.json",
        "caveats": [
            "Regular season, Totals. Baselines are within guard/wing/big buckets from the raw store's playerindex.",
            "pass value uses passes as the denominator (fetch_potential_assists=False: that path is per-player live).",
            "rim protection uses the leaguedash Defense rim band (source='leaguedash').",
            "Outer join of the six families on (season, player_id, team_id); a family's columns are null for a "
            "player it does not list. touch points are renamed touch_pts.",
        ],
    },
    "playtype": {
        "tag": "nba_playtype",
        "first": 2016,
        "floors": {"nba_playtype": ("teams", None)},
        "inputs": "hoopR-nba-stats-raw synergyplaytypes/{season}/regular-season_*_totals.json + "
        "leaguegamelog/{season}/regular-season.json",
        "caveats": [
            "Team totals are summed PLAYER rows of the Synergy capture (the store holds player-level play types); "
            f"summed points are checked against game-log points (band {PLAYTYPE_PTS_RATIO_BAND}): per team for a "
            "complete season; for an in-progress one the league-wide ceiling always, and past its due date "
            "the league-wide band and the per-team ceiling.",
            "A per-play-type adj_*_ppp_* cell is null where the team has no Synergy row for that side and play "
            f"type: always adj_def_ppp_ for {', '.join(NO_DEFENSIVE_SYNERGY)} (no defensive capture exists), "
            "and early in a season where no player has passed the capture minimum yet (card: "
            "missing_play_type_cells). adj_off / adj_def / adj_net are never null.",
            "Regular season only; the schedule is the team game log's opponent pairs.",
        ],
    },
    "play-context": {
        "tag": "nba_play_context",
        "first": 1997,
        "floors": {
            "nba_play_context_team": ("teams", None),
            "nba_play_context_player": ("count", MIN_PLAY_CONTEXT_PLAYERS),
            "nba_play_context_lineup": ("count", MIN_PLAY_CONTEXT_LINEUPS),
            "nba_play_context_shots": ("per_game", MIN_PLAY_CONTEXT_SHOTS_PER_GAME),
        },
        "inputs": "hoopR-nba-stats-raw playbyplayv3/{season}/*.json (+ gamerotation / boxscore captures via "
        "compile_nba_season for lineups)",
        "caveats": [
            "Regular season only. Possession-level rows are not published (size).",
            "Transition window 6.0 s, fitted on 3 games.",
            "Garbage time is margin-only (starters_on_court not supplied). Before 2017-18 the feed blanks the "
            "score on plays that don't score; the last score is carried forward over them.",
            f"Lineup table lists lineups with >= {LINEUP_MIN_POSS} possessions (CTG's display cut); player and "
            "lineup tables use possessions whose five offensive players are known (team table uses every "
            "possession). All three share one league non-transition baseline.",
        ],
    },
}


def _today() -> _dt.date:
    return _dt.datetime.now(_dt.timezone.utc).date()


def due_date(season: int) -> _dt.date:
    """Regular-season games exist by Nov 15 of the start year (builders.stale_empty_log_warning's rule)."""
    return _dt.date(season - 1, 11, 15)


def _check_floors(
    stage: str,
    s: int,
    rows: dict[str, int],
    games: Optional[int],
    partial: bool,
    built: Optional[int] = None,
) -> dict:
    """``{table: (rows, floor)}`` for every table under its floor (empty when all pass)."""
    frac = 1.0
    if partial and games:
        frac = min(1.0, games / _full_games(s))
    low = {}
    for table, (kind, value) in STAGES[stage]["floors"].items():
        n = rows.get(table, 0)  # a missing table scores 0 rows
        if kind == "teams":
            if n != teams_in(s):
                low[table] = (n, f"== {teams_in(s)}")
        elif kind == "per_game":
            g = games if built is None else built
            if g is None:
                raise ValueError(f"{stage}: season {s} has no game count for a per-game floor")
            if n < value * g:
                low[table] = (n, value * g)
        else:
            floor = math.ceil(value * frac)
            if n < floor:
                low[table] = (n, floor)
    return low


def _max_xfg_gap(season: int) -> float:
    return MAX_XFG_GAP_FROM_2019 if season >= 2019 else MAX_XFG_GAP_BEFORE_2019


def _gate(stage: str, s: int, meta: dict, partial: bool, early: bool) -> None:
    """Stage level checks that depend on whether the season is complete / past its due date."""
    if stage == "shot-value":
        cov = meta.get("game_coverage")
        if cov is None:  # every written season has measured coverage, partial ones too
            raise ValueError(
                f"shot-value: season {s} has no game log to measure shot coverage against "
                "(pass --raw-store-dir); not written"
            )
        if cov is not None and cov < MIN_SHOT_GAME_COVERAGE:
            raise ValueError(
                f"shot-value: season {s} shots cover {cov} of the game log's expected games "
                "(one night's lag tolerated); not written"
            )
        gap, band = meta["xfg_gap_before_recenter"], _max_xfg_gap(s)
        if abs(gap) > band and not early:
            raise ValueError(
                f"shot-value: season {s} mean booster xfg is {gap:+.4f} off the make rate "
                f"(band +-{band}); not written"
            )
    elif stage == "play-context":
        cov = meta.get("game_coverage")
        if cov is None:
            raise ValueError(
                f"play-context: season {s} has no game log to measure game coverage against; not written"
            )
        if cov is not None and cov < 1.0:
            raise ValueError(
                f"play-context: season {s} compiled {cov} of the game log's expected games (the "
                "compiler skips a game it cannot build; one night's lag tolerated); not written"
            )
    elif stage == "playtype":
        lo, hi = PLAYTYPE_PTS_RATIO_BAND
        if not partial:
            out = meta["synergy_pts_out_of_band_teams"]
            if out:
                raise ValueError(
                    f"playtype: season {s} Synergy points / box points outside [{lo}, {hi}] (or a "
                    f"team missing on one side) for {len(out)} teams, e.g. {out[:3]}; not written"
                )
            if meta["missing_play_type_cells"] or meta["absent_play_type_columns"]:
                raise ValueError(
                    f"playtype: season {s} has {meta['missing_play_type_cells']} null "
                    f"per-play-type adjusted cells (absent columns {meta['absent_play_type_columns']}) "
                    "in a complete season; not written"
                )
            return
        league, top = meta["synergy_pts_ratio_league"], meta["synergy_pts_ratio_max"]
        # The ceiling always applies: a doubled feed shows from the first capture.
        if league > hi or (not early and league < lo):
            raise ValueError(
                f"playtype: season {s} league-wide Synergy points / box points {league} "
                f"outside [{lo if not early else 0}, {hi}]; not written"
            )
        if not early and top is not None and top > hi:
            raise ValueError(
                f"playtype: season {s} a team's Synergy points / box points {top} over the "
                f"ceiling {hi}; not written"
            )


def _write(frame: pl.DataFrame, out_dir: Path, stem: str) -> None:
    path = out_dir / f"{stem}.parquet"
    frame.write_parquet(path)
    frame.write_csv(path.with_suffix(".csv"))
    write_rds(frame, path.with_suffix(".rds"), cls=list(RDS_CLASS))


def build_stage(
    stage: str,
    seasons: list[int],
    out_dir: Path,
    build_season: Callable[[int], Optional[tuple[dict[str, pl.DataFrame], dict]]],
    *,
    allow_partial: bool = False,
) -> list[dict]:
    """Build and write every season; returns one card season row per season written."""
    newest = max(seasons)
    out_dir.mkdir(parents=True, exist_ok=True)
    built = []
    for s in sorted(seasons):
        res = build_season(s)
        if res is None or not res[0]:  # no input (or no tables), not an input scoring 0 rows
            if s != newest:
                raise ValueError(
                    f"{stage}: season {s} has no input, but a later season was requested"
                )
            if _today() > due_date(s):
                raise ValueError(
                    f"{stage}: season {s} has no input on {_today()}, past its due date {due_date(s)}; "
                    "check the raw store / shots refresh"
                )
            print(f"{stage}: season={s} has no input yet; not written", flush=True)
            continue
        tables, meta = res
        rows = {k.rsplit("_", 1)[0]: t.height for k, t in tables.items()}  # stem minus "_{season}"
        # A season whose game log is full is complete even under --allow-partial (the nightly
        # keeps running into June). ponytail: a shortened season (1999, 2012, 2020 style) built
        # with --allow-partial stays partial; rebuild it without the flag once it ends.
        games = meta.get("games")
        partial = allow_partial and s == newest and (games or 0) < _full_games(s)
        early = partial and _today() <= due_date(s)
        _gate(stage, s, meta, partial, early)
        low = _check_floors(stage, s, rows, games, partial, meta.get("built_games"))
        floors = STAGES[stage]["floors"]
        # Before the due date only count and team floors are waived (opening night has 6 teams
        # in the log); per-game floors are scale-free and always apply.
        if low and (not early or any(floors[t][0] == "per_game" for t in low)):
            raise ValueError(
                f"{stage}: season {s} under its row floor (rows, floor): {low}; not written"
            )
        if low:
            print(
                f"{stage}: season={s} under its floor {low}; waived before {due_date(s)}",
                flush=True,
            )
            empty = [t for t in floors if not rows.get(t)]
            if empty and (len(empty) == len(floors) or any(floors[t][0] != "count" for t in empty)):
                print(f"{stage}: season={s} empty tables {empty}; not written", flush=True)
                continue
        for stem, frame in tables.items():
            _write(frame, out_dir, stem)
        built.append(
            {
                "season": s,
                "rows": rows,
                "partial": partial,
                **{k: v for k, v in meta.items()},
                "sdv_py_version": _pkg_version("sportsdataverse"),
                "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
            }
        )
        print(f"{stage}: season={s} rows={rows} -> {out_dir}", flush=True)
    return built


def card_name(tag: str) -> str:
    return f"{tag}_card.json"


def write_card(stage: str, tag: str, out_dir: Path, built: list[dict]) -> Path:
    spec = STAGES[stage]
    card = {
        "dataset": tag,
        "producer": "hoopR-nba-stats-data/python/nba_model_publish",
        "model": f"sportsdataverse (sdv-py) {stage.replace('-', '_')} functions",
        "inputs": spec["inputs"],
        "row_floors": {k: list(v) for k, v in spec["floors"].items()},
        "caveats": spec["caveats"],
        "seasons": built,
    }
    path = out_dir / card_name(tag)
    path.write_text(json.dumps(card, indent=2), encoding="utf-8")
    return path


def merge_card(path: Path, base: Optional[dict]) -> None:
    """Keep the release card's other seasons: a one-season nightly must not drop the history."""
    card = json.loads(path.read_text(encoding="utf-8"))
    rows = {int(r["season"]): r for r in (base or {}).get("seasons", [])}
    rows.update({int(r["season"]): r for r in card["seasons"]})
    card["seasons"] = [rows[s] for s in sorted(rows)]
    path.write_text(json.dumps(card, indent=2), encoding="utf-8")


def _builder(
    stage: str, args: Any
) -> Callable[[int], Optional[tuple[dict[str, pl.DataFrame], dict]]]:
    raw = getattr(args, "raw_store_dir", None)
    if raw and _is_url_root(str(raw)):
        raise SystemExit(f"{stage}: --raw-store-dir must be a local checkout, got {raw}")
    if not raw:  # an empty value would make every read miss
        raise SystemExit(f"{stage}: --raw-store-dir is empty")
    if stage == "shot-value":
        shots = Path(args.shots_dir) if args.shots_dir else SHOTS_DIR
        return lambda s: shot_value_tables(s, shots, raw)
    if stage == "tracking-value":
        return lambda s: tracking_value_table(s, raw)
    if stage == "playtype":
        return lambda s: playtype_table(s, raw)
    import sportsdataverse.nba as sdv_nba
    from sportsdataverse.nba.nba_possessions import _fetch_pbp
    from sportsdataverse.nba.nba_season_compile import _game_cache_key

    from .builders import skip_empty_capture

    cache_dir, resume = _pc_cache_dir(args.cache_dir, raw)

    def compile_and_evict(s: int) -> Optional[pl.DataFrame]:
        poss = sdv_nba.compile_nba_season(
            s,
            season_type="Regular Season",
            lineup_source=args.lineup_source,
            cache_dir=str(cache_dir),
            resume=resume,
            delay_s=0.0,
            raw_store_dir=raw,
            raw_store_readonly=True,
        )
        # A game whose "auto" lineups did not come from its gamerotation is never kept in the cache:
        # its fallback (quarter box, pbp) depends on captures that can land later (the rotation,
        # boxscoretraditionalv3 periods), and an added file never moves the scope. So it compiles
        # again every run. ponytail: 1 of 1,230 games in 2025 and 4 of 363 in 2027 (sdv-data cache,
        # 2026-12-13); per-source mtime checks if that grows. A run killed before this line leaves
        # one cached fallback that the next run reads once and then evicts.
        if poss is not None and args.lineup_source == "auto" and "lineup_source" in poss.columns:
            fallback = poss.filter(pl.col("lineup_source") != "rotation")["game_id"].unique()
            for gid in fallback.cast(pl.Utf8).to_list():
                (cache_dir / _game_cache_key(gid, "auto")).unlink(missing_ok=True)
        return poss

    compile_season = skip_empty_capture(
        compile_and_evict,
        raw,
        "Regular Season",
        label="play-context",
    )  # an empty log past its due date makes build_stage raise, before any upload
    sha = _git_sha(raw)

    def build(s: int):
        res = play_context_tables(
            s,
            compile_season=compile_season,
            fetch_pbp=lambda gid: _fetch_pbp(gid, "00", raw_store_dir=raw, raw_store_readonly=True),
            lineup_min_poss=LINEUP_MIN_POSS
            if args.lineup_min_poss is None
            else args.lineup_min_poss,
            game_log=_game_log(raw, s),
        )
        if res is not None:
            res[1]["inputs"] = {"raw_store_sha": sha}
        return res

    return build


def run(stage: str, args: Any) -> int:
    """CLI body shared by the four subcommands (``nba_model_publish <stage>``)."""
    spec = STAGES[stage]
    tag = args.tag or spec["tag"]
    out = Path(args.out)
    # The uploader picks files by season and extension: another table's files in --out would ride
    # along. Only this stage's own tables qualify, whatever --tag says.
    own = re.compile(rf"({'|'.join(map(re.escape, spec['floors']))})_\d{{4}}\.(parquet|rds|csv)")
    cards = {card_name(spec["tag"]), card_name(tag)}
    stray = [
        f.name
        for f in (sorted(out.iterdir()) if out.is_dir() else [])
        if f.suffix in (".parquet", ".rds", ".csv", ".json")
        and not own.fullmatch(f.name)
        and f.name not in cards
    ]
    if stray:
        raise SystemExit(
            f"{stage}: {out} holds other tables' files {stray[:3]}; use an empty --out"
        )
    if min(args.seasons) < spec["first"]:
        raise SystemExit(f"{stage}: seasons start at {spec['first']}, got {min(args.seasons)}")

    built = build_stage(
        stage, args.seasons, out, _builder(stage, args), allow_partial=args.allow_partial
    )
    if not built:
        print(f"{stage}: no season built (no input yet); nothing to publish")
        return 0
    card = write_card(stage, tag, out, built)
    seasons = [b["season"] for b in built]
    if not (args.publish or args.dry_run):
        print(f"publish: skipped seasons={len(seasons)} -> {out} (pass --publish or --dry-run)")
        return 0
    if not args.dry_run:  # a dry run stays offline: the card is planned as built
        from .builders import published_model_card

        merge_card(card, published_model_card(args.repo, tag, card.name))
    res = upload_artifacts(
        out,
        tag,
        args.repo,
        seasons=seasons,
        exts=("parquet", "rds", "csv"),
        notes=NOTES[spec["tag"]],
        dry_run=args.dry_run,
    )
    failed = list(res.get("failed") or [])
    uploaded, files = res["uploaded"], len(res["files"])
    if failed:  # the card describes the seasons on the release: never post it over a partial upload
        print(f"publish: {len(failed)} data uploads failed; card not uploaded")
    else:
        card_res = upload_artifacts(
            out,
            tag,
            args.repo,
            pattern=card.name,
            notes=NOTES[spec["tag"]],
            dry_run=args.dry_run,
        )
        failed = list(card_res.get("failed") or [])
        uploaded, files = (
            uploaded + card_res["uploaded"],
            files + len(card_res["files"]),
        )
    suffix = " (dry-run)" if args.dry_run else ""
    print(
        f"publish: seasons={len(seasons)} uploaded={uploaded} files={files}"
        f"{f' failed={len(failed)}' if failed else ''} -> {args.repo}:{tag}{suffix}"
    )
    return 1 if failed else 0
