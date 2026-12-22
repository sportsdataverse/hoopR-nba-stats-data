"""Real regular-season coverage exceptions from the producer archive."""

from pathlib import Path

import polars as pl
import pytest
from nba_data_build.v3_backfill import schedule_from_gamelog
from nba_model_publish.coverage import check_coverage, coverage
from nba_model_publish.reconcile import trace_game

FIX = Path(__file__).parent / "fixtures"


def test_canceled_game_stays_on_schedule_without_a_final_score():
    scheduled = schedule_from_gamelog(FIX / "raw", 2013)
    assert scheduled["game_id"].to_list() == ["0021201214"]
    assert scheduled.select("home_pts", "away_pts", "home_wl", "away_wl").row(0) == (None,) * 4
    assert scheduled["matchup"].item() == "BOS vs. IND"


@pytest.fixture(scope="module")
def captures():
    return tuple(
        pl.read_parquet(FIX / "game_disputes" / f"{name}.parquet")
        for name in ("schedule", "possessions", "pbp", "team_log", "player_log")
    )


@pytest.mark.parametrize(
    "game,home,away,events",
    [
        ("0029600070", {36: 7}, {36: -7}, 442),
        ("0029600332", {}, {957: 2}, 492),
        ("0029600370", {88: 2}, {45: 3}, 461),
        ("0020300778", {}, {2407: -3}, 448),
    ],
)
def test_source_disputes_do_not_approve_incomplete_games(captures, game, home, away, events):
    report = trace_game(game, *captures)
    assert report["plays"] == events
    for key, diff in (("home", home), ("away", away)):
        team = report[key]
        assert team["official_minus_events_by_player"] == diff
        assert team["events_minus_possessions"] == 0
        assert team["possessions"] + sum(diff.values()) == team["official"]

    schedule, possessions = captures[:2]
    match = pl.col("game_id") == game
    info = coverage(possessions.filter(match), schedule.filter(match))
    assert info["incomplete_games"] == [game]
    with pytest.raises(ValueError, match="partial regular-season coverage"):
        check_coverage(info)


def test_missing_game_has_no_invented_score(captures):
    report = trace_game("0021201214", *captures)
    assert report["plays"] == report["rows"] == 0
    assert report["away"]["official"] == report["home"]["official"] == 0
    assert report["home"]["events"] is report["away"]["possessions"] is None


def test_incomplete_player_log_does_not_justify_a_correction(captures):
    *other, players = captures
    with pytest.raises(ValueError, match="scores disagree"):
        trace_game("0029600332", *other, players.filter(pl.col("player_id") != 957))
