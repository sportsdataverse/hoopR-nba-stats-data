"""Inside the Game datasets (stages 21-26) built from real 2025-26 payloads.

The fixtures under ``fixtures/inside_the_game/raw`` are stats.nba.com answers laid out
the way the raw store files them (see that directory's README).
"""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest
from nba_data_build.models import check_frame, polars_schema
from nba_data_build.reshape import cli
from nba_data_build.reshape.datasets import BY_KEY, INSIDE_THE_GAME
from nba_data_build.reshape.inside_the_game import RENAMES, build_inside_the_game, snake

RAW = Path(__file__).parent / "fixtures" / "inside_the_game" / "raw"

#: (season_type -> rows) per dataset, read off the 2025-26 payloads.
ROWS = {
    "shot_quality": {"regular-season": 125, "playoffs": 71},
    "gravity": {"regular-season": 234, "playoffs": 155},
    "leverage": {"regular-season": 234, "playoffs": 155},
    "zone_defense": {"regular-season": 60, "playoffs": 32},
    "handle_scores": {"regular-season": 5, "playoffs": 5},  # trimmed fixture
    "dunk_scores": {"regular-season": 5, "playoffs": 5},  # trimmed fixture
}


def _build(key: str, season: int = 2026) -> pl.DataFrame:
    return build_inside_the_game(RAW, BY_KEY[key], season)


@pytest.mark.parametrize("key", INSIDE_THE_GAME)
def test_builds_to_the_declared_schema(key):
    df = _build(key)
    assert check_frame(key, df) == []
    # every upstream column is declared: nothing rides along undocumented
    assert df.columns == list(polars_schema(key))
    assert df["season"].unique().to_list() == [2026]
    counts = dict(df.group_by("season_type").len().iter_rows())
    assert counts == ROWS[key]


@pytest.mark.parametrize("key", INSIDE_THE_GAME)
def test_ids_are_int64_and_never_null(key):
    df = _build(key)
    for col in ("player_id", "team_id"):
        if col in df.columns:
            assert df.schema[col] == pl.Int64
            assert df[col].null_count() == 0


@pytest.mark.parametrize("key", INSIDE_THE_GAME)
def test_uncaptured_season_is_empty_with_the_schema(key):
    df = _build(key, 2027)
    assert df.is_empty() and df.schema == polars_schema(key)


def test_zone_defense_keeps_type_per_team():
    df = _build("zone_defense")
    per = df.group_by("season_type", "type").agg(pl.col("team_id").n_unique().alias("n"), pl.len())
    assert sorted(per.select("season_type", "type", "n", "len").rows()) == [
        ("playoffs", "defense", 16, 16),
        ("playoffs", "offense", 16, 16),
        ("regular-season", "defense", 30, 30),
        ("regular-season", "offense", 30, 30),
    ]


def test_handle_scores_flatten_video_and_type_the_game():
    df = _build("handle_scores")
    assert "video_data" not in df.columns
    assert df["video_guid"].null_count() == 0 and df["video_duration"].dtype == pl.Int64
    assert df["game_id"].str.len_chars().unique().to_list() == [10]
    assert df["game_id"].str.starts_with("002").sum() == 5  # regular season
    assert df["game_id"].str.starts_with("004").sum() == 5  # playoffs
    assert df["game_date"].dtype == pl.Date
    for col in ("home_team_id", "away_team_id"):
        assert df.schema[col] == pl.Int64


def test_dunk_scores_null_the_zero_ids():
    df = _build("dunk_scores")
    assert df["game_date"].dtype == pl.Date and df["game_date"].null_count() == 0
    assert (df["passer_id"] == 0).sum() == 0 and (df["shooter_id"] == 0).sum() == 0
    # in this sample every dunk is unassisted; one is a tip-in
    assert df["passer_id"].null_count() == df.height
    # the names that go with a nulled id are nulled too, not left as ""
    for side in ("passer", "shooter"):
        for col in (f"{side}_name", f"{side}_first_name", f"{side}_last_name"):
            assert df[col].is_null().to_list() == df[f"{side}_id"].is_null().to_list()
    assert df["shooter_id"].null_count() < df.height  # one tip-in keeps its shooter


def test_dunk_passer_survives_when_present(tmp_path):
    d = tmp_path / "dunkscoreleaders" / "2026"
    d.mkdir(parents=True)
    row = json.loads((RAW / "dunkscoreleaders" / "2026" / "playoffs.json").read_text())
    row["dunks"] = [{**row["dunks"][0], "passerId": 1628983, "alleyOop": True}]
    (d / "playoffs.json").write_text(json.dumps(row))
    df = build_inside_the_game(tmp_path, BY_KEY["dunk_scores"], 2026)
    assert df["passer_id"].to_list() == [1628983] and df["shooter_id"].to_list() == [None]


def test_new_upstream_column_is_kept_not_dropped(tmp_path):
    d = tmp_path / "gravityleaders" / "2026"
    d.mkdir(parents=True)
    payload = json.loads((RAW / "gravityleaders" / "2026" / "playoffs.json").read_text())
    payload["leaders"] = [{**r, "NEWMETRIC": 1.5} for r in payload["leaders"][:2]]
    (d / "playoffs.json").write_text(json.dumps(payload))
    df = build_inside_the_game(tmp_path, BY_KEY["gravity"], 2026)
    assert df.columns[-1] == "newmetric" and check_frame("gravity", df) == []


def test_snake_names():
    sq = {
        "AVGSHOTQUALITY3PT_RANK": "avg_shot_quality_3pt_rank",
        "FG3PCTABOVEEXPECTED": "fg3_pct_above_expected",
    }
    for up, want in sq.items():
        assert snake(up, RENAMES["shot_quality"]) == want
    assert snake("AVGOFFBALLINTERIORGRAVITYSCORE", {}) == "avgoffballinteriorgravityscore"
    assert snake("dunk360", None) == "dunk360" and snake("defensiveContestSubscore", None) == (
        "defensive_contest_subscore"
    )


def test_cli_writes_every_format_and_respects_floors(tmp_path, capsys):
    rc = cli.main(
        [
            "--root",
            str(RAW),
            "--seasons",
            "2025",
            "2026",
            "--out",
            str(tmp_path),
            "--datasets",
            *INSIDE_THE_GAME,
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "skip shot_quality 2025: below season_floor 2026" in out
    assert "skip dunk_scores 2025: no rows" in out
    for key in INSIDE_THE_GAME:
        tag = BY_KEY[key].release_tag
        assert tag == f"nba_stats_{key}"
        for ext in ("parquet", "rds", "csv"):
            assert (tmp_path / tag / f"{key}_2026.{ext}").exists()
    back = pl.read_parquet(tmp_path / "nba_stats_handle_scores" / "handle_scores_2026.parquet")
    assert back["game_id"].dtype == pl.Utf8 and back["player_id"].dtype == pl.Int64


def _one(tmp_path: Path, endpoint: str, stem: str, edit) -> Path:
    """A one-payload store under ``tmp_path`` from a real fixture, rows edited."""
    src = next((RAW / endpoint / "2026").glob("*.json"))
    payload = json.loads(src.read_text())
    rows_key = next(k for k, v in payload.items() if isinstance(v, list))
    payload[rows_key] = [edit(dict(r)) for r in payload[rows_key][:2]]
    d = tmp_path / endpoint / "2026"
    d.mkdir(parents=True)
    (d / f"{stem}.json").write_text(json.dumps(payload))
    return tmp_path


def test_integer_game_id_is_zero_padded(tmp_path):
    root = _one(tmp_path, "handlescore", "regular-season", lambda r: {**r, "GAME_ID": 22500001})
    df = build_inside_the_game(root, BY_KEY["handle_scores"], 2026)
    assert df["game_id"].to_list() == ["0022500001", "0022500001"]


def test_renamed_upstream_id_raises(tmp_path):
    def drop(r):
        r.pop("PLAYERID")
        return r

    root = _one(tmp_path, "gravityleaders", "regular-season", drop)
    with pytest.raises(ValueError, match="player_id is missing or all null"):
        build_inside_the_game(root, BY_KEY["gravity"], 2026)


def test_fractional_int_column_raises(tmp_path):
    root = _one(tmp_path, "handlescore", "playoffs", lambda r: {**r, "DRIBBLES": 7.5})
    with pytest.raises(ValueError, match="dribbles has fractional values"):
        build_inside_the_game(root, BY_KEY["handle_scores"], 2026)


def test_whole_floats_cast_cleanly(tmp_path):
    root = _one(tmp_path, "handlescore", "playoffs", lambda r: {**r, "DRIBBLES": 7.0})
    df = build_inside_the_game(root, BY_KEY["handle_scores"], 2026)
    assert df["dribbles"].dtype == pl.Int64 and df["dribbles"].to_list() == [7, 7]


def test_null_game_date_is_tolerated(tmp_path):
    root = _one(tmp_path, "dunkscoreleaders", "playoffs", lambda r: {**r, "gameDate": None})
    df = build_inside_the_game(root, BY_KEY["dunk_scores"], 2026)
    assert df["game_date"].dtype == pl.Date and df["game_date"].null_count() == 2


@pytest.mark.parametrize(
    ("endpoint", "stem", "key"),
    [
        ("gravityleaders", "regular-season_totals", "gravity"),
        ("gravityleaders", "preseason", "gravity"),
        ("zonedefenseteamleaders", "regular-season", "zone_defense"),
        ("zonedefenseteamleaders", "playoffs_man", "zone_defense"),
    ],
)
def test_unexpected_capture_variant_raises(tmp_path, endpoint, stem, key):
    root = _one(tmp_path, endpoint, stem, lambda r: r)
    with pytest.raises(ValueError, match="unexpected capture variant"):
        build_inside_the_game(root, BY_KEY[key], 2026)


def test_float_game_id_is_not_stringified_as_a_float(tmp_path):
    root = _one(tmp_path, "handlescore", "regular-season", lambda r: {**r, "GAME_ID": 22500001.0})
    df = build_inside_the_game(root, BY_KEY["handle_scores"], 2026)
    assert df["game_id"].to_list() == ["0022500001", "0022500001"]


def test_all_null_new_column_is_typed_string(tmp_path):
    root = _one(tmp_path, "gravityleaders", "playoffs", lambda r: {**r, "NEWTHING": None})
    df = build_inside_the_game(root, BY_KEY["gravity"], 2026)
    assert df.schema["newthing"] == pl.String


def test_variant_name_is_checked_before_an_empty_capture_is_skipped(tmp_path):
    root = _one(tmp_path, "gravityleaders", "regular-season", lambda r: r)
    (root / "gravityleaders" / "2026" / "preseason.json").write_text('{"leaders": []}')
    with pytest.raises(ValueError, match="preseason.json: unexpected capture variant"):
        build_inside_the_game(root, BY_KEY["gravity"], 2026)


@pytest.mark.parametrize("body", ["{not json", '{"message": "An error has occurred."}'])
def test_unreadable_variant_raises_instead_of_dropping_its_rows(tmp_path, body):
    root = _one(tmp_path, "gravityleaders", "regular-season", lambda r: r)
    (root / "gravityleaders" / "2026" / "playoffs.json").write_text(body)
    with pytest.raises(ValueError, match="playoffs.json: no 'leaders' list"):
        build_inside_the_game(root, BY_KEY["gravity"], 2026)


def test_explicit_empty_variant_is_skipped(tmp_path):
    root = _one(tmp_path, "gravityleaders", "playoffs", lambda r: r)
    (root / "gravityleaders" / "2026" / "regular-season.json").write_text('{"leaders": []}')
    df = build_inside_the_game(root, BY_KEY["gravity"], 2026)
    assert df["season_type"].unique().to_list() == ["playoffs"]


def test_one_variant_losing_its_id_raises_even_when_another_has_it(tmp_path):
    def drop(r):
        r.pop("PLAYERID")
        return r

    root = _one(tmp_path, "gravityleaders", "playoffs", drop)
    src = RAW / "gravityleaders" / "2026" / "regular-season.json"
    (root / "gravityleaders" / "2026" / "regular-season.json").write_text(src.read_text())
    with pytest.raises(ValueError, match="playoffs.json: player_id is missing or all null"):
        build_inside_the_game(root, BY_KEY["gravity"], 2026)
