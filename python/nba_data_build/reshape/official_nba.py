"""official.nba.com: Last Two Minute reports (stage 33) and referee assignments (stage 34).

Not stats.nba.com endpoints. hoopR-nba-stats-raw stage 08 keeps the league's JSON as served::

    official_nba_l2m/{END}/{game_id}.json                      one report per graded game
    official_nba_referee_assignments/{END}/{YYYY-MM-DD}.json   every game of one day

sdv-py's ``parse_nba_l2m`` and ``parse_nba_referee_assignments`` read them. This module adds
what a season file needs and one game's payload does not have:

* ``l2m``: the game's date, teams and score on every row, the order of the calls
  (``play_num``), and ``committing_player_id`` / ``disadvantaged_player_id``, matched by full
  name to that game's player box score.
* ``referee_assignments``: one crew per game. The league lists a postponed game on the day it
  was first set for and again on the day it was played, and lists games that were called off,
  so only the listing on the schedule master's date for the game is kept.

Preseason and All-Star games are left out, as in every per-game dataset here.
"""

from __future__ import annotations

import html
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import polars as pl
import polars.selectors as cs
from sportsdataverse.nba.nba_officiating import parse_nba_l2m, parse_nba_referee_assignments

from nba_data_build.models import polars_schema

from . import raw
from .injury_report import _key

L2M_ENDPOINT = "official_nba_l2m"
ASSIGNMENTS_ENDPOINT = "official_nba_referee_assignments"
#: Regular season, playoffs, play-in and NBA Cup final (the game id's third character).
SEASON_TYPES = ("2", "4", "5", "6")

_SEASON_TYPE = pl.col("game_id").str.slice(2, 1)


def _captures(root: str | Path, endpoint: str, season: int) -> list[tuple[str, Any]]:
    """``(file stem, payload)`` for every file captured for one season, in name order."""
    stems = raw.list_variants(root, endpoint, season)
    with ThreadPoolExecutor(max_workers=8) as pool:  # a URL root is one HTTP GET per file
        payloads = list(pool.map(lambda s: raw.read_season(root, endpoint, season, s), stems))
    unreadable = [stem for stem, payload in zip(stems, payloads) if not payload]
    if unreadable:
        # the listing says the file exists, so publishing without it would drop games in silence
        raise ValueError(f"{endpoint}/{season}: cannot read {', '.join(unreadable[:5])}")
    return list(zip(stems, payloads))


def _finish(df: pl.DataFrame, key: str, season: int) -> pl.DataFrame:
    df = df.with_columns(
        pl.lit(season, pl.Int64).alias("season"), _SEASON_TYPE.alias("season_type_id")
    )
    return df.select(pl.col(c).cast(t) for c, t in polars_schema(key).items())


def _player_ids(base: str | Path, season: int, box: pl.DataFrame | None) -> pl.DataFrame:
    """``game_id``, name key, ``person_id``: names that are one player in that game's box score."""
    cols = ["game_id", "person_id", "first_name", "family_name"]
    if box is None or box.is_empty():  # nothing built this run: the committed season file
        path = Path(base) / "player_boxscores" / "parquet" / f"player_boxscores_{season}.parquet"
        if not path.is_file():
            return pl.DataFrame(schema={"game_id": pl.Utf8, "key": pl.Utf8, "person_id": pl.Int64})
        box = pl.read_parquet(path, columns=cols)
    full = pl.concat_str(pl.col("first_name", "family_name").fill_null(""), separator=" ")
    return (
        box.select(
            pl.col("game_id").cast(pl.Utf8),
            full.map_elements(_key, return_dtype=pl.Utf8).alias("key"),
            pl.col("person_id").cast(pl.Int64),
        )
        .unique()
        .unique(["game_id", "key"], keep="none")
    )


def build_l2m(
    root: str | Path,
    season: int,
    base: str | Path = "nba_stats",
    box: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """One row per play in the season's Last Two Minute reports.

    ``box`` is this run's ``player_boxscores``, else the committed season file; without
    either, or when a name is not one player of the game, the player id is null.
    """
    parts = []
    for stem, payload in _captures(root, L2M_ENDPOINT, season):
        for row in payload.get("l2m") or []:
            # the feed renamed this key in 2026; sdv-py's parser knows the older one
            row.setdefault("posID", row.get("posId"))
        out = parse_nba_l2m(payload)
        if out["game"]["game_id"].to_list() != [stem]:
            raise ValueError(f"{L2M_ENDPOINT}/{season}/{stem}.json holds another game's report")
        if raw.game_season_of(stem) != season:
            raise ValueError(f"{L2M_ENDPOINT}/{season}/{stem}.json is a game of another season")
        parts.append(
            out["calls"]
            .with_row_index("play_num", offset=1)
            .join(out["game"].drop("season_type"), on="game_id", how="left")
        )
    if not parts:
        return pl.DataFrame(schema=polars_schema("l2m"))
    # the feed writes "nothing" as "", " " or null, and leaves HTML entities in the comments
    text = pl.col("comment", "l2m_comments").map_elements(html.unescape, return_dtype=pl.Utf8)
    df = pl.concat(parts).with_columns(text).with_columns(cs.string().str.strip_chars())
    df = df.with_columns(cs.string().replace("", None))
    ids = _player_ids(base, season, box)
    for side in ("committing", "disadvantaged"):
        df = (
            df.with_columns(pl.col(side).map_elements(_key, return_dtype=pl.Utf8).alias("key"))
            .join(
                ids.rename({"person_id": f"{side}_player_id"}),
                on=["game_id", "key"],
                how="left",
            )
            .drop("key")
        )
    df = df.filter(_SEASON_TYPE.is_in(SEASON_TYPES))
    return _finish(df, "l2m", season).sort("game_date", "game_id", "play_num")


def build_referee_assignments(
    root: str | Path, season: int, base: str | Path = "nba_stats"
) -> pl.DataFrame:
    """One row per official per played game, in the league's crew order."""
    parts = [
        parse_nba_referee_assignments(payload, "nba")["officials"]
        for _, payload in _captures(root, ASSIGNMENTS_ENDPOINT, season)
    ]
    if not parts:
        return pl.DataFrame(schema=polars_schema("referee_assignments"))
    listed = pl.concat(parts).filter(_SEASON_TYPE.is_in(SEASON_TYPES)).unique()
    wrong = listed.filter(pl.col("season") != season)
    if not wrong.is_empty():
        raise ValueError(
            f"{ASSIGNMENTS_ENDPOINT}/{season}: games of season {wrong['season'][0]}, "
            f"e.g. {wrong['game_id'][0]}"
        )
    master = pl.read_parquet(
        Path(base) / "nba_stats_schedule_master.parquet", columns=["game_id", "game_date_est"]
    )
    played = master.select(
        pl.col("game_id").cast(pl.Utf8),
        pl.col("game_date_est").str.slice(0, 10).str.to_date().alias("game_date"),
    ).unique()
    kept = listed.join(played, on=["game_id", "game_date"], how="semi")
    dropped = listed.join(kept, on=["game_id", "game_date"], how="anti")["game_id"].n_unique()
    if dropped:
        print(f"referee_assignments {season}: left out {dropped} listings of games not played then")
    return _finish(kept, "referee_assignments", season).sort(
        "game_date", "game_id", "crew_position"
    )
