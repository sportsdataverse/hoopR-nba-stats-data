"""nba.com "Inside the Game": tracking leaderboards (stages 21-26) and game reports (27-29).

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
``type`` -- each participating team is measured once as the zone DEFENSE and once as
the OFFENSE facing a zone, so dropping it would stack two different measurements.

Upstream names are normalised to snake_case: the leaders endpoints run their words
together (``AVGSHOTQUALITY``), so those carry an explicit map; handle score is already
``UPPER_SNAKE``; dunk score is camelCase. The declared model (``models.py``) fixes the
order and the dtypes -- ids Int64, ``game_id`` a zero-padded string, ``game_date`` a
Date -- and an upstream column the model does not know is kept after them, with a
warning, rather than dropped.

The www.nba.com blueprint game reports (stages 27-29, ``game_report_*``) are the other
half: one report per game under ``blueprint/{END}/{game_id}.json``, captured by
hoopR-nba-stats-raw stage 05 and parsed by sdv-py's ``parse_nba_game_report``, whose
documented frames (``shots``, ``spotlights``, ``moments``) publish as-is plus ``season``.
"""

from __future__ import annotations

import functools
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import polars as pl
from sportsdataverse.nba.nba_inside_the_game import parse_nba_game_report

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

#: Season-type slugs a capture may carry: the engine sweeps Regular Season and
#: Playoffs, and the API also answers PlayIn and IST. Zone defense adds its ``type``.
#: Any other filename is a capture this builder was not written for, so it raises
#: rather than binding rows nobody can label.
SEASON_TYPES = ("regular-season", "playoffs", "playin", "ist")
ZONE_TYPES = ("defense", "offense")

#: Join keys a release must never ship empty (a renamed upstream id would otherwise
#: publish as an all-null column that still passes the dtype check).
_KEYS = ("player_id", "team_id", "game_id")


def snake(name: str, mapping: dict[str, str] | None) -> str:
    """The published name of one upstream column."""
    if mapping is None:
        return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()
    base, rank = (name[: -len("_RANK")], "_rank") if name.endswith("_RANK") else (name, "")
    return mapping.get(base, base.lower()) + rank


def _rows(payload: Any, key: str, rows_key: str, where: str) -> list[dict[str, Any]]:
    rows = payload.get(rows_key) if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        # the file was listed, so None means unparseable; an error envelope or a renamed
        # rows key would otherwise publish the season without this variant's rows
        raise ValueError(f"{where}: no {rows_key!r} list in the payload")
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
    if df.schema.get("game_date") == pl.String:
        # handle score "10/21/2025"; dunk score "12/4/2025 12:00:00 AM"
        df = df.with_columns(
            pl.col("game_date").str.split(" ").list.first().str.to_date("%m/%d/%Y")
        )
    for c, t in schema.items():
        # a cast to Int64 truncates a fraction silently; an id or count that stops
        # being whole is an upstream change to look at, not to round away
        if (t == pl.Int64 or c == "game_id") and c in df.columns and df.schema[c].is_float():
            if df.filter(pl.col(c) % 1 != 0).height:
                raise ValueError(f"{key}: {c} has fractional values; ids and counts must be whole")
    if "game_id" in df.columns:
        gid = pl.col("game_id")
        if df.schema["game_id"].is_float():  # 22500001.0 must not publish as "22500001.0"
            gid = gid.cast(pl.Int64)
        df = df.with_columns(gid.cast(pl.Utf8).str.zfill(10))
    missing = [c for c in schema if c not in df.columns]
    extra = [c for c in df.columns if c not in schema]
    if missing or extra:
        print(f"warn {key}: upstream columns changed; missing {missing}, new {extra}")
    df = df.select(
        *(
            pl.col(c).cast(t) if c in df.columns else pl.lit(None, dtype=t).alias(c)
            for c, t in schema.items()
        ),
        # an all-null new column would ship as dtype Null, which no table can type
        *(pl.col(c).cast(pl.String) if df.schema[c] == pl.Null else pl.col(c) for c in extra),
    )
    # id 0 is "no passer / no shooter": null the id and the names that go with it
    side = {c: [x for x in df.columns if x.startswith(c.removesuffix("id"))] for c in _ZERO_IS_NULL}
    return df.with_columns(
        pl.when(pl.col(c) != 0).then(pl.col(x)).alias(x)
        for c, cols in side.items()
        if c in df.columns
        for x in cols
    )


def build_inside_the_game(root: str | Path, dataset: Dataset, season: int) -> pl.DataFrame:
    """One Inside the Game dataset for one END-year season, every captured variant bound.

    Returns a zero-row frame with the declared schema when the season was not captured.
    """
    if dataset.endpoint is None or dataset.result_set is None:
        raise ValueError(f"{dataset.key} is not an Inside the Game dataset")
    mapping = RENAMES[dataset.key]
    schema = polars_schema(dataset.key)
    frames: list[pl.DataFrame] = []
    for stem in raw.list_variants(root, dataset.endpoint, season):
        where = f"{dataset.endpoint}/{season}/{stem}.json"
        season_type, _, kind = stem.partition("_")
        kinds = ZONE_TYPES if dataset.key == "zone_defense" else ("",)
        if season_type not in SEASON_TYPES or kind not in kinds:
            raise ValueError(f"{where}: unexpected capture variant")
        rows = _rows(
            raw.read_season(root, dataset.endpoint, season, stem),
            dataset.key,
            dataset.result_set,
            where,
        )
        if not rows:  # an explicit empty list: nothing captured for this variant
            continue
        df = pl.from_dicts(rows, infer_schema_length=None, strict=False)
        df = df.rename({c: snake(c, mapping) for c in df.columns})
        # per variant: another variant's ids must not mask this one's lost key column
        for c in _KEYS:
            if c in schema and (c not in df.columns or df[c].null_count() == df.height):
                raise ValueError(f"{where}: {c} is missing or all null upstream")
        extra = {"season": season, "season_type": season_type}
        if dataset.key == "zone_defense":
            extra["type"] = kind
        frames.append(df.with_columns(pl.lit(v).alias(k) for k, v in extra.items()))
    if not frames:
        return pl.DataFrame(schema=schema)
    return _conform(pl.concat(frames, how="diagonal_relaxed"), dataset.key)


#: Game-report dataset key -> the sdv-py postgame frame it publishes.
GAME_REPORT_FRAMES: dict[str, str] = {
    "game_report_shots": "shots",
    "game_report_spotlights": "spotlights",
    "game_report_moments": "moments",
}
_BLUEPRINT = "blueprint"


def _game_report_ids(root: str | Path, season: int, base: str | Path) -> list[str]:
    """The games to read: the captured files on a local root; on a URL root (which cannot
    be listed) the season's finished games in the committed schedule master."""
    if not raw._is_url(root):
        return raw.available_games(root, _BLUEPRINT, season)
    master = pl.read_parquet(Path(base) / "nba_stats_schedule_master.parquet")
    done = master.filter((pl.col("season") == season) & (pl.col("game_status") == 3))
    return done["game_id"].cast(pl.Utf8).str.zfill(10).unique(maintain_order=True).to_list()


@functools.lru_cache(maxsize=1)
def _game_report_season(root: str | Path, season: int, base: str | Path) -> dict[str, pl.DataFrame]:
    """Every captured report of one season, parsed once for all three datasets."""
    ids = _game_report_ids(root, season, base)
    with ThreadPoolExecutor(max_workers=4) as pool:  # a URL root is one HTTP GET per game
        payloads = list(pool.map(lambda gid: raw.read_game(root, _BLUEPRINT, gid), ids))
    parts: dict[str, list[pl.DataFrame]] = {name: [] for name in GAME_REPORT_FRAMES.values()}
    for gid, payload in zip(ids, payloads):
        if not payload:  # not captured: no rows
            continue
        frames = parse_nba_game_report(payload)
        header = frames["header"]["game_id"].to_list()
        if not header:  # a page with no report: no rows
            continue
        if header != [gid]:
            # a report filed under another game's id would publish its rows on the wrong game
            raise ValueError(f"{_BLUEPRINT}/{season}/{gid}.json: report header is game {header}")
        for name, rows in parts.items():
            rows.append(frames[name])
    empty = parse_nba_game_report({})
    return {
        key: pl.concat(parts[name] or [empty[name]], how="vertical").with_columns(
            pl.lit(season, pl.Int64).alias("season")
        )
        for key, name in GAME_REPORT_FRAMES.items()
    }


def build_game_report(
    root: str | Path, dataset: Dataset, season: int, base: str | Path = "nba_stats"
) -> pl.DataFrame:
    """One game-report dataset for one END-year season (zero rows when nothing is captured)."""
    df = _game_report_season(root, season, base)[dataset.key]
    # the declared model fixes order and dtypes; a column sdv-py stops emitting raises here
    return df.select(pl.col(c).cast(t) for c, t in polars_schema(dataset.key).items())
