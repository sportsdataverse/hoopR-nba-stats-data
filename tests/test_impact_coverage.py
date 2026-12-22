"""Coverage guards against mismatched, incomplete and partial games."""

from pathlib import Path

import polars as pl
import pytest
from nba_model_publish.coverage import check_coverage, coverage

FIX = Path(__file__).parent / "fixtures" / "team_strength"


@pytest.fixture(scope="module")
def season():
    return (
        pl.read_parquet(FIX / "possessions/parquet/nba_possessions_2025.parquet"),
        pl.read_parquet(FIX / "schedules/parquet/nba_schedule_2025.parquet"),
    )


def test_complete_games(season):
    report = coverage(*season)
    check_coverage(report)
    assert report["cutoff"] == "2024-11-06"
    assert len(report["game_ids"]) == 120


def test_common_date_cannot_pass_release_check(season):
    p, s = season
    date = s["game_date"].min()
    info = coverage(p, s, through=date)
    assert info["later_games"] == sorted(s.filter(pl.col("game_date") > date)["game_id"])
    with pytest.raises(ValueError, match="later_games"):
        check_coverage(info)


def test_game_omitted_or_undated(season):
    p, s = season
    game = s["game_id"][0]
    keep = pl.col("game_id") != game
    assert coverage(p.filter(keep), s)["missing_games"] == [game]
    assert coverage(p, s.filter(keep))["unscheduled_games"] == [game]
    with pytest.raises(ValueError, match="duplicate"):
        coverage(p, pl.concat([s, s.head(1)]))
