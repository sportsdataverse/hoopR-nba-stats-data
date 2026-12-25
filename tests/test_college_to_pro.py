"""Stage 16 (``nba_model_publish college-to-pro``) on eight real players."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from nba_model_publish import college_to_pro as cp

FIXTURE = Path(__file__).parent / "fixtures" / "college_to_pro"
CURRY, FREEDOM, MOSES_BROWN = "201939", "202683", "1629650"


@pytest.fixture
def inputs() -> dict[str, pl.DataFrame]:
    return {name: pl.read_parquet(FIXTURE / f"{name}.parquet") for name in cp.INPUTS}


def _links(people: pl.DataFrame) -> dict[str, tuple]:
    rows = people.select("player_name", "college_espn_id", "college_match").iter_rows()
    return {name: (espn_id, match) for name, espn_id, match in rows}


def test_each_player_is_linked_to_the_right_college_id(inputs):
    people, _, conflicts = cp.build(inputs, 2026)
    assert conflicts == []
    assert _links(people) == {
        "Stephen Curry": ("32284", "draft_slot"),
        "Jalen Brunson": ("3934672", "espn_id"),
        "Bub Carrington": ("4845374", "espn_id"),
        "Nigel Hayes-Davis": ("66198", "name_variant"),
        "Fred VanVleet": ("62189", "name_school"),
        "Matthew Dellavedova": ("49134", "name_school"),
        "Moses Brown": ("4397126", "espn_id"),
        "Enes Freedom": (None, None),
    }


def test_a_shared_espn_id_does_not_link_two_people(inputs):
    """3975 is Curry on the NBA site and another player on the college site."""
    xw = inputs["crosswalk"].filter(pl.col("nba_player_id") == CURRY)
    assert xw["espn_athlete_id"].to_list() == ["3975"]
    _, seasons, _ = cp.build(inputs, 2026)
    other = seasons.filter(pl.col("espn_id") == "3975")
    assert other.height and other["nba_id"].null_count() == other.height


def test_a_season_after_the_draft_is_not_the_players(inputs):
    people, seasons, _ = cp.build(inputs, 2026)
    rows = seasons.filter(pl.col("espn_id") == "4397126").sort("season")
    assert rows.select("season", "nba_id").rows() == [(2019, MOSES_BROWN), (2022, None)]
    brown = people.filter(pl.col("nba_id") == MOSES_BROWN)
    assert brown["last_college_season"].item() == 2019


def test_nba_totals_are_the_published_ones(inputs):
    people, _, _ = cp.build(inputs, 2026)
    curry = people.filter(pl.col("nba_id") == CURRY).row(0, named=True)
    rows = inputs["impact"].filter(
        pl.col("player_id").cast(pl.String) == CURRY, pl.col("season_type") == "Regular Season"
    )
    assert curry["class_year"] == 2009 and curry["nba_seasons"] == rows.height
    assert curry["nba_games"] == rows["gp"].sum()
    first4 = rows.filter(pl.col("season") <= 2013)
    assert curry["first4_war"] == pytest.approx(first4["war"].sum(), abs=1e-3)
    freedom = people.filter(pl.col("nba_id") == FREEDOM).row(0, named=True)
    assert freedom["nba_games"] > 0 and freedom["college_history_complete"] is None


def test_nothing_after_the_last_season_is_read(inputs):
    people, seasons, _ = cp.build(inputs, 2020)
    assert seasons["season"].max() <= 2020
    assert people["last_nba_season"].max() <= 2020
    assert "Bub Carrington" not in people["player_name"].to_list()


def test_a_team_takes_its_seasons_most_common_name(inputs):
    """ESPN writes Fordham's name on a few East Carolina lines; the majority of the season wins."""
    line = inputs["stats"].filter(pl.col("athlete_id").cast(pl.String) == "32284").tail(1)
    wrong = line.with_columns(
        athlete_id=pl.lit("1").cast(line.schema["athlete_id"]),
        team_display_name=pl.lit("Zzz Zebras"),
    )
    stats = pl.concat([inputs["stats"], wrong])
    _, teams = cp.college_seasons(inputs["value"], stats, 2026)
    team = line["team_id"].cast(pl.String).item()
    assert teams.filter(pl.col("team_id") == team)["college_team"].item() == "Davidson Wildcats"


def test_check_stops_on_conflicts_and_missing_links(inputs):
    people, seasons, _ = cp.build(inputs, 2026)
    # one of the four drafted players here is unlinked, far under the floor
    with pytest.raises(ValueError, match="drafted out of college are linked"):
        cp.check(people, seasons, [])
    linked = people.filter(pl.col("nba_id") != FREEDOM)
    assert cp.check(linked, seasons, [])["rows"][cp.PEOPLE] == 7
    with pytest.raises(ValueError, match="keys disagree on 1 players"):
        cp.check(linked, seasons, ["201939: x"])
    with pytest.raises(ValueError, match="a college season repeats"):
        cp.check(linked, pl.concat([seasons, seasons.head(1)]), [])


def test_two_keys_that_disagree_are_reported(inputs):
    """Brunson's draft slot handed to VanVleet's college id, under Brunson's name."""
    core = inputs["core"].with_columns(
        athlete_id=pl.when(pl.col("full_name") == "Jalen Brunson")
        .then(pl.lit("62189").cast(inputs["core"].schema["athlete_id"]))
        .otherwise("athlete_id")
    )
    _, _, conflicts = cp.build({**inputs, "core": core}, 2026)
    assert any("1628973" in c for c in conflicts)


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("Cam Thomas", "Cameron Thomas", True),
        ("Jalen Smith", "Jaden Smith", False),
        ("Nene", "Nene", False),
    ],
)
def test_name_variants(a, b, same):
    assert cp.is_variant(a, b) is same
