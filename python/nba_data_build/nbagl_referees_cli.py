"""``python -m nba_data_build.nbagl_referees_cli`` -- compile ``nbagl_stats_referee_assignments``.

The G League half of official.nba.com's daily referee assignments. hoopR-nba-stats-raw stage 08
saves one file per day for the NBA, G League and WNBA together; ``reshape/official_nba.py`` builds
the NBA half (stage 34), and this builds the ``gl`` block with the same columns.

One row per official per game, in the league's crew order. Two things differ from the NBA build:

* **The day a game was played is the last day it is listed on.** No G League schedule is kept in
  this repo. Checked on 2027-01-02 against ``nbagl_stats_schedules``: in all ten seasons the last
  listing of every game that was played is on its date.
* **Games that were called off stay in the feed**, so :func:`_called_off` leaves them out: everything
  from 2020-03-12, when the 2019-20 season stopped, and the seven others in ``CALLED_OFF``.

Makes no network calls. Seasons are END years. The feed has the G League from 2017-12-21.

Example::

    python -m nba_data_build.nbagl_referees_cli --seasons 2027 --dry-run
"""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path
from typing import Optional

import polars as pl
from sportsdataverse.nba.nba_officiating import parse_nba_referee_assignments

from .publish import upload_artifacts
from .raw_compile import REPO
from .reshape.official_nba import ASSIGNMENTS_ENDPOINT, SEASON_TYPES, _captures, _finish
from .synergy_cli import raw_root
from .v3_formats import derive_formats

TAG = "nbagl_stats_referee_assignments"
FIRST_SEASON = 2018

#: Listed, never played, and not taken out of the feed.
CALLED_OFF = (
    "2021900026",
    "2021900568",
    "2052100151",
    "2052100156",
    "2052100179",
    "2022100075",
    "2022100381",
)

NOTES = (
    "NBA G League referee crews from official.nba.com's daily assignments: one row per official per "
    "game, Showcase Cup, regular season and playoffs (`season_type_id`, the game id's third character). "
    "`crew_position` is the league's order; it does not name the roles. The crew is the one announced "
    "that day, so a late change is not in it. Games that were called off are left out, and a postponed "
    "game appears once, on the day it was played. `official_id` is null for some officials of 2018-19 "
    "and 2019-20: match those by name. Columns match `nba_stats_referee_assignments`. One file per "
    "season, END year; 2018 starts on 2017-12-21, where the league's feed does."
)


def _called_off() -> pl.Expr:
    stopped = (pl.col("season") == 2020) & (pl.col("game_date") >= dt.date(2020, 3, 12))
    return pl.col("game_id").is_in(CALLED_OFF) | stopped


def build_season(root: Path, season: int) -> pl.DataFrame:
    """One season's crews; no rows when the season has no G League game yet."""
    parts = [
        parse_nba_referee_assignments(payload, "gl")["officials"]
        for _, payload in _captures(root, ASSIGNMENTS_ENDPOINT, season)
    ]
    parts = [p for p in parts if p.height]
    if not parts:
        return pl.DataFrame()
    listed = pl.concat(parts, how="vertical_relaxed").unique()
    listed = listed.filter(
        pl.col("game_id").str.slice(2, 1).is_in(SEASON_TYPES),
        pl.col("official_name").str.strip_chars()
        != "",  # the feed fills an empty fourth place with " "
        ~_called_off(),
    )
    if (wrong := listed.filter(pl.col("season") != season)).height:
        raise ValueError(
            f"{ASSIGNMENTS_ENDPOINT}/{season}: {wrong['game_id'][0]} is another season's"
        )
    played = listed.filter(pl.col("game_date") == pl.col("game_date").max().over("game_id"))
    return _finish(played, "referee_assignments", season).sort(
        "game_date", "game_id", "crew_position"
    )


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="nba_data_build.nbagl_referees_cli")
    p.add_argument("--seasons", type=int, nargs="+", required=True, help="END years")
    p.add_argument("--out", default="out")
    p.add_argument("--raw-root", default=None)
    p.add_argument("--repo", default=REPO)
    p.add_argument("--publish", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    root = Path(args.raw_root) if args.raw_root else raw_root()
    folder = Path(args.out) / TAG
    built = []
    for season in args.seasons:
        df = build_season(root, season) if season >= FIRST_SEASON else pl.DataFrame()
        if df.is_empty():
            print(f"{TAG} {season}: no games")
            continue
        folder.mkdir(parents=True, exist_ok=True)
        parquet = folder / f"nbagl_referee_assignments_{season}.parquet"
        df.write_parquet(parquet)
        derive_formats(
            parquet, folder, dataset="NBA G League referee assignments from NBA.com", force=True
        )
        built.append(season)
        print(f"{TAG} {season}: {df.height} rows, {df['game_id'].n_unique()} games")
    if built and (args.publish or args.dry_run):
        result = upload_artifacts(
            folder,
            TAG,
            args.repo,
            seasons=built,
            exts=("parquet", "rds", "csv.gz"),
            notes=NOTES,
            dry_run=args.dry_run,
        )
        if result["failed"]:
            print(f"WARNING: {len(result['failed'])} file(s) failed to publish: {result['failed']}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
