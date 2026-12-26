"""The fingerprint that ties a publish to the reviewed test build, on real published rows."""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest
import yaml
from nba_data_build.v3_backfill import FAMILIES, season_paths
from nba_data_build.v3_fingerprint import main, table_fingerprint

ROOT = Path(__file__).resolve().parents[1]
LINEUPS = ROOT / "tests/fixtures/game_stints/lineups.parquet"


@pytest.fixture()
def lineups() -> pl.DataFrame:
    return pl.read_parquet(LINEUPS)


def test_ignores_row_and_column_order_only(lineups: pl.DataFrame):
    base = table_fingerprint(lineups)
    assert table_fingerprint(lineups.reverse().select(reversed(lineups.columns))) == base
    assert base.startswith(f"{lineups.height}:")


def test_one_changed_cell_type_or_missing_value_shows(lineups: pl.DataFrame):
    base = table_fingerprint(lineups)
    col = "home_player_5"
    first = pl.int_range(pl.len()) == 0
    for changed in (
        lineups.with_columns(pl.when(first).then(1).otherwise(pl.col(col)).alias(col)),
        lineups.with_columns(pl.when(first).then(None).otherwise(pl.col(col)).alias(col)),
        lineups.with_columns(pl.col(col).cast(pl.String)),
        lineups.head(-1),
    ):
        assert table_fingerprint(changed) != base
    text = lineups.select(x=pl.lit(""))
    assert table_fingerprint(text) != table_fingerprint(
        text.with_columns(x=pl.lit(None, pl.String))
    )


def test_publish_check_fails_on_another_build_or_an_unreviewed_season(
    tmp_path: Path, lineups: pl.DataFrame
):
    for path in season_paths(tmp_path, 2015).values():
        lineups.write_parquet(path)
    record = tmp_path / "expected.json"
    args = ["-s", "2015", "-e", "2015", "--staging", str(tmp_path)]
    assert main([*args, "--write", str(record)]) == 0
    assert main([*args, "--expect", str(record)]) == 0
    assert set(json.loads(record.read_text())["seasons"]["2015"]) == set(FAMILIES)

    lineups.head(-1).write_parquet(season_paths(tmp_path, 2015)["possessions"])
    assert main([*args, "--expect", str(record)]) == 1
    before = record.read_text()
    with pytest.raises(SystemExit):
        main(["-s", "2016", "-e", "2015", "--staging", str(tmp_path), "--write", str(record)])
    assert record.read_text() == before
    record.write_text('{"seasons": {}}')
    assert main([*args, "--expect", str(record)]) == 1


def test_workflow_plans_by_default_and_uploads_only_a_matching_build():
    wf = yaml.safe_load((ROOT / ".github/workflows/nba_v3_rebuild.yml").read_text())
    trigger = wf[True]  # YAML 1.1 reads `on` as True
    assert set(trigger) == {"workflow_dispatch"}
    assert trigger["workflow_dispatch"]["inputs"]["dry_run"]["default"] is True
    jobs = wf["jobs"]
    assert "refs/heads/main" in jobs["plan"]["steps"][0]["if"]
    assert jobs["publish"]["if"] == "${{ !inputs.dry_run }}"
    assert "build" in jobs["publish"]["needs"] and "publish" in jobs["commit"]["needs"]

    build = json.dumps(jobs["build"])
    assert "--execute" not in build and "SDV_GH_TOKEN" not in build
    assert "--expect ops/v3_rebuild_fingerprints.json" in build
    assert jobs["publish"]["strategy"]["fail-fast"] is False
    names = [s.get("name") for s in jobs["publish"]["steps"]]
    assert names.index("Keep the published files") < names.index("Publish")
    step = jobs["publish"]["steps"][names.index("Publish")]
    assert "SDV_GH_TOKEN" in step["env"]["GH_TOKEN"]
    assert json.dumps(wf).count("SDV_GH_TOKEN") == 1
    publish = step["run"]
    assert publish.index("--expect") < publish.index("--execute")
    assert wf["env"]["FAMILIES"] == "play_by_play,possessions,lineups"


def test_every_finished_season_has_a_reviewed_fingerprint():
    record = json.loads((ROOT / "ops/v3_rebuild_fingerprints.json").read_text())
    assert set(record["seasons"]) == {str(y) for y in range(1997, 2027)}
    assert all(set(v) == set(FAMILIES) for v in record["seasons"].values())
    # the package version of the test build
    assert len(record["sportsdataverse"]) == 40
