"""Rate one season's BOBAN from its pack and the night's files; ``python/*_model_publish/boban.py`` runs this.

It has its own environment (``pyproject.toml`` and ``uv.lock`` beside it), because it needs a later sportsdataverse
than the rest of this repository is pinned to::

    uv run --project boban --frozen boban/rate.py --season 2027 --box-prior box.parquet --out out.parquet \
        --raw-store RAW --repo sportsdataverse/sportsdataverse-data
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import time
from pathlib import Path

import polars as pl
import requests
from sportsdataverse.nba._joint_impact_build import SeasonBuild, SeasonPack, season_files

HERE = Path(__file__).resolve().parent
#: What a league whose ratings read no coaches gets.
NO_COACHES = {"season": pl.Int64, "team_id": pl.Int64, "coach_id": pl.Utf8, "first_date": pl.Utf8}


def release_file(repo: str, tag: str, name: str) -> pl.DataFrame:
    """A release's parquet file; three tries, then the error."""
    url = f"https://github.com/{repo}/releases/download/{tag}/{name}"
    for wait in (5, 15, None):
        try:
            r = requests.get(url, timeout=180)
            r.raise_for_status()
            return pl.read_parquet(io.BytesIO(r.content))
        except requests.RequestException:
            if wait is None:
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--season", type=int, required=True)
    ap.add_argument("--box-prior", type=Path, required=True, help="player_id, o_box_prior, d_box_prior")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--raw-store", required=True, help="the league's raw store, a checkout or its address")
    ap.add_argument("--repo", required=True, help="the repository that holds the releases")
    ap.add_argument("--coaches", type=Path, help="csv of every run of games of a head coach")
    ap.add_argument("--day", type=dt.date.fromisoformat, help="rate after this day's games; default the last day")
    args = ap.parse_args(argv)
    t0 = time.time()
    pack = SeasonPack.load(HERE / f"pack_{args.season}.zip")
    coaches = pl.DataFrame(schema=NO_COACHES)
    if args.coaches:
        coaches = pl.read_csv(args.coaches, schema_overrides={"coach_id": pl.Utf8})
    files = season_files(
        args.season,
        pack.league_id,
        read=lambda tag, name: release_file(args.repo, tag, name),
        raw=args.raw_store,
        coaches=coaches,
        box_prior=pl.read_parquet(args.box_prior),
    )
    ratings, _ = SeasonBuild(pack, files).on(args.day)
    ratings.write_parquet(args.out)
    print(f"boban: {args.season}, {ratings.height} players, {time.time() - t0:.0f} seconds", flush=True)


if __name__ == "__main__":
    main()
