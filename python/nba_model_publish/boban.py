"""BOBAN for the NBA: finished seasons from a file, the season in progress rated every night.

The rating is sportsdataverse's joint impact with every step (``sportsdataverse.nba._joint_impact_build``). Its settings,
its forecasts of box stats and what it believes about every player before a season are fitted once a year, which takes
hours, and come as one file, ``boban/pack_<season>.zip``. With it a season is rated from the night's files in about three
minutes, by :mod:`boban/rate.py <boban>` in an environment of its own: the rest of this repository stays on the
sportsdataverse its other columns were published with. ``boban/history.parquet`` holds the seasons before, as the same
code rated them; a finished season's BOBAN never changes until the whole history is made again (``boban/README.md``).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Optional

import polars as pl

BOBAN_COLS = ["boban_filtered_skill", "boban_projected_rating", "boban_projected_sd"]
#: The names in the rating's own table.
NAMES = dict(zip(BOBAN_COLS, ("joint_impact", "projected_rating", "projected_sd")))
FOLDER = Path(__file__).resolve().parents[2] / "boban"
COACHES: Optional[Path] = Path(__file__).resolve().parent / "data" / "nba_head_coach_runs.csv"
RAW_STORE = "https://raw.githubusercontent.com/sportsdataverse/hoopR-nba-stats-raw/main/nba_stats/json"
DATA_REPO = "sportsdataverse/sportsdataverse-data"

#: The model card's text on BOBAN.
BOBAN_NOTE = (
    "sportsdataverse.nba joint impact with every step, one season after another since 1997. A belief about each "
    "player's offense and defense is aged a year, updated with the season's box prior (forecasts of box stats, "
    "where the shots come from, hustle and tracking stats where the league has them), and then with every "
    "possession at once, the preseason's and the playoffs' counting less, most of the shooters' luck taken out. "
    "No step reads a player's height or listed position. "
    "boban_filtered_skill is the season's rating, boban_projected_rating the forecast for the next season's opening "
    "night, blended with several seasons of plus-minus, and boban_projected_sd the standard deviation of that "
    "forecast, all per 100 possessions, 0 = the possession-weighted league average. No later season's games enter a "
    "rating, but its settings were fitted on all seasons through 2026, to predict the next season's margins and "
    "lineups. Both season_type rows carry the same values; a player with playoff games only has none. boban_* is "
    "null in the first season. Files published before 2027-01-05 held a Kalman filter of plain RAPM "
    "that came back as the season's own RAPM"
)

#: ``rated(season, box_prior)`` -> ``player_id`` and :data:`BOBAN_COLS`.
Rated = Callable[[int, pl.DataFrame], pl.DataFrame]


def history() -> pl.DataFrame:
    """BOBAN of every finished season after the first: ``player_id``, ``season`` and :data:`BOBAN_COLS`."""
    return pl.read_parquet(FOLDER / "history.parquet")


def _uv() -> str:
    """The uv program, which cron's PATH may not have."""
    places = [shutil.which("uv"), *(Path.home() / d / "uv" for d in (".local/bin", ".cargo/bin"))]
    for place in places:
        if place and Path(place).is_file():
            return str(place)
    raise FileNotFoundError("uv is needed to rate BOBAN and is not on the PATH")


def _own_environment() -> dict[str, str]:
    """The environment of the step: none of this process's Python settings, and at most two threads a library."""
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME")}
    return env | {"POLARS_MAX_THREADS": "2", "OPENBLAS_NUM_THREADS": "2", "OMP_NUM_THREADS": "2"}


def rate(season: int, box_prior: pl.DataFrame, *, raw_store_dir: str, repo: str) -> pl.DataFrame:
    """Rate a season in progress from the files as they are now.

    Args:
        season: Season END year; ``boban/pack_<season>.zip`` has to be there.
        box_prior: ``player_id``, ``o_box_prior`` and ``d_box_prior`` of the season as built tonight.
        raw_store_dir: The raw store, a checkout or its address.
        repo: The repository that holds the releases.

    Returns:
        ``player_id`` and :data:`BOBAN_COLS`, one row per player of the season.
    """
    if not (FOLDER / f"pack_{season}.zip").is_file():
        raise FileNotFoundError(
            f"boban/pack_{season}.zip is missing: BOBAN needs a new one before a season starts (boban/README.md)"
        )
    with tempfile.TemporaryDirectory() as tmp:
        prior, out = Path(tmp) / "box_prior.parquet", Path(tmp) / "boban.parquet"
        box_prior.select("player_id", "o_box_prior", "d_box_prior").write_parquet(prior)
        step = [_uv(), "run", "--project", str(FOLDER), "--frozen", "--no-progress", str(FOLDER / "rate.py")]
        args = ["--season", str(season), "--box-prior", str(prior), "--out", str(out)]
        args += ["--raw-store", raw_store_dir, "--repo", repo]
        if COACHES is not None:
            args += ["--coaches", str(COACHES)]
        subprocess.run([*step, *args], check=True, env=_own_environment())
        return pl.read_parquet(out).select("player_id", *(pl.col(NAMES[c]).alias(c) for c in BOBAN_COLS))


def source(raw_store_dir: Optional[str] = None, repo: str = DATA_REPO) -> Rated:
    """What gives each season's BOBAN: the history for a finished season, :func:`rate` for the one after it."""
    past = history()

    def rated(season: int, box_prior: pl.DataFrame) -> pl.DataFrame:
        if season <= past["season"].max():
            return past.filter(pl.col("season") == season).drop("season")
        return rate(season, box_prior, raw_store_dir=raw_store_dir or RAW_STORE, repo=repo)

    return rated
