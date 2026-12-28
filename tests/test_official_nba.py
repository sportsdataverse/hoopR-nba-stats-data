"""``l2m`` (stage 33) and ``referee_assignments`` (stage 34) on real official.nba.com payloads."""

from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path

import polars as pl
import pytest
from nba_data_build.models import check_frame, polars_schema
from nba_data_build.reshape import cli, official_nba
from nba_data_build.reshape.datasets import BY_KEY, RELEASE_NOTES
from nba_data_build.reshape.official_nba import build_l2m, build_referee_assignments

FX = Path(__file__).parent / "fixtures" / "official_nba"
RAW, BASE = FX / "raw", FX / "nba_stats"
POSTPONED = "0022500529"


@pytest.fixture(scope="module")
def l2m() -> pl.DataFrame:
    return build_l2m(RAW, 2026, BASE)


@pytest.fixture(scope="module")
def crews() -> pl.DataFrame:
    return build_referee_assignments(RAW, 2026, BASE)


def _payload(folder: str, season: int, stem: str) -> dict:
    return json.loads((RAW / folder / str(season) / f"{stem}.json").read_text(encoding="utf-8"))


@pytest.fixture
def raw_copy(tmp_path: Path) -> Path:
    return Path(shutil.copytree(RAW, tmp_path / "raw"))


def test_frames_match_the_models(l2m: pl.DataFrame, crews: pl.DataFrame) -> None:
    for key, df in (("l2m", l2m), ("referee_assignments", crews)):
        assert check_frame(key, df) == []
        assert df.schema == polars_schema(key)
        assert BY_KEY[key].release_tag in RELEASE_NOTES


def test_every_graded_play_is_kept_in_report_order(l2m: pl.DataFrame) -> None:
    for gid in ("0022500510", "0022501218", "0052500131"):
        source = _payload("official_nba_l2m", 2026, gid)["l2m"]
        rows = l2m.filter(pl.col("game_id") == gid)
        assert rows["play_num"].to_list() == list(range(1, len(source) + 1))
        assert rows["pc_time"].to_list() == [r["PCTime"] for r in source]
    assert l2m["game_id"].n_unique() == 3


def test_the_game_is_on_every_row(l2m: pl.DataFrame) -> None:
    game = _payload("official_nba_l2m", 2026, "0052500131")["game"][0]
    row = l2m.filter(pl.col("game_id") == "0052500131").row(0, named=True)
    assert row["season"] == 2026 and row["season_type_id"] == "5"
    assert (row["home_team_id"], row["home_score"]) == (game["HomeTeamId"], game["HomeTeamScore"])
    assert (row["away_team_id"], row["away_score"]) == (
        game["AwayTeamId"],
        game["VisitorTeamScore"],
    )
    assert row["game_date"].isoformat() == game["GameDate"][:10]


def test_blank_text_is_null_and_comments_are_plain(l2m: pl.DataFrame) -> None:
    blank = l2m.filter(pl.col("decision_raw").is_null())
    assert blank["game_id"].to_list() == ["0022501218"] and blank["decision"].to_list() == [None]
    assert l2m["comment"].str.contains("'").any()
    assert not l2m["comment"].str.contains("&(apos|amp|quot|#)").any()
    assert not l2m["comment"].str.contains(r"\s$").any()
    noted = l2m.filter(pl.col("l2m_comments").is_not_null())
    assert noted["game_id"].unique().to_list() == ["0022500510"]


def test_only_teams_are_left_without_a_player_id(l2m: pl.DataFrame) -> None:
    for side in ("committing", "disadvantaged"):
        unmatched = l2m.filter(pl.col(side).is_not_null() & pl.col(f"{side}_player_id").is_null())
        assert set(unmatched[side]) <= {
            r[k]
            for gid in ("0022500510", "0022501218", "0052500131")
            for r in _payload("official_nba_l2m", 2026, gid)["game"]
            for k in ("Home_team", "Away_team")
        }


def test_a_name_matches_the_box_score_without_its_accents(l2m: pl.DataFrame) -> None:
    box = pl.read_parquet(BASE / "player_boxscores/parquet/player_boxscores_2026.parquet")
    ids = box.filter(pl.col("family_name") == "Diabaté")["person_id"].unique().to_list()
    rows = l2m.filter(pl.col("committing") == "Moussa Diabate")
    assert not rows.is_empty() and rows["committing_player_id"].unique().to_list() == ids


def test_no_box_score_leaves_the_player_ids_null(tmp_path: Path) -> None:
    out = build_l2m(RAW, 2026, tmp_path)
    assert out.height == build_l2m(RAW, 2026, BASE).height
    assert out["committing_player_id"].null_count() == out.height


def test_an_empty_box_score_of_this_run_falls_back_to_the_committed_one(
    l2m: pl.DataFrame,
) -> None:
    assert build_l2m(RAW, 2026, BASE, pl.DataFrame()).equals(l2m)


def test_a_report_of_another_season_stops_the_build(raw_copy: Path) -> None:
    folder = raw_copy / "official_nba_l2m"
    shutil.copy(folder / "2027" / "0022600433.json", folder / "2026")
    with pytest.raises(ValueError, match="0022600433.json is a game of another season"):
        build_l2m(raw_copy, 2026, BASE)


def test_possession_ids_survive_the_feed_renaming_its_key() -> None:
    out = build_l2m(RAW, 2027, BASE)
    source = _payload("official_nba_l2m", 2027, "0022600433")["l2m"]
    assert "posID" not in source[0]
    assert out["pos_id"].to_list() == [r["posId"] for r in source]


def test_a_report_under_another_games_name_stops_the_build(raw_copy: Path) -> None:
    folder = raw_copy / "official_nba_l2m" / "2026"
    (folder / "0022500510.json").rename(folder / "0022500511.json")
    with pytest.raises(ValueError, match="0022500511.json holds another game"):
        build_l2m(raw_copy, 2026, BASE)


def test_an_unreadable_file_stops_the_build(raw_copy: Path) -> None:
    (raw_copy / "official_nba_l2m" / "2026" / "0022500510.json").write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot read 0022500510"):
        build_l2m(raw_copy, 2026, BASE)


def test_a_postponed_game_has_the_crew_of_the_day_it_was_played(crews: pl.DataFrame) -> None:
    listed = {
        day: [
            r["official1"]
            for r in _payload("official_nba_referee_assignments", 2026, day)["nba"]["Table"]["rows"]
            if r["game_id"] == POSTPONED
        ]
        for day in ("2026-01-08", "2026-01-29")
    }
    assert all(listed.values())  # the league lists it on both days
    rows = crews.filter(pl.col("game_id") == POSTPONED)
    assert rows["game_date"].unique().to_list() == [dt.date(2026, 1, 29)]
    assert rows["official_name"][0] == listed["2026-01-29"][0]


def test_one_crew_per_game_without_preseason(crews: pl.DataFrame) -> None:
    assert not crews.select("game_id", "crew_position").is_duplicated().any()
    assert set(crews["season_type_id"]) == {"2"}
    assert set(crews.group_by("game_id").len()["len"]) <= {3, 4}
    assert crews["season"].unique().to_list() == [2026]


def test_a_file_holding_another_days_games_adds_nothing(raw_copy: Path) -> None:
    """The league's 2019-04-03 file repeats the crews of April 4."""
    folder = raw_copy / "official_nba_referee_assignments" / "2026"
    shutil.copy(folder / "2026-01-29.json", folder / "2026-01-28.json")
    expected = build_referee_assignments(RAW, 2026, BASE)
    assert build_referee_assignments(raw_copy, 2026, BASE).equals(expected)


def test_a_game_of_another_season_stops_the_build(raw_copy: Path) -> None:
    root = raw_copy / "official_nba_referee_assignments"
    (root / "2026").rename(root / "2025")
    with pytest.raises(ValueError, match="games of season 2026"):
        build_referee_assignments(raw_copy, 2025, BASE)


def test_a_season_with_no_captures_is_empty(tmp_path: Path) -> None:
    assert build_l2m(tmp_path, 2026, BASE).schema == polars_schema("l2m")
    assert build_referee_assignments(tmp_path, 2026, BASE).is_empty()


def test_cli_routes_both_and_passes_this_runs_box_scores(monkeypatch) -> None:
    seen = {}
    monkeypatch.setattr(cli, "build_l2m", lambda *a: seen.update(l2m=a))
    monkeypatch.setattr(cli, "build_referee_assignments", lambda *a: seen.update(crews=a))
    box = object()
    cli.build_dataset("root", BY_KEY["l2m"], 2026, _box=box, base=BASE)
    cli.build_dataset("root", BY_KEY["referee_assignments"], 2026, base=BASE)
    assert seen == {"l2m": ("root", 2026, BASE, box), "crews": ("root", 2026, BASE)}


def test_a_url_root_lists_and_reads_the_season(monkeypatch) -> None:
    monkeypatch.setattr(
        official_nba.raw, "list_variants", lambda root, endpoint, season: ["0022600433"]
    )
    monkeypatch.setattr(
        official_nba.raw, "_get_json", lambda url: _payload("official_nba_l2m", 2027, "0022600433")
    )
    assert build_l2m("https://raw.example/json", 2027, BASE).height == 10
