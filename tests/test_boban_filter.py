"""The copy of sportsdataverse-py's filter that BOBAN uses until the pinned package has it (``boban_filter``)."""

import inspect
from pathlib import Path

import polars as pl
from nba_model_publish import boban_filter, boban_repair, builders
from sportsdataverse.nba import nba_darko

FIXTURES = Path(__file__).parent / "fixtures" / "boban_repair"


def test_without_a_penalty_it_is_the_packages_filter():
    rows = []
    for season in (1997, 1998, 1999):
        impact = pl.read_parquet(FIXTURES / f"impact_{season}.parquet")
        rows.append(
            impact.filter(pl.col("season_type") == "Regular Season").select(
                "player_id",
                season=pl.lit(season, dtype=pl.Int64),
                rating="rapm",
                weight=pl.col("off_poss") + pl.col("def_poss"),
            )
        )
    panel, ages = pl.concat(rows).drop_nulls(), pl.read_parquet(FIXTURES / "ages.parquet")
    mine = boban_filter.nba_darko(panel, ages)
    assert mine.height > 100
    assert mine.equals(nba_darko(panel, ages))


def test_the_build_and_the_repair_use_the_copy():
    assert builders.nba_darko is boban_filter.nba_darko
    assert boban_repair.nba_darko is boban_filter.nba_darko


def test_the_copy_is_still_needed():
    """Fails once the pinned package takes ``rating_penalty``: delete the copy and this file."""
    assert "rating_penalty" not in inspect.signature(nba_darko).parameters
