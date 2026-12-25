"""``war`` counts each possession once (ACC-2026-0643). Real 2025-26 files, published before the repair."""

import hashlib
import json
from pathlib import Path

import polars as pl
import pytest
from nba_model_publish import war_halving as wh
from nba_model_publish.builders import _team_season, calibrate_pts_per_win, player_war
from nba_model_publish.gates import scale_checks, war_per_game

FIXTURES = Path(__file__).parent / "fixtures" / "war_halving"
GAMES = 1230


@pytest.fixture
def published():
    return pl.read_parquet(FIXTURES / "impact_2026.parquet")


@pytest.fixture
def logs():
    return pl.read_parquet(FIXTURES / "team_logs_2026.parquet")


def test_the_builder_gives_the_league_fewer_wins_above_replacement_than_games(published, logs):
    regular = published.filter(pl.col("season_type") == "Regular Season")
    team_season = _team_season(logs.filter(pl.col("season_type") == "regular-season"))
    assert team_season["wins"].sum() == GAMES
    war = player_war(regular, replacement_level=-2.0, pts_per_win=calibrate_pts_per_win(team_season))
    assert regular["war"].sum() > GAMES, "the published file, before the repair"
    # 1,230 wins less 790 above replacement leave a team of replacement players 15 of its 82 games
    assert war["war"].sum() == pytest.approx(790, abs=1)


def test_the_publish_check_refuses_the_doubled_file(published):
    def status(frame):
        return {c["gate"]: c["status"] for c in scale_checks({2026: frame})}["war_per_game"]

    assert war_per_game(published) == pytest.approx(1.28, abs=0.005)
    assert status(published) == "FAIL"
    assert status(published.with_columns(pl.col("war") / 2)) == "PASS"


def test_factor_reads_two_then_one_and_nothing_else(published, logs):
    assert wh.factor(published, logs) == 2.0
    assert wh.factor(published.with_columns(pl.col("war") / 2), logs) == 1.0
    with pytest.raises(ValueError, match="neither"):
        wh.factor(published.with_columns(pl.col("war") * 1.001), logs)


def _release(root: Path, published: pl.DataFrame, logs: pl.DataFrame) -> Path:
    tag = root / wh.TAG
    tag.mkdir(parents=True)
    (root / wh.LOGS_TAG).mkdir()
    published.write_parquet(tag / "nba_player_impact_2026.parquet")
    logs.write_parquet(root / wh.LOGS_TAG / "team_game_logs_2026.parquet")
    pl.read_parquet(FIXTURES / "league_averages_2026.parquet").write_parquet(
        tag / "nba_player_impact_league_averages_2026.parquet"
    )
    digest = hashlib.sha256((tag / "nba_player_impact_2026.parquet").read_bytes()).hexdigest()
    row = {"season": 2026, "alignment": {"sha256": {"nba_player_impact_2026.parquet": digest}}}
    (tag / wh.CARD_NAME).write_text(json.dumps({"models": {"war": "old"}, "seasons": [row]}))
    return root


def test_repair_changes_war_and_nothing_else(published, logs, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    assert wh.repair([2026], _release(tmp_path / "rel", published, logs), out) == [2026]

    fixed = pl.read_parquet(out / "nba_player_impact_2026.parquet")
    assert fixed.drop("war").equals(published.drop("war"))
    assert (fixed["war"] * 2 - published["war"]).abs().max() < 1e-12

    old = pl.read_parquet(FIXTURES / "league_averages_2026.parquet")
    new = pl.read_parquet(out / "nba_player_impact_league_averages_2026.parquet")
    other = pl.col("metric") != "war"
    assert new.filter(other).equals(old.filter(other))
    regular = fixed.filter(pl.col("season_type") == "Regular Season")["war"]
    row = new.filter(~other, pl.col("category") == "player_impact_regular_season").row(0, named=True)
    assert (row["mean"], row["median"], row["sd"]) == pytest.approx(
        (regular.mean(), regular.median(), regular.std())
    )

    card = json.loads((out / wh.CARD_NAME).read_text())
    digest = hashlib.sha256((out / "nba_player_impact_2026.parquet").read_bytes()).hexdigest()
    assert card["seasons"][0]["alignment"]["sha256"]["nba_player_impact_2026.parquet"] == digest
    assert "counted once" in card["models"]["war"]
    assert {p.suffix for p in out.iterdir()} == {".parquet", ".csv", ".rds", ".json"}


def test_a_season_already_right_is_left_alone(published, logs, tmp_path):
    rel = _release(tmp_path / "rel", published.with_columns(pl.col("war") / 2), logs)
    out = tmp_path / "out"
    out.mkdir()
    assert wh.repair([2026], rel, out) == [] and not list(out.iterdir())


def test_a_file_the_card_does_not_describe_stops_the_run(published, logs, tmp_path):
    rel = _release(tmp_path / "rel", published, logs)
    published.head(5).write_parquet(rel / wh.TAG / "nba_player_impact_2026.parquet")
    with pytest.raises(ValueError, match="model card"):
        wh.repair([2026], rel, tmp_path)
