"""Stage 17 (``nba_model_publish timeout-habits``) on five real games."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from nba_model_publish import timeout_habits as th

FIXTURE = Path(__file__).parent / "fixtures" / "timeout_habits"
OKC, HOU, CHARLOTTE, ATL = 1610612760, 1610612745, 1610612766, 1610612737
SEASONS = (1997, 2000, 2001, 2018, 2026)


def _inputs(season: int) -> list[pl.DataFrame]:
    return [
        pl.read_parquet(FIXTURE / f"{name}_{season}.parquet")
        for name in ("pbp", "possessions", "schedule")
    ]


def _game(season: int) -> dict[int, dict]:
    return {r["team_id"]: r for r in th.game_table(*_inputs(season)).iter_rows(named=True)}


@pytest.fixture(scope="module")
def games() -> pl.DataFrame:
    return pl.concat(th.game_table(*_inputs(s)) for s in SEASONS)


def test_counts_match_the_game_log_read_by_hand():
    """HOU: 7:10 and 11:09 left in the first two quarters, 4:33 and 2:32 in the third, 6 more by the end
    of the fourth less the two before 3:00; the one at 1:43 was a challenge. Overtime is not counted."""
    game = _game(2026)
    want = {
        HOU: {"timeouts": 7, "challenge_timeouts": 1, "early": True, "left_at_3_min": 2},
        OKC: {"timeouts": 5, "challenge_timeouts": 1, "early": False, "left_at_3_min": 3},
    }
    for team, columns in want.items():
        assert {k: game[team][k] for k in columns} == columns
    assert game[HOU]["first_minutes"] == pytest.approx((720 - 430) / 60)


def test_charlotte_gets_its_own_timeouts():
    game = _game(2001)
    assert set(game) == {CHARLOTTE, ATL}
    assert game[CHARLOTTE]["timeouts"] == game[ATL]["timeouts"] == 5
    assert game[CHARLOTTE]["left_at_3_min"] is None  # another rule before 2017-18


def test_a_repeated_row_counts_once():
    """Golden State's timeout at 1:30 of the fourth is in the feed twice, with the same count."""
    pbp, _, schedule = _inputs(2000)
    warriors = 1610612744
    rows = pbp.filter(th._regulation(), th._CHARGED, pl.col("person_id") == warriors)
    assert rows.filter(pl.col("period") == 4, pl.col("seconds_remaining") == 90)[
        "order_index"
    ].to_list() == [476, 477]
    counted = th.charged_timeouts(pbp, th.season_games(schedule)).filter(
        pl.col("team_id") == warriors
    )
    assert (rows.height, counted.height) == (9, 8)


def test_a_count_stuck_at_zero_keeps_every_timeout():
    pbp, _, schedule = _inputs(2018)
    counted = th.charged_timeouts(pbp, th.season_games(schedule))
    assert counted["used"].unique().to_list() == [0]
    assert dict(counted.group_by("team_id").len().iter_rows()) == {1610612740: 6, 1610612757: 4}


def test_a_game_with_no_timeout_on_record_is_left_out(games):
    assert games.filter(pl.col("season") == 1997)["timeouts"].to_list() == [0, 0]
    tables = th.build(games, th.coach_runs())
    assert tables[th.TEAM]["season"].unique().sort().to_list() == [2000, 2001, 2018, 2026]


@pytest.mark.parametrize("season", [2000, 2001, 2018, 2026])
def test_run_columns_match_a_plain_loop(season):
    pbp, possessions, schedule = _inputs(season)
    calls = th.charged_timeouts(pbp, th.season_games(schedule)).filter(pl.col("challenge") == False)
    game = {
        t: dict.fromkeys(("down", "down_timeouts", "run_timeouts", "run_points"), 0)
        for t in _game(season)
    }
    for period in range(1, 5):
        rows = possessions.filter(pl.col("period") == period).sort("possession_number").to_dicts()
        start = -1
        for i, row in enumerate(rows):
            team, end = row["offense_team_id"], row["end_order_index"]
            called = calls.filter(
                pl.col("period") == period,
                pl.col("team_id") == team,
                pl.col("order_index") > start,
                pl.col("order_index") <= end,
            ).height
            start = end
            if i < 6 or (period == 4 and row["start_seconds_remaining"] < 120):
                continue
            run = sum(
                r["points"] * (-1 if r["offense_team_id"] == team else 1) for r in rows[i - 6 : i]
            )
            game[team]["down"] += run >= 5
            game[team]["down_timeouts"] += run >= 5 and called > 0
            game[team]["run_timeouts"] += called > 0
            game[team]["run_points"] += run if called else 0
    built = _game(season)
    assert {t: {k: built[t][k] for k in v} for t, v in game.items()} == game


def test_coaches_are_named_by_date(games):
    coach = th.build(games, th.coach_runs())[th.COACH]
    names = dict(coach.filter(pl.col("season") == 2026).select("team_id", "coach_name").iter_rows())
    assert names == {OKC: "Mark Daigneault", HOU: "Ime Udoka"}


def test_no_coach_run_overlaps_another():
    runs = th.coach_runs().sort("season", "team_id", "first_date")
    before = pl.col("last_date").shift(1).over("season", "team_id")
    assert runs.filter(pl.col("first_date") <= before).is_empty()
    assert (
        runs.group_by("season")
        .agg(pl.col("team_id").n_unique())
        .filter(pl.col("team_id") < 29)
        .is_empty()
    )


def _source(games: pl.DataFrame) -> dict[int, dict[str, int]]:
    return {
        s: {"scheduled": n, "without_possessions": 0, "timeouts_naming_no_team": 0}
        for s, n in games.group_by("season").len().iter_rows()
    }


def test_check_names_what_is_wrong(games):
    """Three games are not three seasons, so the team count fails here; the rest must show up beside it."""
    games = games.filter(pl.col("season").is_in([1997, 2001, 2026]))
    tables = th.build(games, th.coach_runs())
    with pytest.raises(ValueError) as clean:
        th.check(tables, games, _source(games))
    assert "2026: 2 teams, not 30" in str(clean.value)
    assert "1997: 2 of 2 team games have no timeout on record" in str(clean.value)
    for other in ("no coach", "repeats", "add up", "feed's own count", "have play-by-play"):
        assert other not in str(clean.value)

    no_coach = th.build(games, th.coach_runs().filter(pl.col("season") != 2026))
    with pytest.raises(ValueError, match=r"no coach, by season: \[\(2026, 2\)\]"):
        th.check(no_coach, games, _source(games))
    source = _source(games)
    source[2026]["scheduled"] = 4
    with pytest.raises(ValueError, match="2026: 2 of 4 team games have play-by-play"):
        th.check(tables, games, source)
    source = _source(games)
    source[2026]["without_possessions"] = 1
    with pytest.raises(ValueError, match="2026: 1 games lack possessions in a quarter"):
        th.check(tables, games, source)
    off = games.with_columns(feed_count=pl.col("feed_count") + 1)
    with pytest.raises(ValueError, match="match the feed's own count"):
        th.check(tables, off, _source(games))
    twice = {**tables, th.TEAM: pl.concat([tables[th.TEAM], tables[th.TEAM].head(1)])}
    with pytest.raises(ValueError, match="nba_timeout_habits_team: a key repeats"):
        th.check(twice, games, _source(games))


@pytest.mark.parametrize("season", SEASONS)
def test_a_game_missing_a_quarter_of_possessions_is_counted(season):
    _, possessions, schedule = _inputs(season)
    n = schedule["game_id"].n_unique()
    assert th.missing_quarters(possessions, schedule) == 0
    assert th.missing_quarters(possessions.filter(pl.col("period") != 3), schedule) == n
