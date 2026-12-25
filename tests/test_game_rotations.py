"""``game_rotations`` (stage 32): when each player was on the floor."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import polars as pl
import pytest
from nba_data_build.models import check_frame, polars_schema
from nba_data_build.reshape.build import build
from nba_data_build.reshape.datasets import BY_KEY

FIXTURES = Path(__file__).parent / "fixtures" / "game_rotations"
#: Two whole real captures: a one-overtime playoff game upstream serves right, and a play-in
#: game where it serves one team's stints broken.
GOOD, BROKEN = "0042300115", "0052200131"
SPEC = BY_KEY["game_rotations"]
#: Side -> team, and each player's seconds, points and plus-minus, from the published
#: `nba_stats_player_boxscores` of GOOD.
SIDES = {"away": [1610612755], "home": [1610612752]}
BOX = {
    1630178: (3114, 46, 3),
    202699: (2952, 19, 11),
    203954: (2866, 19, 14),
    1626162: (2346, 14, 7),
    201587: (1980, 8, 5),
    200768: (1587, 0, 2),
    1626166: (818, 6, -7),
    1630194: (237, 0, -5),
    1628404: (3180, 18, -6),
    1628973: (3051, 40, -9),
    1628384: (3020, 17, -10),
    1630540: (2009, 14, -1),
    1628392: (1593, 6, -9),
    1628978: (1541, 9, 3),
    1629011: (1506, 2, 2),
}
BROKEN_FLAGS = {1610612740: [True], 1610612760: [False]}


def _store(tmp_path: Path, season: int, gid: str) -> Path:
    d = tmp_path / "gamerotation" / str(season)
    d.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copy(FIXTURES / f"{gid}.json", d / f"{gid}.json"))


def _edit(path: Path, change) -> None:
    payload = json.loads(path.read_text(encoding="utf-8"))
    change({rs["name"]: rs for rs in payload["resultSets"]})
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_a_real_game_matches_the_declared_schema(tmp_path: Path) -> None:
    _store(tmp_path, 2024, GOOD)
    df = build(tmp_path, SPEC, 2024)
    assert check_frame("game_rotations", df) == []
    assert set(df.columns) == set(polars_schema("game_rotations"))
    assert dict(df.group_by("side").agg(pl.col("team_id").unique()).iter_rows()) == SIDES
    assert df["game_id"].unique().to_list() == [GOOD]
    assert df["season_type_id"].unique().to_list() == ["4"]
    assert df["rotation_complete"].all()


def test_stints_add_up_to_the_box_score(tmp_path: Path) -> None:
    """Seconds, points and plus-minus from the published box score of the same game."""
    _store(tmp_path, 2024, GOOD)
    got = (
        build(tmp_path, SPEC, 2024)
        .group_by("person_id")
        .agg(
            (pl.col("out_time_real") - pl.col("in_time_real")).sum() / 10,
            pl.col("player_pts").sum(),
            pl.col("pt_diff").sum(),
        )
    )
    rows = {r[0]: r[1:] for r in got.iter_rows()}
    for person_id, (seconds, points, plus_minus) in BOX.items():
        assert rows[person_id][0] == pytest.approx(seconds, abs=1)
        assert rows[person_id][1:] == (points, plus_minus)


def test_only_the_broken_team_is_marked_and_its_rows_are_kept(tmp_path: Path) -> None:
    raw = json.loads(_store(tmp_path, 2023, BROKEN).read_text(encoding="utf-8"))
    df = build(tmp_path, SPEC, 2023)
    assert df.height == sum(len(rs["rowSet"]) for rs in raw["resultSets"])
    flags = df.group_by("team_id").agg(pl.col("rotation_complete").unique())
    assert dict(flags.iter_rows()) == BROKEN_FLAGS


def test_a_missing_stint_marks_that_team_only(tmp_path: Path) -> None:
    _edit(_store(tmp_path, 2024, GOOD), lambda sets: sets["AwayTeam"]["rowSet"].pop())
    df = build(tmp_path, SPEC, 2024)
    flags = df.group_by("side").agg(pl.col("rotation_complete").unique())
    assert dict(flags.iter_rows()) == {"away": [False], "home": [True]}


@pytest.mark.parametrize("now", [31_000.0, 25_800.0])
def test_a_game_captured_midway_is_not_complete(tmp_path: Path, now: float) -> None:
    """Both teams have five players throughout, up to a time no game ends at."""

    def cut(sets: dict) -> None:
        for rs in sets.values():
            on, off = (rs["headers"].index(c) for c in ("IN_TIME_REAL", "OUT_TIME_REAL"))
            rs["rowSet"] = [
                [*r[:off], min(r[off], now), *r[off + 1 :]] for r in rs["rowSet"] if r[on] < now
            ]

    _edit(_store(tmp_path, 2024, GOOD), cut)
    df = build(tmp_path, SPEC, 2024)
    assert not df["rotation_complete"].any()


def test_rows_of_another_game_are_dropped(tmp_path: Path) -> None:
    def blank_away(sets: dict) -> None:
        rs = sets["AwayTeam"]
        rs["rowSet"] = [[None] * len(rs["headers"])]

    _edit(_store(tmp_path, 2024, GOOD), blank_away)
    assert build(tmp_path, SPEC, 2024)["side"].unique().to_list() == ["home"]


def test_a_fractional_clock_stops_the_build(tmp_path: Path) -> None:
    def half(sets: dict) -> None:
        rs = sets["HomeTeam"]
        rs["rowSet"][0][rs["headers"].index("OUT_TIME_REAL")] += 0.5

    _edit(_store(tmp_path, 2024, GOOD), half)
    with pytest.raises(ValueError, match="not a whole number"):
        build(tmp_path, SPEC, 2024)
