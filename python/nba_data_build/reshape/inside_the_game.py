"""nba.com "Inside the Game" tracking leaderboards (stages 21-26).

Six stats.nba.com endpoints back the Inside the Game pages. None uses the
``resultSets`` envelope: each payload is ``{params or leagueId/seasonYear/seasonType,
<rows key>: [{row}, ...]}``, so they have their own builder rather than
``build_season_dataset``. The rows key is the registry's ``result_set``.

The raw store keeps one payload per season type, swept by the shared engine
(``sportsdataverse.scrape.stats.endpoints.season_variants``)::

    {endpoint}/{END}/regular-season.json
    {endpoint}/{END}/playoffs.json
    zonedefenseteamleaders/{END}/{season_type}_{defense|offense}.json

The filename is the provenance: its first ``_`` part publishes as ``season_type``
(the slug every other dataset here carries), and zone defense's second part as
``type`` -- the same 30 teams are measured once as the zone DEFENSE and once as the
OFFENSE facing a zone, so dropping it would stack two different measurements.

Upstream names are normalised to snake_case: the leaders endpoints run their words
together (``AVGSHOTQUALITY``), so those carry an explicit map; handle score is already
``UPPER_SNAKE``; dunk score is camelCase. The declared model (``models.py``) fixes the
order and the dtypes -- ids Int64, ``game_id`` a zero-padded string, ``game_date`` a
Date -- and an upstream column the model does not know is kept after them, with a
warning, rather than dropped.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import polars as pl

from nba_data_build.models import polars_schema

from . import raw
from .datasets import Dataset

_PLAYER = {
    "PLAYERID": "player_id",
    "FIRSTNAME": "first_name",
    "LASTNAME": "last_name",
    "PLAYERNAME": "player_name",
    "JERSEYNUM": "jersey_num",
    "TEAMID": "team_id",
    "TEAMCITY": "team_city",
    "TEAMNAME": "team_name",
    "TEAMABBREVIATION": "team_abbreviation",
    "GAMESPLAYED": "games_played",
}

_SHOT_QUALITY = {
    **_PLAYER,
    "MINSHOTQUALITYONMAKE": "min_shot_quality_on_make",
    "FGPCT": "fg_pct",
    "FGPCTABOVEEXPECTED": "fg_pct_above_expected",
    "FG3PCT": "fg3_pct",
    "FG3PCTABOVEEXPECTED": "fg3_pct_above_expected",
    "AVGDEFENSIVEHANDHEIGHT": "avg_defensive_hand_height",
    "AVGDEFENDERBALLDISTANCE": "avg_defender_ball_distance",
    "AVGSHOOTERSPEED": "avg_shooter_speed",
    "AVGROTATIONDEGREES": "avg_rotation_degrees",
    "AVGDEFENDERPRESSURESCORE": "avg_defender_pressure_score",
}
for _up, _snake in (
    ("AVGSHOTQUALITY", "avg_shot_quality"),
    ("AVGMADESHOTQUALITY", "avg_made_shot_quality"),
    ("AVGMISSEDSHOTQUALITY", "avg_missed_shot_quality"),
):
    _SHOT_QUALITY |= {_up: _snake, f"{_up}2PT": f"{_snake}_2pt", f"{_up}3PT": f"{_snake}_3pt"}

_GRAVITY = {**_PLAYER, "GRAVITYSCORE": "gravity_score", "AVGGRAVITYSCORE": "avg_gravity_score"}
for _up, _snake in (
    ("ONBALLPERIMETER", "on_ball_perimeter"),
    ("OFFBALLPERIMETER", "off_ball_perimeter"),
    ("ONBALLINTERIOR", "on_ball_interior"),
    ("OFFBALLINTERIOR", "off_ball_interior"),
):
    _GRAVITY |= {
        f"{_up}FRAMES": f"{_snake}_frames",
        f"{_up}GRAVITYSCORE": f"{_snake}_gravity_score",
        f"AVG{_up}GRAVITYSCORE": f"avg_{_snake}_gravity_score",
    }

_LEVERAGE = {**_PLAYER, "ONBALLDEF": "on_ball_def"}

#: dataset key -> upstream-name map. Unmapped names fall back to lower-case (handle
#: score and zone defense are already UPPER_SNAKE, so they need no map); ``None`` marks
#: the camelCase dunk payload.
RENAMES: dict[str, dict[str, str] | None] = {
    "shot_quality": _SHOT_QUALITY,
    "gravity": _GRAVITY,
    "leverage": _LEVERAGE,
    "zone_defense": {},
    "handle_scores": {},
    "dunk_scores": None,
}

#: Dunk score files a dunk with no passer / no missed shot under id 0, which is not
#: a player; it publishes as null.
_ZERO_IS_NULL = ("passer_id", "shooter_id")


def snake(name: str, mapping: dict[str, str] | None) -> str:
    """The published name of one upstream column."""
    if mapping is None:
        return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()
    base, rank = (name[: -len("_RANK")], "_rank") if name.endswith("_RANK") else (name, "")
    return mapping.get(base, base.lower()) + rank


def _rows(payload: Any, key: str, rows_key: str) -> list[dict[str, Any]]:
    rows = payload.get(rows_key) if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    if key == "handle_scores":
        # One handle's clip: VIDEO_DATA {GUID, *_URL, DURATION, *_THUMB, VTT, ...}
        # flattens to video_* columns, so the release stays flat parquet/csv.
        rows = [
            {
                **{k: v for k, v in r.items() if k != "VIDEO_DATA"},
                **{f"VIDEO_{k}": v for k, v in (r.get("VIDEO_DATA") or {}).items()},
            }
            for r in rows
        ]
    return rows


def _conform(df: pl.DataFrame, key: str) -> pl.DataFrame:
    """Cast to the declared schema (declared columns first, extras kept after)."""
    schema = polars_schema(key)
    if "game_date" in df.columns:
        # handle score "10/21/2025"; dunk score "12/4/2025 12:00:00 AM"
        df = df.with_columns(
            pl.col("game_date").str.split(" ").list.first().str.to_date("%m/%d/%Y")
        )
    if "game_id" in df.columns:
        df = df.with_columns(pl.col("game_id").cast(pl.Utf8).str.zfill(10))
    missing = [c for c in schema if c not in df.columns]
    extra = [c for c in df.columns if c not in schema]
    if missing or extra:
        print(f"warn {key}: upstream columns changed; missing {missing}, new {extra}")
    df = df.select(
        *(
            pl.col(c).cast(t) if c in df.columns else pl.lit(None, dtype=t).alias(c)
            for c, t in schema.items()
        ),
        *extra,
    )
    present = [c for c in _ZERO_IS_NULL if c in df.columns]
    return df.with_columns(pl.when(pl.col(c) != 0).then(pl.col(c)).alias(c) for c in present)


def build_inside_the_game(root: str | Path, dataset: Dataset, season: int) -> pl.DataFrame:
    """One Inside the Game dataset for one END-year season, every captured variant bound.

    Returns a zero-row frame with the declared schema when the season was not captured.
    """
    if dataset.endpoint is None or dataset.result_set is None:
        raise ValueError(f"{dataset.key} is not an Inside the Game dataset")
    mapping = RENAMES[dataset.key]
    frames: list[pl.DataFrame] = []
    for stem in raw.list_variants(root, dataset.endpoint, season):
        rows = _rows(
            raw.read_season(root, dataset.endpoint, season, stem), dataset.key, dataset.result_set
        )
        if not rows:
            continue
        df = pl.from_dicts(rows, infer_schema_length=None, strict=False)
        df = df.rename({c: snake(c, mapping) for c in df.columns})
        season_type, _, kind = stem.partition("_")
        extra = {"season": season, "season_type": season_type}
        if dataset.key == "zone_defense":
            extra["type"] = kind
        frames.append(df.with_columns(pl.lit(v).alias(k) for k, v in extra.items()))
    if not frames:
        return pl.DataFrame(schema=polars_schema(dataset.key))
    return _conform(pl.concat(frames, how="diagonal_relaxed"), dataset.key)
