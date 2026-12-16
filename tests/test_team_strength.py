"""Stage 30 ``team_strength`` on one real committed season, and the seasons it must skip.

The oracle is the league's own standings (``nba_stats/standings``): wins and losses come
from the schedule and ``games`` from the possessions, so matching it checks both inputs.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from nba_data_build.models import polars_schema
from nba_data_build.reshape import build, cli, datasets

REPO = Path(__file__).resolve().parents[1]
BASE = REPO / "nba_stats"
SEASON = 2025

#: Reads the committed nba_stats/ tree, which PR CI does not check out.
real = pytest.mark.archive


@pytest.fixture(scope="module")
def strength() -> pl.DataFrame:
    if not (BASE / "possessions" / "parquet" / f"nba_possessions_{SEASON}.parquet").is_file():
        pytest.skip(f"no committed possessions under {BASE}")
    return build.build_team_strength(BASE, SEASON)


@real
def test_record_matches_the_official_standings(strength: pl.DataFrame) -> None:
    standings = pl.read_parquet(BASE / "standings" / "parquet" / f"standings_{SEASON}.parquet")
    cols = ["team_id", "wins", "losses"]
    assert strength.select(cols).sort("team_id").equals(standings.select(cols).sort("team_id"))
    assert (strength["games"] == strength["wins"] + strength["losses"]).all()


@real
def test_schema_and_ratings(strength: pl.DataFrame) -> None:
    assert list(strength.schema.items()) == list(polars_schema("team_strength").items())
    assert set(strength["season"]) == {SEASON}
    assert strength["team_id"].is_unique().all()
    net = strength["adj_off_rtg"] - strength["adj_def_rtg"]
    assert (net - strength["adj_net_rtg"]).abs().max() < 1e-9
    assert strength.select(pl.corr("adj_net_rtg", "net_rtg")).item() > 0.98


def test_released_slice_builds_the_contract() -> None:
    """The first 120 games of 2025 from the release: runs in CI, where the tree is absent."""
    fixture = Path(__file__).parent / "fixtures" / "team_strength"
    out = build.build_team_strength(fixture, 2025)
    assert list(out.schema.items()) == list(polars_schema("team_strength").items())
    sched = pl.read_parquet(fixture / "schedules" / "parquet" / "nba_schedule_2025.parquet")
    won: dict[int, int] = {}
    lost: dict[int, int] = {}
    for g in sched.iter_rows(named=True):
        sides = [g["home_team_id"], g["away_team_id"]]
        winner, loser = sides if g["home_pts"] > g["away_pts"] else sides[::-1]
        won[winner] = won.get(winner, 0) + 1
        lost[loser] = lost.get(loser, 0) + 1
    for row in out.iter_rows(named=True):
        assert (row["wins"], row["losses"]) == (
            won.get(row["team_id"], 0),
            lost.get(row["team_id"], 0),
        )
    assert out["games"].sum() == 2 * sched.height
    # ratings and pace by hand from the possessions: a swapped side or the other league's
    # clock (40 minutes, 20% off) fails here
    poss = pl.read_parquet(fixture / "possessions" / "parquet" / "nba_possessions_2025.parquet")
    for side, rate, adj in (
        ("offense", "off_rtg", "adj_off_rtg"),
        ("defense", "def_rtg", "adj_def_rtg"),
    ):
        by_hand = poss.group_by(pl.col(f"{side}_team_id").alias("team_id")).agg(
            (100 * pl.col("points").sum() / pl.len()).alias("by_hand")
        )
        j = out.join(by_hand, on="team_id", validate="1:1")
        assert j.height == out.height
        assert (j[rate] - j["by_hand"]).abs().max() < 1.0
        assert j.select(pl.corr(adj, "by_hand")).item() > 0.85
    minutes = poss.group_by("game_id").agg((48 + 5 * (pl.col("period").max() - 4).clip(0)).alias("m"))
    per_game = poss.height / 2 / minutes["m"].sum() * 48
    assert abs(out["pace"].mean() / per_game - 1) < 0.03


def _tree(base: Path, home_pts: int | None) -> Path:
    """Opening night in the schedule, one preseason possession in the possessions file."""
    for key, stem, frame in (
        ("possessions", "nba_possessions_2099", {"season": [2099], "game_id": ["0"]}),
        (
            "schedules",
            "nba_schedule_2099",
            {
                "season": [2099],
                "season_type": ["regular-season"],
                "game_id": ["1"],
                "home_pts": [home_pts],
            },
        ),
    ):
        (base / key / "parquet").mkdir(parents=True)
        schema = {"home_pts": pl.Int64} if key == "schedules" else None
        pl.DataFrame(frame, schema_overrides=schema).write_parquet(
            base / key / "parquet" / f"{stem}.parquet"
        )
    return base


@pytest.mark.parametrize("home_pts", [None, 100])
def test_no_regular_season_possessions_is_skipped_not_fatal(
    tmp_path: Path, capsys, home_pts
) -> None:
    # Preseason possessions only, before opening night (None) or with its final already in the
    # schedule (100). sdv-py raises on that, and a raise would stop every later dataset of the run.
    base = _tree(tmp_path / "tree", home_pts)
    out = tmp_path / "out"
    argv = [
        "--datasets",
        "team_strength",
        "--seasons",
        "2099",
        "--base",
        str(base),
        "--out",
        str(out),
    ]
    assert cli.main(argv) == 0
    assert "skip team_strength 2099: no rows" in capsys.readouterr().out
    assert not list(out.rglob("*.parquet"))


def test_missing_files_are_an_empty_frame(tmp_path: Path) -> None:
    assert build.build_team_strength(tmp_path, 2099).is_empty()


def test_registry_entry() -> None:
    ds = datasets.BY_KEY["team_strength"]
    assert (ds.release_tag, ds.stem, ds.level) == (
        "nba_stats_team_strength",
        "team_strength",
        "derived",
    )
    assert ds.release_tag in datasets.RELEASE_NOTES
