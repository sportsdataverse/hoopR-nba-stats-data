"""BOBAN's season step, and the copy of sportsdataverse-py's filter it uses until the pinned package has it."""

from pathlib import Path

import polars as pl
import pytest
import sportsdataverse.nba
from nba_model_publish import boban_joint as bj
from nba_model_publish import boban_repair, builders, joint_impact

FIXTURES = Path(__file__).parent / "fixtures" / "boban_repair"


def _season(season):
    possessions = pl.read_parquet(FIXTURES / f"possessions_{season}.parquet")
    impact = pl.read_parquet(FIXTURES / f"impact_{season}.parquet")
    return possessions, impact.filter(pl.col("season_type") == "Regular Season")


@pytest.fixture(scope="module")
def two_seasons():
    ages = pl.read_parquet(FIXTURES / "ages.parquet")
    first, belief = bj.rate(*_season(1997), ages.filter(pl.col("season") <= 1997), 1997, None)
    second, _ = bj.rate(*_season(1998), ages.filter(pl.col("season") <= 1998), 1998, belief)
    return first, belief, second


def test_rate_is_the_filters_season_under_the_published_names(two_seasons):
    _, belief, second = two_seasons
    possessions, prior = _season(1998)
    ages = pl.read_parquet(FIXTURES / "ages.parquet").filter(pl.col("season") <= 1998)
    want, _ = joint_impact.joint_impact_season(
        possessions,
        prior.select("player_id", pl.col("season").cast(pl.Int64), "o_box_prior", "d_box_prior"),
        ages,
        1998,
        state=belief,
        league_id="00",
    )
    assert second.columns == ["player_id", *bj.BOBAN_COLS]
    assert second["player_id"].is_unique().all()
    for mine, theirs in zip(bj.BOBAN_COLS, ("joint_impact", "projected_rating", "projected_sd")):
        assert second[mine].equals(want[theirs].alias(mine))


def test_the_season_before_matters(two_seasons):
    """The fault this replaces: BOBAN was the season's own rating, whatever came before."""
    _, _, second = two_seasons
    ages = pl.read_parquet(FIXTURES / "ages.parquet").filter(pl.col("season") <= 1998)
    alone, _ = bj.rate(*_season(1998), ages, 1998, None)
    both = second.join(alone, on="player_id", suffix="_alone")
    gap = (both["boban_filtered_skill"] - both["boban_filtered_skill_alone"]).abs()
    assert gap.mean() > 0.1


def test_a_season_without_a_box_prior_is_still_rated(two_seasons):
    _, belief, second = two_seasons
    possessions, _ = _season(1998)
    ages = pl.read_parquet(FIXTURES / "ages.parquet").filter(pl.col("season") <= 1998)
    none = pl.DataFrame(
        schema={"player_id": pl.Int64, "season_type": pl.Utf8, "o_box_prior": pl.Float64, "d_box_prior": pl.Float64}
    )
    got, _ = bj.rate(possessions, none, ages, 1998, belief)
    on_court = {i for c in possessions.columns if "_player_" in c for i in possessions[c].drop_nulls()}
    assert set(got["player_id"]) >= on_court
    assert got["boban_filtered_skill"].null_count() == 0
    assert not got.sort("player_id").equals(second.sort("player_id"))


def test_released_possessions_are_the_regular_seasons_without_the_incomplete_games():
    asked = []
    games = ["0029600001", "29600002", bj.INCOMPLETE_GAMES[0], "0049600001", "0019600001"]

    def read(repo, tag, name):
        asked.append((repo, tag, name))
        return pl.DataFrame({"game_id": games})

    got = bj.released_possessions("o/r", read=read)(1997)
    assert asked == [("o/r", "nba_stats_possessions", "nba_possessions_1997")]
    assert got["game_id"].to_list() == ["0029600001", "0029600002"]


def test_the_build_and_the_repair_use_the_same_step():
    assert builders.rate is bj.rate
    assert boban_repair.rate is bj.rate
    assert bj.joint_impact_season is joint_impact.joint_impact_season


def test_the_copy_is_still_needed():
    """Fails once the pinned package has ``joint_impact_season``: delete the copy and import it."""
    assert not hasattr(sportsdataverse.nba, "joint_impact_season")
