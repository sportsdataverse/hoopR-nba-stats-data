"""``game_hustle`` (stage 31): the per-game hustle box score."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from nba_data_build.models import check_frame, polars_schema
from nba_data_build.reshape.build import build
from nba_data_build.reshape.datasets import BY_KEY

#: A real capture, cut to two players and two teams.
GID = "0022300061"
REAL = Path(__file__).parent / "fixtures" / "game_hustle" / f"{GID}.json"
SPEC = BY_KEY["game_hustle"]


def _store(tmp_path: Path, season: int, *gids: str) -> Path:
    d = tmp_path / "hustlestatsboxscore" / str(season)
    d.mkdir(parents=True, exist_ok=True)
    for gid in gids:
        shutil.copy(REAL, d / f"{gid}.json")
        if gid != GID:
            text = (d / f"{gid}.json").read_text(encoding="utf-8").replace(GID, gid)
            (d / f"{gid}.json").write_text(text, encoding="utf-8")
    return d


def test_a_real_game_matches_the_declared_schema(tmp_path: Path) -> None:
    _store(tmp_path, 2024, GID)
    df = build(tmp_path, SPEC, 2024)
    assert check_frame("game_hustle", df) == []
    assert set(df.columns) == set(polars_schema("game_hustle"))
    row = df.filter(df["player_id"] == 1627752).to_dicts()[0]
    assert row["player_name"] == "Taurean Prince" and row["game_id"] == GID
    assert (row["contested_shots"], row["contested_shots_2_pt"], row["contested_shots_3_pt"]) == (
        7,
        4,
        3,
    )
    assert (row["deflections"], row["box_outs"], row["season_type_id"]) == (1, 1, "2")


def test_a_blank_placeholder_never_becomes_a_player_row(tmp_path: Path) -> None:
    """The builder stamps ``game_id``, so an unfiltered blank row would look real."""
    d = _store(tmp_path, 2024, GID)
    payload = json.loads(REAL.read_text(encoding="utf-8"))
    for rs in payload["resultSets"]:
        rs["rowSet"] = [[None] * len(rs["headers"])]
    (d / "0022300062.json").write_text(json.dumps(payload), encoding="utf-8")
    assert build(tmp_path, SPEC, 2024)["game_id"].unique().to_list() == [GID]


def test_2016_keeps_the_playoffs_and_drops_the_regular_season_trial(tmp_path: Path) -> None:
    _store(tmp_path, 2016, "0021500001", "0041500101")
    assert build(tmp_path, SPEC, 2016)["game_id"].unique().to_list() == ["0041500101"]


def test_a_fractional_count_stops_the_build(tmp_path: Path) -> None:
    d = _store(tmp_path, 2024, GID)
    payload = json.loads(REAL.read_text(encoding="utf-8"))
    players = next(rs for rs in payload["resultSets"] if rs["name"] == "PlayerStats")
    players["rowSet"][0][players["headers"].index("DEFLECTIONS")] = 1.5
    (d / f"{GID}.json").write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="not a whole number"):
        build(tmp_path, SPEC, 2024)


def _zero(d: Path, gid: str, *headers: str) -> None:
    """Serve ``headers`` as 0 for every player, as upstream does when it did not track them."""
    path = d / f"{gid}.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    players = next(rs for rs in payload["resultSets"] if rs["name"] == "PlayerStats")
    for row in players["rowSet"]:
        for h in headers:
            row[players["headers"].index(h)] = 0.0
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_a_partly_recorded_game_has_nulls_not_zeros(tmp_path: Path) -> None:
    other = "0021800331"
    d = _store(tmp_path, 2019, "0021800001", other)
    _zero(d, other, "CONTESTED_SHOTS", "CONTESTED_SHOTS_2PT", "CONTESTED_SHOTS_3PT", "BOX_OUTS")
    df = build(tmp_path, SPEC, 2019)
    partial, full = (df.filter(df["game_id"] == g) for g in (other, "0021800001"))
    for col in ("contested_shots", "contested_shots_3_pt", "screen_assists", "box_outs"):
        assert partial[col].null_count() == partial.height > 0, col
        assert full[col].null_count() == 0, col
    assert partial["deflections"].to_list() == full["deflections"].to_list()
    assert partial["loose_balls_recovered"].null_count() == 0


@pytest.mark.parametrize(("season", "gid"), [(2017, "0021600001"), (2018, "0021700001")])
def test_box_outs_start_in_2017_18(tmp_path: Path, season: int, gid: str) -> None:
    _store(tmp_path, season, gid)
    df = build(tmp_path, SPEC, season)
    untracked = df.height if season < 2018 else 0
    for col in ("box_outs", "def_boxouts", "off_loose_balls_recovered"):
        assert df[col].null_count() == untracked, col
    assert df["contested_shots"].null_count() == df["loose_balls_recovered"].null_count() == 0
    assert check_frame("game_hustle", df) == []
