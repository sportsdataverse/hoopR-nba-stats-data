"""``transactions_cli`` on rows as the three leagues serve them."""

from __future__ import annotations

import json

import polars as pl
import pytest
from nba_data_build import transactions_cli as cli

NBA = {  # the NBA's file: numbers as floats, a time on the date, GroupSort in one word
    "Transaction_Type": "Trade",
    "TRANSACTION_DATE": "2026-12-31T00:00:00",
    "TRANSACTION_DESCRIPTION": "Golden State Warriors received forward Anthony Davis from Washington Wizards.",
    "TEAM_ID": 1610612744.0,
    "TEAM_SLUG": "warriors",
    "PLAYER_ID": 203076.0,
    "PLAYER_SLUG": "anthony-davis",
    "Additional_Sort": 1610612764.0,
    "GroupSort": "Trade 2026022",
}
PICK = NBA | {
    "TRANSACTION_DESCRIPTION": "Washington Wizards received draft consideration  from Golden State Warriors."
}
PICK |= {"TEAM_ID": 1610612764.0, "TEAM_SLUG": "wizards", "PLAYER_ID": 0.0, "PLAYER_SLUG": ""}
PICK |= {"Additional_Sort": 1610612744.0}
GLEAGUE = {
    "TRANSACTION_TYPE": "Waived/Buyout",
    "TRANSACTION_DATE": "2026-12-31",
    "TRANSACTION_DESCRIPTION": "Waivers Cleared",
    "TEAM_ID": 0,
    "TEAM_SLUG": "",
    "PLAYER_ID": 1643939,
    "PLAYER_SLUG": "shammah-scott",
    "ADDITIONAL_SORT": 0,
    "GROUP_SORT": "Waived/Buyout 1160263",
}


def _save(root, league, rows, season=2027):
    path = root / cli.ENDPOINT / str(season) / f"{league}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows))


def test_the_leagues_share_one_schema_and_empty_values_are_null(tmp_path):
    _save(tmp_path, "nba", [PICK, NBA])
    _save(tmp_path, "gleague", [GLEAGUE])
    nba = cli.build_season(tmp_path, 2027, "nba")
    gleague = cli.build_season(tmp_path, 2027, "gleague")
    assert nba.schema == gleague.schema
    assert nba.select("team_id", "other_team_id", "player_id").rows() == [
        (1610612744, 1610612764, 203076),
        (1610612764, 1610612744, None),
    ]
    assert "consideration from" in nba["transaction_description"][1]
    assert gleague.select("team_id", "team_slug", "other_team_id").row(0) == (None, None, None)


def test_a_row_served_twice_stops_the_build(tmp_path):
    _save(tmp_path, "gleague", [GLEAGUE, GLEAGUE])
    with pytest.raises(ValueError, match="same row twice"):
        cli.build_season(tmp_path, 2027, "gleague")


def test_only_a_changed_season_is_uploaded_and_the_tree_follows_the_upload(tmp_path, monkeypatch):
    root, tree = tmp_path / "raw", tmp_path / "tree"
    for league, row in (("nba", NBA), ("gleague", GLEAGUE), ("wnba", GLEAGUE)):
        _save(root, league, [row])
    uploads = []

    def upload(folder, tag, repo, *, seasons, exts, notes, dry_run):
        uploads.append((tag, seasons))
        return {"failed": ["x"] if tag == "nba_stats_transactions" and len(uploads) < 4 else []}

    monkeypatch.setattr(cli, "upload_artifacts", upload)
    run = ["--raw-root", str(root), "--tree", str(tree), "--publish"]
    assert cli.main(run) == 1  # the NBA's upload failed
    assert not (tree / "nba_stats").exists()
    assert cli.main(run) == 0 and uploads[3:] == [("nba_stats_transactions", [2027])]
    assert cli.main(run) == 0 and len(uploads) == 4  # nothing left to do
    assert (
        pl.read_parquet(
            tree / "wnba_stats/transactions/parquet/wnba_transactions_2027.parquet"
        ).height
        == 1
    )
