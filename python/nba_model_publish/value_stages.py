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

* the newest requested season with no input yet is skipped with a message; an earlier
  season with no input raises;
* every output table has a per-season row floor (``MIN_*`` below); a season under it
  raises, except the newest season under ``--allow-partial`` (the in-season nightly);
* nothing built -> exit 0 and upload nothing; no upload without ``--publish``
  (``--dry-run`` builds and plans only); an ``--out`` holding other tables' files is
  refused before any build.
"""

from __future__ import annotations

import datetime as _dt
import json
from importlib.metadata import version as _pkg_version
from pathlib import Path
from typing import Any, Callable, Optional

import polars as pl
from nba_data_build.publish import upload_artifacts
from nba_data_build.reshape.io import RDS_CLASS
from sportsdataverse._rds import write_rds
from sportsdataverse.errors import RawStoreMissError
from sportsdataverse.nba.nba_possessions import _http_get_json, _is_url_root, _resolve_store_root
from sportsdataverse.nba.nba_stats_parsers import parse_nba_stats_result_sets

REPO_ROOT = Path(__file__).resolve().parents[2]
#: The committed shots tree the daily processor writes (the nba_stats_shots release source).
SHOTS_DIR = REPO_ROOT / "nba_stats" / "shots" / "parquet"

# ---------------------------------------------------------------------------
# Row floors. Each sits strictly BELOW the value observed on real data, measured
# 2026-12-13 on the committed trees / the local hoopR-nba-stats-raw checkout
# (ec07b487, 2026-12-12). A floor is a regression detector: never lower one to
# make a build pass; a re-derivation records the new observation here.
# ---------------------------------------------------------------------------

#: nba_shot_value: players with >= 50 located regular-season attempts.
#: Observed min 344 (1999, lockout season) over the complete seasons 1997-2026; 2025: 469.
MIN_SHOT_VALUE_PLAYERS = 300
#: nba_shot_xfg: scored (located 2/3) attempts, all season types.
#: Observed min 123,234 (1999, lockout); 2025: 235,140.
MIN_SHOT_XFG_ROWS = 100_000
#: nba_tracking_value: player rows (outer join of the six families).
#: Observed min 476 (2016) over 2014-2026; 2025: 569.
MIN_TRACKING_PLAYERS = 400
#: nba_playtype: teams. Observed 30 in every season 2016-2026.
MIN_PLAYTYPE_TEAMS = 29
#: nba_play_context_team: offenses. Observed 29 (1997-2004) and 30 (2005-2026).
MIN_PLAY_CONTEXT_TEAMS = 28
# The three floors below were measured on the committed stage-01 regular-season
# possessions (nba_stats/possessions, rows with five known offensive players), the
# same possessions this stage rolls up, and the committed shots tree; not on a
# published play-context build (none exists yet).
#: nba_play_context_player: (player, offense) rows. Observed min 456 (2003).
MIN_PLAY_CONTEXT_PLAYERS = 400
#: nba_play_context_lineup: lineups with >= LINEUP_MIN_POSS possessions. Observed min 470 (1999).
MIN_PLAY_CONTEXT_LINEUPS = 400
#: nba_play_context_shots: field-goal attempts. Observed min 113,377 (1999) regular-season
#: located FGA in the committed shots tree.
MIN_PLAY_CONTEXT_SHOTS = 100_000

#: lineup_play_context min_poss: a lineup needs 50 regular-season possessions to be listed.
LINEUP_MIN_POSS = 50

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
# Raw store
# ---------------------------------------------------------------------------


def store_json(raw_store_dir: str, rel: str) -> Optional[dict]:
    """A committed season-level capture as its raw ``{resultSets: ...}`` dict; ``None`` when absent.

    ``raw_store_dir`` is the ``nba_stats/json`` root (local dir or http(s) base). Unlike
    ``nba_raw_store_season_frame`` this keeps "absent" apart from "captured with 0 rows".
    """
    root = _resolve_store_root(rel.split("/", 1)[0], raw_store_dir)
    if not root:
        return None
    if _is_url_root(root):
        return _http_get_json(root.rstrip("/") + "/" + rel)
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


# ---------------------------------------------------------------------------
# Stage 10: shot value
# ---------------------------------------------------------------------------


def shot_value_tables(
    season: int, shots_dir: Path = SHOTS_DIR
) -> Optional[dict[str, pl.DataFrame]]:
    """``{nba_shot_value, nba_shot_xfg}`` for one season, or ``None`` when its shots file is absent."""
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
        .with_columns(
            pl.col("season").cast(pl.Int64),
            player_id=pl.col("person_id").cast(pl.Int64),
            shot_made_flag=made.cast(pl.Int64),
            base_fg_pct=pl.col("xfg"),
            xpoints=pl.col("xfg") * pl.col("shot_value"),
            actual_points=made.cast(pl.Float64) * pl.col("shot_value"),
        )
    )
    # Talent and selection read regular-season attempts only (season_type_id "2"); the
    # per-shot table keeps every season type.
    rs = scored.filter(pl.col("season_type_id") == "2")
    ident = (
        rs.group_by("player_id", "team_id")
        .agg(pl.len().alias("_n"), pl.col("player_name").last())
        .sort("player_id", "_n", "team_id", descending=[False, True, False])
        .unique("player_id", keep="first")
        .select("player_id", "player_name", "team_id")
    )
    value = (
        shooter_talent(rs)
        .join(shot_selection_quality(rs).drop("n_att"), on="player_id", how="full", coalesce=True)
        .join(ident, on="player_id", how="left")
        .select(
            pl.lit(season, pl.Int64).alias("season"),
            "player_id",
            "player_name",
            "team_id",
            pl.exclude("player_id", "player_name", "team_id"),
        )
        .sort("talent_pct", descending=True, nulls_last=True)
    )
    xfg = scored.select(
        "game_id",
        "season",
        "season_type_id",
        "period",
        "clock",
        "team_id",
        "person_id",
        "shot_value",
        "shot_distance",
        "x_legacy",
        "y_legacy",
        "action_type",
        "sub_type",
        "shot_result",
        "xfg",
        "xpoints",
    )
    return {f"nba_shot_value_{season}": value, f"nba_shot_xfg_{season}": xfg}


# ---------------------------------------------------------------------------
# Stage 11: tracking value
# ---------------------------------------------------------------------------


def _tracking_get(raw_store_dir: str, season: int) -> Callable[..., dict]:
    """``_get_fn`` for sdv-py's ``nba_tracking_*``: the season's committed Totals capture, raising on a miss."""

    def get(
        *, pt_measure_type: str, season: str, per_mode_simple: str, player_or_team: str, **_: Any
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


def tracking_value_table(season: int, raw_store_dir: str) -> Optional[dict[str, pl.DataFrame]]:
    """``{nba_tracking_value}`` for one season; ``None`` when the season has no tracking capture yet."""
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
        raw_store_dir, f"leaguedashptstats/{season}/regular-season_rebounding_totals.json"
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
    out = ident
    for f in frames:
        f = f.rename({k: v for k, v in _TRACKING_RENAMES.items() if k in f.columns})
        values = [c for c in f.columns if c not in (*keys, *_TRACKING_IDENT, "league_id", "source")]
        out = out.join(f.select(*keys, *values), on=keys, how="left")
    out = out.with_columns(
        pl.col("season").cast(pl.Int64), pl.col("player_id", "team_id").cast(pl.Int64)
    )
    return {f"nba_tracking_value_{season}": out.sort("player_id")}


# ---------------------------------------------------------------------------
# Stage 12: play type
# ---------------------------------------------------------------------------


def _synergy_team_totals(raw_store_dir: str, season: int, grouping: str) -> pl.DataFrame:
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
    rows = pl.concat([f for f in frames if f.height], how="diagonal_relaxed")
    # The capture is PLAYER-level: team totals are the sum of the team's player rows.
    return rows.group_by(pl.col("team_id").cast(pl.Int64), "play_type").agg(
        pl.col("poss").cast(pl.Float64).sum(), pl.col("pts").cast(pl.Float64).sum()
    )


def playtype_table(season: int, raw_store_dir: str) -> Optional[dict[str, pl.DataFrame]]:
    """``{nba_playtype}`` for one season; ``None`` when its synergy or game-log capture is absent or empty."""
    from sportsdataverse.nba.nba_playtype import nba_playtype_ratings

    first = store_json(
        raw_store_dir, f"synergyplaytypes/{season}/regular-season_transition_offensive_totals.json"
    )
    log = store_json(raw_store_dir, f"leaguegamelog/{season}/regular-season.json")
    if first is None or log is None or _frame(log).height == 0:
        return None
    games = _frame(log).select(
        pl.col("game_id").cast(pl.Utf8),
        pl.col("team_id").cast(pl.Int64),
        pl.col("team_abbreviation"),
    )
    pairs = games.join(games.select("game_id", opp_team_id="team_id"), on="game_id")
    schedule = pairs.filter(pl.col("team_id") != pl.col("opp_team_id")).select(
        "team_id", "opp_team_id"
    )
    ratings = nba_playtype_ratings(
        _season_str(season),
        off_team=_synergy_team_totals(raw_store_dir, season, "offensive"),
        def_team=_synergy_team_totals(raw_store_dir, season, "defensive"),
        schedule=schedule,
    )
    abbr = games.select("team_id", "team_abbreviation").unique("team_id")
    out = ratings.join(abbr, on="team_id", how="left").select(
        pl.lit(season, pl.Int64).alias("season"),
        "team_id",
        "team_abbreviation",
        pl.exclude("team_id", "team_abbreviation"),
    )
    return {f"nba_playtype_{season}": out}


# ---------------------------------------------------------------------------
# Stage 13: play context
# ---------------------------------------------------------------------------

_OFF = [f"off_player_{i}" for i in range(1, 6)]


def play_context_tables(
    season: int,
    *,
    compile_season: Callable[[int], Optional[pl.DataFrame]],
    fetch_pbp: Callable[[str], dict],
    lineup_min_poss: int = LINEUP_MIN_POSS,
) -> Optional[dict[str, pl.DataFrame]]:
    """``{team, player, lineup, shots}`` play-context tables for one regular season.

    Args:
        season: END year.
        compile_season: END year -> stage 01's regular-season possessions (``compile_nba_season``,
            lineups attached), or ``None`` when the season has no games yet.
        fetch_pbp: game id -> the raw ``playbyplayv3`` payload (raw store, read-only).
        lineup_min_poss: ``lineup_play_context`` min_poss.
    """
    from sportsdataverse.nba import (
        add_play_context,
        build_play_context_shots,
        lineup_play_context,
        player_play_context,
        team_play_context,
    )
    from sportsdataverse.nba.nba_enhanced_pbp import enhanced_pbp_from_payload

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
    # same payload, so (game_id, possession_number) carries the lineups across; a different offense on a
    # matched possession means the numbering drifted, and the join would credit the wrong players.
    lineups = poss.select(
        "game_id", "possession_number", pl.col("offense_team_id").alias("_lineup_offense"), *_OFF
    )
    assert ctx.schema["game_id"] == lineups.schema["game_id"], (
        "game_id dtype mismatch before the lineup join"
    )
    joined = ctx.join(lineups, on=["game_id", "possession_number"], how="left")
    drift = joined.filter(
        pl.col("_lineup_offense").is_not_null()
        & (pl.col("_lineup_offense") != pl.col("offense_team_id"))
    ).height
    if drift:
        raise ValueError(
            f"season {season}: {drift} possessions changed offense between play context and lineups"
        )
    with_lineup = joined.filter(pl.all_horizontal(pl.col(_OFF).is_not_null())).drop(
        "_lineup_offense"
    )
    season_col = pl.lit(season, pl.Int64).alias("season")
    return {
        f"nba_play_context_team_{season}": team_play_context(joined.drop("_lineup_offense")).select(
            season_col, pl.all()
        ),
        f"nba_play_context_player_{season}": player_play_context(with_lineup).select(
            season_col, pl.all()
        ),
        f"nba_play_context_lineup_{season}": lineup_play_context(
            with_lineup, min_poss=lineup_min_poss
        ).select(season_col, pl.all()),
        f"nba_play_context_shots_{season}": pl.concat(shot_frames, how="diagonal_relaxed").select(
            season_col, pl.all()
        ),
    }


# ---------------------------------------------------------------------------
# Shared driver
# ---------------------------------------------------------------------------

#: Per stage: tag, first season, {table prefix: floor}, inputs, caveats.
STAGES: dict[str, dict[str, Any]] = {
    "shot-value": {
        "tag": "nba_shot_value",
        "first": 1997,
        "floors": {"nba_shot_value": MIN_SHOT_VALUE_PLAYERS, "nba_shot_xfg": MIN_SHOT_XFG_ROWS},
        "inputs": "hoopR-nba-stats-data nba_stats/shots/parquet/shots_{season}.parquet (the nba_stats_shots release source)",
        "caveats": [
            "The shot-make booster was trained on 2022-23..2024-25 regular seasons and walk-forward checked "
            "2019-2026; xfg for earlier seasons is an extrapolation.",
            "zone_value_map is not published: the shots table carries no shot_zone columns.",
            "talent / selection read regular-season attempts only (season_type_id '2'), min 50 attempts; "
            "nba_shot_xfg keeps every season type. team_id is the team with the player's most attempts.",
        ],
    },
    "tracking-value": {
        "tag": "nba_tracking_value",
        "first": 2014,
        "floors": {"nba_tracking_value": MIN_TRACKING_PLAYERS},
        "inputs": "hoopR-nba-stats-raw leaguedashptstats/{season}/regular-season_*_totals.json + playerindex/{season}.json",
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
        "floors": {"nba_playtype": MIN_PLAYTYPE_TEAMS},
        "inputs": "hoopR-nba-stats-raw synergyplaytypes/{season}/regular-season_*_totals.json + leaguegamelog/{season}/regular-season.json",
        "caveats": [
            "Team totals are summed PLAYER rows of the Synergy capture (the store holds player-level play types).",
            "Regular season only; the schedule is the team game log's opponent pairs.",
        ],
    },
    "play-context": {
        "tag": "nba_play_context",
        "first": 1997,
        "floors": {
            "nba_play_context_team": MIN_PLAY_CONTEXT_TEAMS,
            "nba_play_context_player": MIN_PLAY_CONTEXT_PLAYERS,
            "nba_play_context_lineup": MIN_PLAY_CONTEXT_LINEUPS,
            "nba_play_context_shots": MIN_PLAY_CONTEXT_SHOTS,
        },
        "inputs": "hoopR-nba-stats-raw playbyplayv3/{season}/*.json (+ gamerotation / boxscore captures via compile_nba_season for lineups)",
        "caveats": [
            "Regular season only. Possession-level rows are not published (size).",
            "Transition window 6.0 s, fitted on 3 games.",
            "Garbage time is margin-only (starters_on_court not supplied); before 2017-18 the feed blanks "
            "scores on non-scoring rows.",
            f"Lineup table lists lineups with >= {LINEUP_MIN_POSS} possessions; player and lineup tables use "
            "possessions whose five offensive players are known (team table uses every possession).",
        ],
    },
}


def _write(frame: pl.DataFrame, out_dir: Path, stem: str) -> None:
    path = out_dir / f"{stem}.parquet"
    frame.write_parquet(path)
    frame.write_csv(path.with_suffix(".csv"))
    write_rds(frame, path.with_suffix(".rds"), cls=list(RDS_CLASS))


def build_stage(
    stage: str,
    seasons: list[int],
    out_dir: Path,
    build_season: Callable[[int], Optional[dict[str, pl.DataFrame]]],
    *,
    allow_partial: bool = False,
) -> list[dict]:
    """Build and write every season; returns ``[{"season", "rows": {table: n}}]`` per season written."""
    spec = STAGES[stage]
    floors: dict[str, int] = spec["floors"]
    newest = max(seasons)
    out_dir.mkdir(parents=True, exist_ok=True)
    built = []
    for s in sorted(seasons):
        tables = build_season(s)
        if tables is None or all(t.height == 0 for t in tables.values()):
            if s == newest:
                print(f"{stage}: season={s} has no input yet; not written", flush=True)
                continue
            raise ValueError(f"{stage}: season {s} has no input, but a later season was requested")
        rows = {k.rsplit("_", 1)[0]: t.height for k, t in tables.items()}  # stem minus "_{season}"
        low = {k: (n, floors[k]) for k, n in rows.items() if n < floors[k]}
        if low and not (allow_partial and s == newest):
            raise ValueError(
                f"{stage}: season {s} under its row floor (rows, floor): {low}; not written"
            )
        if low:
            print(
                f"{stage}: season={s} under its floor {low}, written under --allow-partial",
                flush=True,
            )
        for stem, frame in tables.items():
            _write(frame, out_dir, stem)
        built.append({"season": s, "rows": rows})
        print(f"{stage}: season={s} rows={rows} -> {out_dir}", flush=True)
    return built


def card_name(tag: str) -> str:
    return f"{tag}_card.json"


def write_card(stage: str, out_dir: Path, built: list[dict]) -> Path:
    spec = STAGES[stage]
    card = {
        "dataset": spec["tag"],
        "producer": "hoopR-nba-stats-data/python/nba_model_publish",
        "model": f"sportsdataverse (sdv-py) {stage.replace('-', '_')} functions",
        "sdv_py_version": _pkg_version("sportsdataverse"),
        "inputs": spec["inputs"],
        "row_floors": spec["floors"],
        "caveats": spec["caveats"],
        "seasons": [{"season": b["season"], "rows": b["rows"]} for b in built],
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
    }
    path = out_dir / card_name(spec["tag"])
    path.write_text(json.dumps(card, indent=2), encoding="utf-8")
    return path


def published_card(repo: str, tag: str) -> Optional[dict]:
    """The card on the release; ``None`` only when it does not exist (any other failure raises)."""
    import requests

    r = requests.get(
        f"https://github.com/{repo}/releases/download/{tag}/{card_name(tag)}", timeout=60
    )
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()


def merge_card(path: Path, base: Optional[dict]) -> None:
    """Keep the release card's other seasons: a one-season nightly must not drop the history."""
    card = json.loads(path.read_text(encoding="utf-8"))
    rows = {int(r["season"]): r for r in (base or {}).get("seasons", [])}
    rows.update({int(r["season"]): r for r in card["seasons"]})
    card["seasons"] = [rows[s] for s in sorted(rows)]
    path.write_text(json.dumps(card, indent=2), encoding="utf-8")


def _builder(stage: str, args: Any) -> Callable[[int], Optional[dict[str, pl.DataFrame]]]:
    if stage == "shot-value":
        return lambda s: shot_value_tables(s, Path(args.shots_dir) if args.shots_dir else SHOTS_DIR)
    raw = args.raw_store_dir
    if not raw:  # an empty value would make every read miss
        raise SystemExit(f"{stage}: --raw-store-dir is empty")
    if stage == "tracking-value":
        return lambda s: tracking_value_table(s, raw)
    if stage == "playtype":
        return lambda s: playtype_table(s, raw)
    from sportsdataverse.nba import compile_nba_season
    from sportsdataverse.nba.nba_possessions import _fetch_pbp

    from .builders import skip_empty_capture

    compile_season = skip_empty_capture(
        lambda s: compile_nba_season(
            s,
            season_type="Regular Season",
            lineup_source=args.lineup_source,
            cache_dir=args.cache_dir,
            delay_s=0.0,
            raw_store_dir=raw,
            raw_store_readonly=True,
        ),
        raw,
        "Regular Season",
        label="play-context",
    )
    return lambda s: play_context_tables(
        s,
        compile_season=compile_season,
        fetch_pbp=lambda gid: _fetch_pbp(gid, "00", raw_store_dir=raw, raw_store_readonly=True),
        lineup_min_poss=LINEUP_MIN_POSS if args.lineup_min_poss is None else args.lineup_min_poss,
    )


def run(stage: str, args: Any) -> int:
    """CLI body shared by the four subcommands (``nba_model_publish <stage>``)."""
    spec = STAGES[stage]
    tag = args.tag or spec["tag"]
    out = Path(args.out)
    prefixes = tuple(f"{p}_" for p in spec["floors"]) + (spec["tag"] + "_",)
    # The uploader picks files by season and extension: another table's files in --out would ride along.
    stray = [
        f.name
        for f in (sorted(out.iterdir()) if out.is_dir() else [])
        if f.suffix in (".parquet", ".rds", ".csv", ".json") and not f.name.startswith(prefixes)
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
    card = write_card(stage, out, built)
    seasons = [b["season"] for b in built]
    if not (args.publish or args.dry_run):
        print(f"publish: skipped seasons={len(seasons)} -> {out} (pass --publish or --dry-run)")
        return 0
    if not args.dry_run:  # a dry run stays offline: the card is planned as built
        merge_card(card, published_card(args.repo, tag))
    res = upload_artifacts(
        out,
        tag,
        args.repo,
        seasons=seasons,
        exts=("parquet", "rds", "csv"),
        notes=NOTES[spec["tag"]],
        dry_run=args.dry_run,
    )
    card_res = upload_artifacts(
        out, tag, args.repo, pattern=card.name, notes=NOTES[spec["tag"]], dry_run=args.dry_run
    )
    failed = list(res.get("failed") or []) + list(card_res.get("failed") or [])
    suffix = " (dry-run)" if args.dry_run else ""
    print(
        f"publish: seasons={len(seasons)} uploaded={res['uploaded'] + card_res['uploaded']} "
        f"files={len(res['files']) + len(card_res['files'])}"
        f"{f' failed={len(failed)}' if failed else ''} -> {args.repo}:{tag}{suffix}"
    )
    return 1 if failed else 0
