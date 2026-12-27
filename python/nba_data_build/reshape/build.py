"""Reshape raw-store captures into the published season frames.

Pure functions over payloads already on disk — no network, so a season compiles
from a fixture tree and every builder is testable offline.

Season-level datasets are one payload per season, optionally spread over parameter
variants (measure type x season type x per mode) which are bound into a single
frame with the varying parameters carried as columns. Game-level datasets are one
payload per game, bound per season.

Ported from the WNBA reshaper (``wehoop-wnba-stats-data``): the v3 payload nesting
is identical across leagues, so the extractors are unchanged. Reads route through
:mod:`nba_data_build.reshape.raw`; ``season`` is the END year, which is also the
raw-store directory, so no season/dir logic lives here.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import polars as pl
from sportsdataverse.analytics.metric_curves import (
    OUTPUT_SCHEMA,
    SHOT_ATTEMPT_COLUMNS,
    metric_curves,
    shot_attempts,
)
from sportsdataverse.analytics.rolling_windows import OUTPUT_SCHEMA as ROLLING_SCHEMA
from sportsdataverse.analytics.rolling_windows import SHOT_COLUMNS, rolling_windows, shot_events
from sportsdataverse.nba.nba_team_strength import nba_team_strength_from_frames

from . import raw
from .datasets import Dataset

#: Split a word boundary, then a lower/digit-to-upper boundary. Two passes rather
#: than one lookahead so trailing acronyms survive: a naive split-before-capital
#: turns ``LeagueID`` into ``league_i_d``, and these are join keys -- a mangled id
#: column name breaks joins downstream instead of erroring here.
_WORD_THEN_CAP = re.compile(r"(.)([A-Z][a-z]+)")
_LOWER_THEN_CAP = re.compile(r"([a-z0-9])([A-Z])")


def snake(name: str) -> str:
    """``TEAM_ID`` / ``teamId`` / ``LeagueID`` -> ``team_id`` / ``league_id``.

    stats.com mixes SHOUTING_SNAKE (v2 resultSets) with camelCase (v3) and embeds
    acronyms in both, while the published datasets are snake_case throughout.
    """
    if name.isupper():
        return name.lower()
    out = _WORD_THEN_CAP.sub(r"\1_\2", name)
    out = _LOWER_THEN_CAP.sub(r"\1_\2", out)
    return out.lower().replace("__", "_")


def frame_from_result_set(
    headers: list[str], rows: list[list[Any]], extra: dict[str, Any] | None = None
) -> pl.DataFrame:
    """Build a frame from a resultSet, snake-casing columns.

    ``strict=False`` because stats.com occasionally flips a column's type between
    rows (an id arriving as int in one row and str in another); erroring there
    would abandon a whole season over one cell.
    """
    if not headers:
        return pl.DataFrame()
    cols = [snake(h) for h in headers]
    df = pl.DataFrame(
        {c: [r[i] if i < len(r) else None for r in rows] for i, c in enumerate(cols)},
        strict=False,
    )
    for key, value in (extra or {}).items():
        df = df.with_columns(pl.lit(value).alias(key))
    return df


#: Endpoints captured one file per team, so a capture's name is a team id and not
#: a parameter slug. Upstream gives them no season type: the published
#: ``season_type`` column stays, empty, instead of repeating ``team_id``.
TEAM_FILE_ENDPOINTS = frozenset({"commonteamroster"})


def _check_team_file_season(
    payload: Any, dataset: Dataset, season: int, variant: str | None
) -> None:
    """Refuse a team capture that was made for another season than its folder says.

    The raw store's 2026-09-30 move to END-year folders skipped ``commonteamroster``:
    its folders up to 2025 are still START years, so folder 2024 holds 2024-25. The
    published files are right (they predate the move), and a rebuild from those
    folders would replace each one with the following season's players.
    """
    parameters = payload.get("parameters") if isinstance(payload, dict) else None
    captured = str((parameters or {}).get("Season") or "")[:4]
    if captured.isdigit() and int(captured) != season - 1:
        raise ValueError(
            f"{dataset.key} {season}: {dataset.endpoint}/{season}/{variant}.json was captured for the "
            f"season starting in {captured}, not {season - 1}. Re-key the raw folder before rebuilding."
        )


def _variant_columns(variant: str | None) -> dict[str, str]:
    """Carry a capture's varying parameters into the frame as columns.

    Variant slugs are ``{season_type}_{measure_type}_{per_mode}`` (whichever axes an
    endpoint supports). Binding several variants without these would silently stack
    rows that mean different things -- Base next to Advanced with no way to tell.
    """
    if not variant:
        return {}
    parts = variant.split("_")
    names = ("season_type", "measure_type", "per_mode")
    return {n: p for n, p in zip(names, parts)}


def build_season_dataset(root: str | Path, dataset: Dataset, season: int) -> pl.DataFrame:
    """One season-level dataset, binding every captured parameter variant."""
    if dataset.endpoint is None:
        raise ValueError(f"{dataset.key} is derived; build it with its own builder")

    frames: list[pl.DataFrame] = []

    # Unparameterized capture lives at {endpoint}/{season}.json
    single = raw.read_season(root, dataset.endpoint, season)
    variants: list[tuple[str | None, Any]] = []
    if single is not None:
        variants.append((None, single))
    else:
        for stem in raw.list_variants(root, dataset.endpoint, season):
            # leaguegamelog keeps the player capture beside the team one as
            # {season_type}_p; binding both stacks team rows into player logs.
            if dataset.player_or_team and stem.endswith("_p") != (dataset.player_or_team == "P"):
                continue
            payload = raw.read_season(root, dataset.endpoint, season, stem)
            if payload is not None:
                variants.append((stem, payload))

    for variant, payload in variants:
        headers, rows = raw.result_set(payload, dataset.result_set)
        if not headers:
            continue
        if variant and dataset.player_or_team == "P":
            variant = variant.removesuffix("_p")
        if dataset.endpoint in TEAM_FILE_ENDPOINTS:
            _check_team_file_season(payload, dataset, season, variant)
            df = frame_from_result_set(headers, rows, {"season": season})
            frames.append(df.with_columns(pl.lit(None, dtype=pl.Utf8).alias("season_type")))
            continue
        extra = {"season": season, **_variant_columns(variant)}
        frames.append(frame_from_result_set(headers, rows, extra))

    if not frames:
        return pl.DataFrame()
    return frames[0] if len(frames) == 1 else pl.concat(frames, how="diagonal_relaxed")


def build_game_dataset(
    root: str | Path, dataset: Dataset, season: int, game_ids: list[str] | None = None
) -> pl.DataFrame:
    """One game-level dataset, bound across a season's captured games.

    Games with no capture are skipped rather than failing the season: a sweep is
    always partially complete, and a missing game should cost that game only.
    """
    if dataset.endpoint is None:
        raise ValueError(f"{dataset.key} is derived; build it with its own builder")

    if game_ids is None:
        game_ids = raw.season_game_ids(root, season) or raw.available_games(
            root, dataset.endpoint, season
        )

    frames: list[pl.DataFrame] = []
    for gid in game_ids:
        headers, rows = _game_result_set(root, dataset, gid)
        if not headers:
            continue
        extra = {"season": season, "game_id": gid, "season_type_id": gid[2:3]}
        frames.append(frame_from_result_set(headers, rows, extra))

    if not frames:
        return pl.DataFrame()
    return pl.concat(frames, how="diagonal_relaxed")


#: The v2 result-set columns each summary set is re-shaped to, so v3-sourced rows
#: land in the published v2 schema unchanged.
_SUMMARY_V3_HEADERS = {
    "Officials": ["OFFICIAL_ID", "FIRST_NAME", "LAST_NAME", "JERSEY_NUM"],
    "InactivePlayers": [
        "PLAYER_ID",
        "FIRST_NAME",
        "LAST_NAME",
        "JERSEY_NUM",
        "TEAM_ID",
        "TEAM_CITY",
        "TEAM_NAME",
        "TEAM_ABBREVIATION",
    ],
}


def summary_v3_result_set(payload: Any, name: str | None) -> tuple[list[str], list[list[Any]]]:
    """``boxscoresummaryv3`` officials / inactives as the v2 ``(headers, rows)``."""
    box = (payload or {}).get("boxScoreSummary") or {}
    if name == "Officials":
        rows = [
            [o.get("personId"), o.get("firstName"), o.get("familyName"), o.get("jerseyNum")]
            for o in box.get("officials") or []
        ]
    elif name == "InactivePlayers":
        rows = []
        for side in ("awayTeam", "homeTeam"):
            team = box.get(side) or {}
            for p in team.get("inactives") or []:
                rows.append(
                    [
                        p.get("personId"),
                        p.get("firstName"),
                        p.get("familyName"),
                        p.get("jerseyNum"),
                        team.get("teamId"),
                        team.get("teamCity"),
                        team.get("teamName"),
                        team.get("teamTricode"),
                    ]
                )
    else:
        raise ValueError(f"no v3 mapping for summary result set {name!r}")
    return _SUMMARY_V3_HEADERS[name], rows


def _game_result_set(
    root: str | Path, dataset: Dataset, gid: str
) -> tuple[list[str], list[list[Any]]]:
    """One game's rows for ``dataset``; empty when the game was never captured.

    ``boxscoresummaryv2`` returns blank Officials/InactivePlayers for most games
    since mid-2024-25, so a game with a captured ``boxscoresummaryv3`` payload
    reads that instead (-raw captures v3 from 2025); older games keep v2.
    """
    if dataset.endpoint == "boxscoresummaryv2":
        v3 = raw.read_game(root, "boxscoresummaryv3", gid)
        if v3 is not None:
            return summary_v3_result_set(v3, dataset.result_set)
    payload = raw.read_game(root, dataset.endpoint, gid)
    if payload is None:
        return [], []
    headers, rows = raw.result_set(payload, dataset.result_set)
    if dataset.endpoint == "hustlestatsboxscore":
        return _own_game_rows(headers, rows, gid)
    return headers, rows


def _own_game_rows(
    headers: list[str], rows: list[list[Any]], gid: str
) -> tuple[list[str], list[list[Any]]]:
    """Rows whose own ``GAME_ID`` is ``gid``; empty when there are none.

    The builders stamp ``game_id``, so a blank placeholder row would pass for a real one.
    """
    if "GAME_ID" in headers:
        at = headers.index("GAME_ID")
        rows = [r for r in rows if str(r[at]).zfill(10) == gid]
    return (headers, rows) if rows else ([], [])


#: The hustle counts: upstream serves them as floats (``7.0``).
_HUSTLE_COUNTS = (
    "contested_shots",
    "contested_shots_2_pt",
    "contested_shots_3_pt",
    "deflections",
    "charges_drawn",
    "screen_assists",
    "screen_ast_pts",
    "off_loose_balls_recovered",
    "def_loose_balls_recovered",
    "loose_balls_recovered",
    "off_boxouts",
    "def_boxouts",
    "box_out_player_team_rebs",
    "box_out_player_rebs",
    "box_outs",
)

_HUSTLE_BOX_OUTS = (
    "off_boxouts",
    "def_boxouts",
    "box_out_player_team_rebs",
    "box_out_player_rebs",
    "box_outs",
)
#: Served as 0 for every player before 2017-18: not tracked yet.
_HUSTLE_FROM_2018 = ("off_loose_balls_recovered", "def_loose_balls_recovered", *_HUSTLE_BOX_OUTS)
#: Served as 0 for every player in the few games (nine in 2018-19) where the league recorded only
#: deflections, charges and loose balls. Somebody contests a shot in every tracked game.
_HUSTLE_PARTIAL_GAME = (
    "contested_shots",
    "contested_shots_2_pt",
    "contested_shots_3_pt",
    "screen_assists",
    "screen_ast_pts",
    *_HUSTLE_BOX_OUTS,
)


def build_game_hustle(
    root: str | Path, dataset: Dataset, season: int, game_ids: list[str] | None = None
) -> pl.DataFrame:
    """``hustlestatsboxscore`` player rows, one per (game, player).

    A game the league never tracked answers with one placeholder row whose ids are blank.
    :func:`build_game_dataset` stamps ``game_id`` over it, so :func:`_game_result_set` drops
    those rows first. The 2015-16 regular season was a trial (9 of 1,230 games) and is left
    out, as ``hustle_cli`` leaves it out of the season totals; its playoffs are complete.

    Counts the league did not track are null, though upstream serves them as 0
    (:data:`_HUSTLE_FROM_2018`, :data:`_HUSTLE_PARTIAL_GAME`).
    """
    if game_ids is None:
        game_ids = raw.season_game_ids(root, season) or raw.available_games(
            root, dataset.endpoint or "", season
        )
    if season == 2016:
        game_ids = [g for g in game_ids if g[2:3] != "2"]
    df = build_game_dataset(root, dataset, season, game_ids)
    if df.is_empty():
        return df
    # Named as the season totals (nba_stats_hustle) spell them.
    df = df.rename({f"contested_shots_{n}pt": f"contested_shots_{n}_pt" for n in "23"})
    counts = [c for c in _HUSTLE_COUNTS if c in df.columns]
    if df.select(pl.any_horizontal((pl.col(counts) % 1 != 0).any())).item():
        raise ValueError(f"{dataset.key} {season}: a hustle count is not a whole number")
    df = df.with_columns(pl.col(counts).cast(pl.Int64))
    if season < 2018:
        df = df.with_columns(pl.lit(None, pl.Int64).alias(c) for c in _HUSTLE_FROM_2018)
    tracked = pl.col("contested_shots").sum().over("game_id") > 0
    return df.with_columns(pl.when(tracked).then(pl.col(c)).alias(c) for c in _HUSTLE_PARTIAL_GAME)


#: Regulation and one overtime on the rotation clock, in tenths of a second.
_REGULATION_TENTHS = 28_800
_OVERTIME_TENTHS = 3_000
_ROTATION_WHOLE = ("in_time_real", "out_time_real", "player_pts", "pt_diff")


def build_game_rotations(
    root: str | Path, dataset: Dataset, season: int, game_ids: list[str] | None = None
) -> pl.DataFrame:
    """``gamerotation`` stints, one row per (game, player, time on the floor).

    Upstream answers with one result set per team; both are bound, and ``side`` keeps
    which one a row came from. Nothing is dropped or repaired. ``rotation_complete`` is
    True when the team's stints add up to five players from the tip to the final buzzer, the
    last stint ending where a game can end (so a capture made mid-game is not). Upstream serves
    about 1 team game in 220 broken (stints missing, inverted or belonging to other
    players), and minutes, points and lineups counted from those are wrong.
    """
    if game_ids is None:
        game_ids = raw.season_game_ids(root, season) or raw.available_games(
            root, dataset.endpoint or "", season
        )
    frames: list[pl.DataFrame] = []
    for gid, payload in raw.iter_game_payloads(root, dataset.endpoint or "", game_ids):
        for side, name in (("away", "AwayTeam"), ("home", "HomeTeam")):
            headers, rows = _own_game_rows(*raw.result_set(payload, name), gid)
            if rows:
                extra = {"season": season, "game_id": gid, "season_type_id": gid[2:3], "side": side}
                frames.append(frame_from_result_set(headers, rows, extra))
    if not frames:
        return pl.DataFrame()
    df = pl.concat(frames, how="diagonal_relaxed")
    if df.select(pl.any_horizontal((pl.col(_ROTATION_WHOLE) % 1 != 0).any())).item():
        raise ValueError(f"{dataset.key} {season}: a clock, points or margin is not a whole number")
    df = df.with_columns(pl.col(_ROTATION_WHOLE).cast(pl.Int64), pl.col("usg_pct").cast(pl.Float64))

    team = ["game_id", "team_id"]
    stint = pl.col("out_time_real") - pl.col("in_time_real")
    length = pl.col("out_time_real").max().over("game_id")
    overtime = length - _REGULATION_TENTHS
    return df.with_columns(
        rotation_complete=(
            (stint.sum().over(team) == 5 * length)
            & (overtime >= 0)
            & (overtime % _OVERTIME_TENTHS == 0)
        ).fill_null(False)
    )


#: 1999-2000 head coaches. stats.nba.com answers that season with the 2010-11 staffs, so the raw captures can't be used.
COACHES_2000 = Path(__file__).resolve().parents[1] / "data" / "coaches_2000.csv"


def build_coaches_2000() -> pl.DataFrame:
    """The 1999-2000 coaches from the committed list, in the shape of the league's coach list.

    Head coaches only, like the 1996-97 to 1998-99 files. A team that changed coaches has one row
    per coach, in the order they coached. ``coach_id`` is empty for four coaches the league's coach
    lists never carry. Source and license: ``nba_data_build/data/README.md``.
    """
    interim = pl.col("interim") == True
    return pl.read_csv(COACHES_2000).select(
        "team_id",
        pl.lit(2000).alias("season"),
        "coach_id",
        "first_name",
        "last_name",
        pl.concat_str("first_name", "last_name", separator=" ").alias("coach_name"),
        # the league's own codes for the two titles
        pl.when(interim).then(15).otherwise(1).cast(pl.Int64).alias("is_assistant"),
        pl.when(interim)
        .then(pl.lit("Interim Head Coach"))
        .otherwise(pl.lit("Head Coach"))
        .alias("coach_type"),
        pl.lit(None).alias("sort_sequence"),
        pl.lit(1, dtype=pl.Int64).alias("sub_sort_sequence"),
        pl.lit(None, dtype=pl.Utf8).alias("season_type"),
    )


def build(root: str | Path, dataset: Dataset, season: int) -> pl.DataFrame:
    """Dispatch to the season- or game-level builder for ``dataset``."""
    if dataset.key == "coaches" and season == 2000:
        return build_coaches_2000()
    if dataset.key == "game_hustle":
        return build_game_hustle(root, dataset, season)
    if dataset.key == "game_rotations":
        return build_game_rotations(root, dataset, season)
    if dataset.level == "game":
        return build_game_dataset(root, dataset, season)
    return build_season_dataset(root, dataset, season)


# -- play-by-play + shots ------------------------------------------------------
#
# playbyplayv3 does not use the resultSets envelope: its rows live under
# game.actions as dicts, so it needs its own extractor rather than result_set().


def pbp_rows(payload: Any) -> list[dict[str, Any]]:
    """Action rows from one captured ``playbyplayv3`` payload."""
    if not isinstance(payload, dict):
        return []
    return [a for a in (payload.get("game") or {}).get("actions") or [] if isinstance(a, dict)]


def build_pbp(root: str | Path, season: int, game_ids: list[str] | None = None) -> pl.DataFrame:
    """Season play-by-play, bound across every captured game.

    Columns are snake-cased from the v3 camelCase field names. Rows are kept in
    capture order within a game and games in id order, so the frame is stable
    across rebuilds.
    """
    if game_ids is None:
        game_ids = raw.season_game_ids(root, season) or raw.available_games(
            root, "playbyplayv3", season
        )
    frames: list[pl.DataFrame] = []
    for gid, payload in raw.iter_game_payloads(root, "playbyplayv3", game_ids):
        rows = pbp_rows(payload)
        if not rows:
            continue
        df = pl.DataFrame(rows, infer_schema_length=None, strict=False)
        df = df.rename({c: snake(c) for c in df.columns})
        frames.append(
            df.with_columns(
                game_id=pl.lit(gid), season=pl.lit(season), season_type_id=pl.lit(gid[2:3])
            )
        )
    if not frames:
        return pl.DataFrame()
    return pl.concat(frames, how="diagonal_relaxed")


#: Field-goal actions carry shot geometry; everything else in pbp does not.
#: Verified against the real NBA v3 store: playbyplayv3 actions expose the same
#: fields the WNBA reshaper filters on (isFieldGoal + shotResult/shotValue/
#: shotDistance/xLegacy/yLegacy), so this column set ports unchanged.
_SHOT_COLUMNS = (
    "game_id",
    "season",
    "season_type_id",
    "period",
    "clock",
    "team_id",
    "team_tricode",
    "person_id",
    "player_name",
    "action_type",
    "sub_type",
    "shot_result",
    "shot_value",
    "shot_distance",
    "x_legacy",
    "y_legacy",
    "description",
    "score_home",
    "score_away",
)


def build_shots(pbp: pl.DataFrame) -> pl.DataFrame:
    """Shot attempts derived from play-by-play.

    Derived rather than fetched: every field the shots dataset needs is already in
    the pbp capture, so this costs no request and cannot drift from the pbp it is
    built from. Selects only the shot-relevant columns, keeping whichever are
    present -- the v3 field set varies across seasons. ``shot_distance`` is the
    feed's, except on the threes the feed reports as 0 ft: those are restored from
    ``x_legacy``/``y_legacy`` (null when the three has no location).
    """
    if pbp.is_empty() or "is_field_goal" not in pbp.columns:
        return pl.DataFrame()
    shots = pbp.filter(pl.col("is_field_goal") == 1)
    keep = [c for c in _SHOT_COLUMNS if c in shots.columns]
    shots = shots.select(keep) if keep else shots
    if not {"shot_value", "shot_distance", "x_legacy", "y_legacy"} <= set(shots.columns):
        return shots
    # playbyplayv3 ships shotDistance 0 for every three under 23.5 ft -- the corner
    # (and, 1994-97, the 22-ft line all round). Every other shot's shotDistance is
    # exactly floor(sqrt(x^2 + y^2)/10 + 0.5) of the legacy coordinates (tenths of a
    # foot, hoop at the origin), measured on all 30 released seasons; shotchartdetail
    # ships 22-23 ft for the same shots. So restore those threes by the feed's own
    # rule. A three at legacy (0, 0) has no location: null, never an impossible 0 ft.
    x, y = pl.col("x_legacy").cast(pl.Float64), pl.col("y_legacy").cast(pl.Float64)
    masked = (pl.col("shot_value") == 3) & (pl.col("shot_distance") == 0)
    unlocated = x.is_null() | y.is_null() | ((x == 0) & (y == 0))
    feet = ((x**2 + y**2).sqrt() / 10 + 0.5).floor()
    return shots.with_columns(
        pl.when(masked & unlocated)
        .then(None)
        .when(masked)
        .then(feet)
        .otherwise(pl.col("shot_distance"))
        .cast(shots.schema["shot_distance"])
        .alias("shot_distance")
    )


def committed_shots(
    base: str | Path, season: int, columns: tuple[str, ...] = SHOT_ATTEMPT_COLUMNS
) -> pl.DataFrame:
    """One season of the committed ``shots`` tree, projected to ``columns`` (default: the curve adapter's).

    Reads ``{base}/shots/parquet/shots_{season}.parquet`` -- the file the daily
    processor commits (END year in the name = ``season``). An absent season is an
    empty frame, which :func:`build_metric_curves` turns into the empty contract.
    """
    path = Path(base) / "shots" / "parquet" / f"shots_{season}.parquet"
    if not path.is_file():
        return pl.DataFrame()
    return pl.read_parquet(path, columns=list(columns))


def build_metric_curves(shots: pl.DataFrame) -> pl.DataFrame:
    """``metric_curves``: FG% by shot distance for the league, every team and every shooter.

    ``sportsdataverse.analytics.metric_curves`` over one season's ``shots`` (this run's
    :func:`build_shots` frame or :func:`committed_shots`). The adapter keeps
    regular-season and playoff attempts only (``season_type_id`` ``"2"`` / ``"4"``;
    play-in and Cup-final games are not counted), bins by ``shot_distance`` (1-ft
    bins to 35 ft, then 35-50 and 50-95), and stamps ``id_source = "nba_stats"``
    with every id as text. Empty shots return the empty ``OUTPUT_SCHEMA`` frame.
    """
    if shots.is_empty():
        return pl.DataFrame(schema=OUTPUT_SCHEMA)
    return metric_curves(shot_attempts(shots.select(SHOT_ATTEMPT_COLUMNS), league="nba"), "nba")


#: First END-year season of the shots tree (1996-97): a career baseline starts here.
FIRST_SHOTS_SEASON = 1997
#: ``sportsdataverse.analytics.rolling_windows.OUTPUT_SCHEMA`` plus the id namespace column.
ROLLING_WINDOWS_SCHEMA: dict[str, pl.DataType] = {**ROLLING_SCHEMA, "id_source": pl.Utf8}


def committed_game_dates(base: str | Path) -> pl.DataFrame:
    """``game_id`` + ``game_date`` (the US-Eastern calendar day) for every game in the master.

    The committed stage-99 schedule master is built from ``scheduleleaguev2`` for
    every season through the next one, so it dates a game the night it is played,
    before any per-season schedule asset is refreshed. Its ``game_date_est`` agrees
    with ``nba_schedule_{E}``'s ``game_date`` on all 40,961 games of 1997-2026
    (measured 2026-10-01).
    """
    master = pl.read_parquet(
        Path(base) / "nba_stats_schedule_master.parquet", columns=["game_id", "game_date_est"]
    )
    return master.select(
        "game_id", game_date=pl.col("game_date_est").str.slice(0, 10).str.to_date()
    )


def build_rolling_windows(
    base: str | Path, season: int, shots: pl.DataFrame | None = None
) -> pl.DataFrame:
    """``rolling_windows``: each shooter's last-N ``fga`` / ``fg3a`` form through ``season``.

    sdv-py's ``shot_events`` + ``rolling_windows`` over the season's shots (``shots``,
    this run's :func:`build_shots` frame, else the committed file) plus every
    committed season since 1997 before it, dated by :func:`committed_game_dates`.
    History is read for the season's shooters only: ``rolling_windows`` keeps rows
    for entities with an event in ``season`` and ranks among them, so the rest of
    the league's history cannot change a row. Regular season + playoffs only; ids
    are text with ``id_source = "nba_stats"``; ``season`` stays the END year.
    """
    current = shots if shots is not None else committed_shots(base, season, SHOT_COLUMNS)
    if current.is_empty():
        return pl.DataFrame(schema=ROLLING_WINDOWS_SCHEMA)
    current = current.select(SHOT_COLUMNS)
    paths = [
        Path(base) / "shots" / "parquet" / f"shots_{y}.parquet"
        for y in range(FIRST_SHOTS_SEASON, season)
    ]
    paths = [p for p in paths if p.is_file()]
    frames = [current]
    if paths:
        history = pl.scan_parquet(paths).select(SHOT_COLUMNS)
        assert history.collect_schema()["person_id"] == current.schema["person_id"]
        active = current["person_id"].unique().implode()
        frames.insert(0, history.filter(pl.col("person_id").is_in(active)).collect())
    events = shot_events(pl.concat(frames, how="vertical_relaxed"), committed_game_dates(base))
    return rolling_windows(events, season).with_columns(id_source=pl.lit("nba_stats"))


# -- traditional boxscores -----------------------------------------------------
#
# boxscoretraditionalv3 nests: boxScoreTraditional.{homeTeam,awayTeam} each carry
# a players[] list whose rows hold their counting stats in a `statistics` object.
# Flattening lifts those onto the row so the published frame is one row per
# player-game rather than a struct column no R consumer could read.


def _flatten_stats(row: dict[str, Any]) -> dict[str, Any]:
    """Lift a nested ``statistics`` object onto its parent row."""
    out = {k: v for k, v in row.items() if k != "statistics"}
    out.update(row.get("statistics") or {})
    return out


def boxscore_rows(payload: Any, *, team_level: bool) -> list[dict[str, Any]]:
    """Player- or team-level rows from one ``boxscoretraditionalv3`` payload."""
    if not isinstance(payload, dict):
        return []
    box = payload.get("boxScoreTraditional") or {}
    rows: list[dict[str, Any]] = []
    for side in ("homeTeam", "awayTeam"):
        team = box.get(side) or {}
        # teamId is 0 with every field blank for a game that was never played
        # (0021201214, canceled 2013-04-16): no team, so no row.
        if not isinstance(team, dict) or not team.get("teamId"):
            continue
        common = {
            "team_id": team.get("teamId"),
            # teamName alone is the nickname ("Pacers"), so without teamCity a
            # consumer cannot render or match on the full club name; the payload
            # carries both and dropping the city loses information for free.
            "team_city": team.get("teamCity"),
            "team_name": team.get("teamName"),
            "team_tricode": team.get("teamTricode"),
            "team_slug": team.get("teamSlug"),
            "side": "home" if side == "homeTeam" else "away",
        }
        if team_level:
            rows.append(
                {
                    **common,
                    **_flatten_stats({"statistics": team.get("statistics") or {}}),
                }
            )
        else:
            for player in team.get("players") or []:
                if isinstance(player, dict):
                    rows.append({**common, **_flatten_stats(player)})
    return rows


def build_boxscores(
    root: str | Path,
    season: int,
    *,
    team_level: bool,
    game_ids: list[str] | None = None,
) -> pl.DataFrame:
    """Season traditional boxscores, player- or team-level, bound across games."""
    if game_ids is None:
        game_ids = raw.season_game_ids(root, season) or raw.available_games(
            root, "boxscoretraditionalv3", season
        )
    frames: list[pl.DataFrame] = []
    for gid, payload in raw.iter_game_payloads(root, "boxscoretraditionalv3", game_ids):
        rows = boxscore_rows(payload, team_level=team_level)
        if not rows:
            continue
        df = pl.DataFrame(rows, infer_schema_length=None, strict=False)
        df = df.rename({c: snake(c) for c in df.columns})
        frames.append(
            df.with_columns(
                game_id=pl.lit(gid), season=pl.lit(season), season_type_id=pl.lit(gid[2:3])
            )
        )
    if not frames:
        return pl.DataFrame()
    return pl.concat(frames, how="diagonal_relaxed")


# -- per-game matchups ---------------------------------------------------------
#
# boxscorematchupsv3 nests one level deeper than the traditional boxscore:
# boxScoreMatchups.{homeTeam,awayTeam}.players[] is that team's list of players,
# and each of those carries a matchups[] list -- one entry per opponent they
# shared the floor against -- with the pair's counting stats in a `statistics`
# object. Flattening gives one row per (game, offensive player, defender).
#
# WHICH SIDE IS WHICH IS NOT GUESSWORK, and it is not what nba_api's parser says:
# that parser names its loop variables `_def_pl` for the OUTER player and
# `_off_pl` for the nested one, while its own header builder suffixes the outer
# with "Off" and the nested with "Def" -- the two disagree inside one file, so
# neither can be cited. Measured instead, on the committed 0022300001 fixture:
# summing an outer player's matchup `playerPoints` reproduces that player's OWN
# points in boxscoretraditionalv3 (Mitchell 38 = 38, Allen 10 = 10, Mathurin
# 5 = 5), which holds only if the OUTER player is the one scoring. So outer =
# offense, nested = defender, matching the OFF_PLAYER_ID / DEF_PLAYER_ID columns
# the season-level `leagueseasonmatchups` endpoint publishes.
# tests/test_reshape_matchups.py::test_outer_player_is_the_offensive_player is
# that measurement, kept runnable -- getting this backwards would invert every
# defensive metric built on the dataset while looking perfectly well-formed.

#: The pair's own totals are not exact: points are credited per partial
#: possession, so a player's summed matchup points can exceed or fall short of
#: their game total (Turner 33 vs 27, Toppin 4 vs 6 in the same fixture). Only
#: the players whose scoring happened entirely against tracked defenders match
#: exactly, which is why the orientation test asserts on those and not on a
#: whole-team sum.


def matchup_rows(payload: Any) -> list[dict[str, Any]]:
    """One row per (offensive player, defender) pair from a ``boxscorematchupsv3`` payload."""
    if not isinstance(payload, dict):
        return []
    box = payload.get("boxScoreMatchups") or {}
    if not isinstance(box, dict):
        return []
    # The defending team is the other side; take it from the envelope's own ids
    # rather than the nested team object, which is 0 in uncovered captures.
    opponent_id = {
        "homeTeam": box.get("awayTeamId"),
        "awayTeam": box.get("homeTeamId"),
    }
    rows: list[dict[str, Any]] = []
    for side in ("homeTeam", "awayTeam"):
        team = box.get(side) or {}
        if not isinstance(team, dict):
            continue
        common = {
            "off_team_id": team.get("teamId"),
            "off_team_city": team.get("teamCity"),
            "off_team_name": team.get("teamName"),
            "off_team_tricode": team.get("teamTricode"),
            "off_team_slug": team.get("teamSlug"),
            "def_team_id": opponent_id[side],
            "side": "home" if side == "homeTeam" else "away",
        }
        for off in team.get("players") or []:
            if not isinstance(off, dict):
                continue
            off_cols = {f"off_{k}": v for k, v in off.items() if k != "matchups"}
            for defender in off.get("matchups") or []:
                if not isinstance(defender, dict):
                    continue
                def_cols = {f"def_{k}": v for k, v in defender.items() if k != "statistics"}
                stats = defender.get("statistics") or {}
                if not isinstance(stats, dict):
                    # A truthy non-mapping ("statistics": "invalid") would raise
                    # TypeError on the unpack below and abort the whole season
                    # for one bad capture -- the trade read_result_sets already
                    # makes. Skipped rather than emitted stats-less: a pair whose
                    # entire counting block is null reads as a real zero, which
                    # is worse than an absent pair. Silent, like the four sibling
                    # guards above -- this module is deliberately logger-free
                    # ("pure functions over payloads already on disk").
                    continue
                rows.append({**common, **off_cols, **def_cols, **stats})
    return rows


def build_matchups(
    root: str | Path, season: int, game_ids: list[str] | None = None
) -> pl.DataFrame:
    """Season player-vs-player matchups, bound across every captured game.

    Games whose payload carries empty ``players`` lists contribute no rows rather
    than a schema-only stripe: NBA tracked matchups for only 21 of the 1,414
    games in 2016-17 and for none at all before that, and the raw store holds a
    well-formed empty envelope for each of those.
    """
    if game_ids is None:
        game_ids = raw.season_game_ids(root, season) or raw.available_games(
            root, "boxscorematchupsv3", season
        )
    frames: list[pl.DataFrame] = []
    for gid, payload in raw.iter_game_payloads(root, "boxscorematchupsv3", game_ids):
        rows = matchup_rows(payload)
        if not rows:
            continue
        df = pl.DataFrame(rows, infer_schema_length=None, strict=False)
        df = df.rename({c: snake(c) for c in df.columns})
        frames.append(
            df.with_columns(
                game_id=pl.lit(gid), season=pl.lit(season), season_type_id=pl.lit(gid[2:3])
            )
        )
    if not frames:
        return pl.DataFrame()
    return pl.concat(frames, how="diagonal_relaxed")


def build_team_strength(base: str | Path, season: int) -> pl.DataFrame:
    """``team_strength``: adjusted ratings, SOS, SOV, pace and four factors per team.

    sdv-py's ``nba_team_strength_from_frames`` over the season's committed v3 files,
    ``{base}/possessions/parquet/nba_possessions_{season}.parquet`` and
    ``{base}/schedules/parquet/nba_schedule_{season}.parquet``: regular season only.
    A season with either file missing, or with no possessions from a played
    regular-season game yet, is an empty frame, which the CLI skips. Files that disagree
    (a ``game_id`` dtype, a season, made shots that do not add up to the points) raise.
    """
    poss = Path(base) / "possessions" / "parquet" / f"nba_possessions_{season}.parquet"
    sched = Path(base) / "schedules" / "parquet" / f"nba_schedule_{season}.parquet"
    if not (poss.is_file() and sched.is_file()):
        return pl.DataFrame()
    possessions, schedule = pl.read_parquet(poss), pl.read_parquet(sched)
    played = schedule.filter(
        (pl.col("season_type") == "regular-season") & pl.col("home_pts").is_not_null()
    )
    if possessions.join(played, on="game_id", how="semi").is_empty():
        return pl.DataFrame()
    return nba_team_strength_from_frames(possessions, schedule)
