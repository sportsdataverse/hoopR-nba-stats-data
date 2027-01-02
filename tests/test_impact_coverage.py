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


def test_omitted_scoring_period_is_not_a_complete_game(season):
    p, s = season
    game = p["game_id"][0]
    torn = p.filter((pl.col("game_id") != game) | (pl.col("period") != 1))
    info = coverage(torn, s)
    assert not info["missing_games"]
    assert info["incomplete_games"] == [game]
    with pytest.raises(ValueError, match="incomplete_games"):
        check_coverage(info)


@pytest.mark.archive
def test_empty_intersection_prints_missing_games(season, tmp_path, capsys, monkeypatch):
    import json
    import sys

    from nba_model_publish.coverage import main

    p, s = season
    date = s["game_date"].min()
    first = s.filter(pl.col("game_date") == date)
    late = p.join(first.select("game_id"), on="game_id", how="anti")
    late.write_parquet(tmp_path / "nba_possessions_2025.parquet")
    s.write_parquet(tmp_path / "nba_schedule_2025.parquet")
    from shutil import copyfile

    tree = Path(__file__).parents[1] / "nba_stats/player_impact/parquet"
    copyfile(tree / "nba_player_impact_2025.parquet", tmp_path / "nba_player_impact_2025.parquet")
    moved = tree / "nba_player_impact_shifts_2025.parquet"
    if moved.is_file():  # a centered season is read with its shifts file
        copyfile(moved, tmp_path / moved.name)
    monkeypatch.setattr(sys, "argv", ["coverage", str(tmp_path), "2025", "--through", date])
    with pytest.raises(ValueError, match="missing_games"):
        main()
    report = json.loads(capsys.readouterr().out)
    assert report["game_ids"] == []
    assert report["common_date"] is None
    assert report["missing_games"] == sorted(first["game_id"])
