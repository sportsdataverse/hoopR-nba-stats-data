"""`nba_stats_shooting`: shot locations, tracked shots and shot defense by season.

The fixture is the real 2022-23 regular season, cut to three players and three teams
(`tests/fixtures/shooting/README.md`), so the arithmetic checks run on real rows.
"""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest
import yaml
from nba_data_build import shooting_cli as cli

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).parent / "fixtures" / "shooting" / "regular_season_2023.json"
BRIDGES = 1628969
ZONES = (
    "restricted_area",
    "in_the_paint_non_ra",
    "mid_range",
    "left_corner_3",
    "right_corner_3",
    "above_the_break_3",
    "backcourt",
)


@pytest.fixture
def raw(tmp_path: Path) -> Path:
    """The fixture laid out as the raw store has it."""
    root = tmp_path / "raw"
    for name, payload in json.loads(FIXTURE.read_text(encoding="utf-8")).items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
    return root


def _edit(path: Path, change) -> None:
    payload = json.loads(path.read_text(encoding="utf-8"))
    change(payload)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _empty(path: Path) -> None:
    def change(payload):
        sets = payload["resultSets"]
        (sets if isinstance(sets, dict) else sets[0])["rowSet"] = []

    _edit(path, change)


def _totals(frame: pl.DataFrame) -> pl.DataFrame:
    return frame.filter(pl.col("per_mode") == "totals")


def test_every_table_is_written_once_with_every_slice(raw, tmp_path):
    written, refused = cli.build([2023], tmp_path / "out", raw=raw)
    assert refused == []
    tag = tmp_path / "out" / cli._TAG
    assert {p.name for p in tag.iterdir()} == {f"{t}_2023.parquet" for t in cli.TABLES}
    for name, table in cli.TABLES.items():
        frame = pl.read_parquet(tag / f"{name}_2023.parquet")
        assert written[f"{cli._TAG}/{name}"] == frame.height
        labels = ["season", "season_type", "per_mode"]
        labels += ["defense_category"] if "defense_category" in frame.columns else []
        slices = frame.select(labels).unique()
        assert slices.height == 2 * len(table.middles)
        assert set(slices["season"]) == {2023}


def test_column_names_are_plain_and_types_are_fixed(raw):
    for name in cli.TABLES:
        frame = cli.compile_table(raw, name, 2023)
        assert all(c.replace("_", "").isalnum() and c.isascii() for c in frame.columns), name
        for column, dtype in frame.schema.items():
            want = (
                pl.Int64 if column in cli._INT else pl.String if column in cli._TEXT else pl.Float64
            )
            assert dtype == want, (name, column)


@pytest.mark.parametrize("name", ["player_shot_locations", "team_shot_locations"])
def test_corner_three_is_the_two_corners(raw, name):
    frame = _totals(cli.compile_table(raw, name, 2023))
    for stat in ("fgm", "fga"):
        both = frame[f"left_corner_3_{stat}"] + frame[f"right_corner_3_{stat}"]
        assert frame[f"corner_3_{stat}"].to_list() == both.to_list()


def test_the_two_shot_sources_agree_on_team_attempts(raw):
    """Zones (every shot) against tracked shots, a few of which are missing."""
    zones = _totals(cli.compile_table(raw, "team_shot_locations", 2023)).select(
        "team_id", zones=pl.sum_horizontal(f"{z}_fga" for z in ZONES)
    )
    tracked = _totals(cli.compile_table(raw, "team_shots", 2023)).select("team_id", "fga")
    both = zones.join(tracked, on="team_id")
    assert both.height == 3
    ratio = (both["fga"] / both["zones"]).to_list()
    assert all(0.99 < r <= 1 for r in ratio), ratio


@pytest.mark.parametrize("name", ["player_shots", "team_shots", "opp_shots"])
def test_twos_and_threes_make_the_total(raw, name):
    frame = _totals(cli.compile_table(raw, name, 2023))
    for made_or_att in ("m", "a"):
        total = frame[f"fg2_{made_or_att}"] + frame[f"fg3_{made_or_att}"]
        assert frame[f"fg{made_or_att}"].to_list() == total.to_list()


@pytest.mark.parametrize("name", ["player_shot_defense", "team_shot_defense"])
def test_each_category_lands_in_the_shared_columns(raw, name):
    """The source renames the same five columns per category; a crossed map breaks this."""
    frame = _totals(cli.compile_table(raw, name, 2023))
    pct = pl.col("d_fgm") / pl.col("d_fga")
    gap = frame.select(
        pct=(pct - pl.col("d_fg_pct")).abs().max(),
        diff=(pl.col("d_fg_pct") - pl.col("normal_fg_pct") - pl.col("pct_plusminus")).abs().max(),
    ).row(0)
    assert max(gap) < 0.0011  # three-decimal rounding in the source
    attempts = (
        frame.group_by("defense_category").agg(pl.col("d_fga").sum()).to_dict(as_series=False)
    )
    by = dict(zip(attempts["defense_category"], attempts["d_fga"], strict=True))
    assert by["2-pointers"] + by["3-pointers"] == by["overall"]
    assert by["less-than-6ft"] < by["less-than-10ft"] < by["overall"]


def test_a_traded_player_keeps_both_shot_defense_rows(raw):
    frame = _totals(cli.compile_table(raw, "player_shot_defense", 2023)).filter(
        (pl.col("player_id") == BRIDGES) & (pl.col("defense_category") == "overall")
    )
    assert sorted(frame["gp"]) == [26, 56]
    assert set(frame["player_last_team_abbreviation"]) == {"BKN"}


def test_a_missing_slice_refuses_the_table_and_only_that_table(raw, tmp_path):
    (raw / "leaguedashptdefend/2023/regular-season_3-pointers_totals.json").unlink()
    with pytest.raises(cli.IncompleteSeasonError, match="3-pointers_totals"):
        cli.compile_table(raw, "player_shot_defense", 2023)
    written, refused = cli.build([2023], tmp_path / "out", raw=raw)
    assert refused == ["player_shot_defense_2023"]
    assert len(written) == len(cli.TABLES) - 1


def test_a_playoffs_half_empty_refuses_the_table(raw):
    folder = raw / "leaguedashteamptshot/2023"
    for mode in ("pergame", "totals"):
        text = (folder / f"regular-season_{mode}.json").read_text(encoding="utf-8")
        (folder / f"playoffs_{mode}.json").write_text(
            text.replace("Regular Season", "Playoffs"), encoding="utf-8"
        )
    assert set(cli.compile_table(raw, "team_shots", 2023)["season_type"]) == {
        "regular-season",
        "playoffs",
    }
    _empty(folder / "playoffs_totals.json")
    with pytest.raises(cli.IncompleteSeasonError):
        cli.compile_table(raw, "team_shots", 2023)


@pytest.mark.parametrize(
    ("stem", "parameter", "value"),
    [
        ("leaguedashptdefend/2023/regular-season_overall_totals", "DefenseCategory", "3 Pointers"),
        ("leaguedashplayershotlocations/2023/regular-season_base_totals", "PerMode", "PerGame"),
        ("leaguedashteamshotlocations/2023/regular-season_base_totals", "MeasureType", "Opponent"),
        ("leaguedashplayerptshot/2023/regular-season_totals", "Season", "2021-22"),
        ("leaguedashteamptshot/2023/regular-season_totals", "SeasonType", "Playoffs"),
    ],
)
def test_a_payload_that_contradicts_its_file_name_is_refused(raw, tmp_path, stem, parameter, value):
    path = raw / f"{stem}.json"
    assert parameter in json.loads(path.read_text(encoding="utf-8"))["parameters"]
    _edit(path, lambda payload: payload["parameters"].update({parameter: value}))
    _, refused = cli.build([2023], tmp_path / "out", raw=raw)
    assert len(refused) == 1


def test_no_asset_for_a_season_without_rows_and_nothing_published(raw, tmp_path, monkeypatch):
    for path in raw.rglob("*.json"):
        _empty(path)
    monkeypatch.setattr(cli, "upload_artifacts", lambda *a, **k: pytest.fail("published"))
    stale = tmp_path / "out" / cli._TAG / "team_shots_2023.parquet"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"old")
    argv = ["--seasons", "2023", "--out", str(tmp_path / "out"), "--raw-root", str(raw)]
    assert cli.main([*argv, "--publish"]) == 0
    assert not stale.exists()


def test_a_refused_table_turns_the_run_red_after_publishing_the_rest(raw, tmp_path, monkeypatch):
    (raw / "leaguedashteamptshot/2023/regular-season_totals.json").unlink()
    calls = []

    def fake(out, tag, repo, *, seasons, notes, dry_run):
        names = sorted(p.name for p in out.iterdir())
        calls.append((tag, names, dry_run))
        return {"failed": [], "files": names, "skipped": [], "uploaded": len(names)}

    monkeypatch.setattr(cli, "upload_artifacts", fake)
    argv = ["--seasons", "2023", "--out", str(tmp_path / "out"), "--raw-root", str(raw)]
    assert cli.main([*argv, "--publish"]) == 1
    ((tag, names, dry_run),) = calls
    assert (tag, dry_run) == ("nba_stats_shooting", False)
    assert "team_shots_2023.parquet" not in names
    assert len(names) == len(cli.TABLES) - 1


def test_the_whole_history_fits_in_one_release():
    """GitHub allows 1,000 assets per release; that is why slices are stacked."""
    count = sum(cli.LAST_SEASON - t.first_season + 1 for t in cli.TABLES.values())
    assert count == 194


def test_the_workflow_reads_every_endpoint_and_is_dry_by_hand():
    doc = yaml.safe_load((ROOT / ".github/workflows/nba_shooting.yml").read_text(encoding="utf-8"))
    on = doc[True]  # yaml reads the key `on` as True
    assert on["repository_dispatch"]["types"] == ["nba_raw_refreshed"]
    assert on["workflow_dispatch"]["inputs"]["dry_run"]["default"] is True
    steps = {s.get("name"): s.get("run", "") for s in doc["jobs"]["shooting"]["steps"]}
    fetch = steps["Fetch the captures"]
    listed = fetch.split("for endpoint in", 1)[1].split("; do", 1)[0].replace("\\", " ").split()
    assert sorted(listed) == sorted({t.endpoint for t in cli.TABLES.values()})
    build = steps["Build + publish nba_stats_shooting"]
    assert 'if [ "$DRY_RUN" = "false" ]; then MODE=--publish; else MODE=--dry-run; fi' in build
