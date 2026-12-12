"""Blueprint game-report datasets (stages 27-29) built from two real 2026-27 reports.

The fixtures under ``fixtures/inside_the_game/raw/blueprint/2027`` are www.nba.com
reports filed the way hoopR-nba-stats-raw stage 05 stores them (see that README).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import polars as pl
import pytest
from nba_data_build.models import check_frame, polars_schema
from nba_data_build.reshape import cli, inside_the_game, raw
from nba_data_build.reshape.datasets import BY_KEY, GAME_REPORTS, RELEASE_NOTES
from nba_data_build.reshape.inside_the_game import build_game_report

RAW = Path(__file__).parent / "fixtures" / "inside_the_game" / "raw"
GAMES = ["0012600002", "0022600300"]

#: (game_id -> rows) per dataset, read off the two reports.
ROWS = {
    "game_report_shots": {"0012600002": 172, "0022600300": 175},
    "game_report_spotlights": {"0012600002": 2, "0022600300": 6},
    "game_report_moments": {"0012600002": 5, "0022600300": 5},
}


@pytest.fixture(autouse=True)
def _fresh_cache():
    inside_the_game._game_report_season.cache_clear()
    yield
    inside_the_game._game_report_season.cache_clear()


@pytest.mark.parametrize("key", GAME_REPORTS)
def test_builds_to_the_declared_schema(key):
    df = build_game_report(RAW, BY_KEY[key], 2027)
    assert check_frame(key, df) == [] and df.columns == list(polars_schema(key))
    assert df["season"].unique().to_list() == [2027]
    assert dict(df.group_by("game_id").len().iter_rows()) == ROWS[key]


def test_spotlight_modules_per_game():
    df = build_game_report(RAW, BY_KEY["game_report_spotlights"], 2027)
    got = {g: sorted(d["module"].to_list()) for (g,), d in df.group_by("game_id")}
    assert got["0012600002"] == ["leverage", "leverage"]
    assert got["0022600300"] == [
        "defensive",
        "defensive",
        "gravity",
        "gravity",
        "leverage",
        "leverage",
    ]
    assert df["player_id"].null_count() == 0 and df.schema["player_id"] == pl.Int64


def test_shot_ids_are_int64_and_the_shooter_is_always_known():
    df = build_game_report(RAW, BY_KEY["game_report_shots"], 2027)
    assert df.schema["shooter_player_id"] == df.schema["defender_player_id"] == pl.Int64
    assert df["shooter_player_id"].null_count() == 0
    assert df["game_id"].str.len_chars().unique().to_list() == [10]


@pytest.mark.parametrize("key", GAME_REPORTS)
def test_uncaptured_season_is_empty_with_the_schema(key):
    df = build_game_report(RAW, BY_KEY[key], 2028)
    assert df.is_empty() and df.schema == polars_schema(key)


def test_a_report_filed_under_another_game_raises(tmp_path):
    shutil.copytree(RAW / "blueprint", tmp_path / "blueprint")
    (tmp_path / "blueprint" / "2027" / "0022600300.json").rename(
        tmp_path / "blueprint" / "2027" / "0022600301.json"
    )
    with pytest.raises(ValueError, match="report header is game"):
        build_game_report(tmp_path, BY_KEY["game_report_shots"], 2027)


def test_a_stored_page_without_a_report_adds_no_rows(tmp_path):
    shutil.copytree(RAW / "blueprint", tmp_path / "blueprint")
    (tmp_path / "blueprint" / "2027" / "0022600301.json").write_text(
        json.dumps({"props": {"pageProps": {}}}), encoding="utf-8"
    )
    df = build_game_report(tmp_path, BY_KEY["game_report_moments"], 2027)
    assert df.height == 10


def test_a_url_root_reads_the_schedule_masters_finished_games(tmp_path, monkeypatch):
    # A URL root cannot be listed: the ids come from the committed master, and a
    # finished game nobody captured (404 -> None) adds no rows.
    pl.DataFrame(
        {
            "game_id": [12600002, 22600300, 22600999, 22601000],  # an Int64 master still pads
            "season": [2027, 2027, 2027, 2027],
            "game_status": [3, 3, 3, 1],
        }
    ).write_parquet(tmp_path / "nba_stats_schedule_master.parquet")
    asked: list[str] = []

    def read_game(root, endpoint, gid):
        asked.append(gid)
        path = RAW / endpoint / "2027" / f"{gid}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    monkeypatch.setattr(raw, "read_game", read_game)
    url = "https://raw.githubusercontent.com/o/r/main/nba_stats/json"
    df = build_game_report(url, BY_KEY["game_report_moments"], 2027, base=tmp_path)
    assert sorted(asked) == [*GAMES, "0022600999"]
    assert df.height == 10


def test_cli_builds_all_three_from_one_read(tmp_path, monkeypatch):
    reads: list[str] = []
    real = raw.read_game
    monkeypatch.setattr(raw, "read_game", lambda r, e, g: reads.append(g) or real(r, e, g))
    rc = cli.main(
        [
            "--root",
            str(RAW),
            "--seasons",
            "2027",
            "--datasets",
            *GAME_REPORTS,
            "--out",
            str(tmp_path),
        ]
    )
    assert rc == 0 and sorted(reads) == GAMES  # parsed once for the three datasets
    for key in GAME_REPORTS:
        tag = BY_KEY[key].release_tag
        assert pl.read_parquet(tmp_path / tag / f"{key}_2027.parquet").height == sum(
            ROWS[key].values()
        )


def test_each_tag_has_release_notes():
    assert all(BY_KEY[k].release_tag in RELEASE_NOTES for k in GAME_REPORTS)
