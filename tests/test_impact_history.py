"""The retained parquet tree exercises the historical report without network access."""

from pathlib import Path
from shutil import copyfile

import polars as pl
import pytest
from nba_model_publish.history_audit import audit_year
from sportsdataverse.nba.nba_player_factor_rapm import nba_factor_rapm_rows
from sportsdataverse.nba.nba_rapm import nba_rapm

ROOT = Path(__file__).parents[1] / "nba_stats"


@pytest.mark.archive
def test_history_diagnostic_distinguishes_count_and_rating_gaps(tmp_path):
    # The ratings are fitted here from the same 2022 files, then changed. A saved ratings
    # file fails this test whenever the possessions are republished.
    for group, stem in (
        ("schedules", "schedule"),
        ("possessions", "possessions"),
    ):
        source = ROOT / group / "parquet" / f"nba_{stem}_2022.parquet"
        copyfile(source, tmp_path / source.name)
    possessions = pl.read_parquet(tmp_path / "nba_possessions_2022.parquet")
    schedule = pl.read_parquet(tmp_path / "nba_schedule_2022.parquet")
    fitted = nba_rapm(nba_factor_rapm_rows(possessions, schedule, "regular-season")).with_columns(
        pl.lit(2022).cast(schedule.schema["season"]).alias("season"),
        pl.lit("Regular Season").alias("season_type"),
    )

    def audit(**changes: pl.Expr) -> dict:
        fitted.with_columns(**changes).write_parquet(tmp_path / "nba_player_impact_2022.parquet")
        report = audit_year(tmp_path, ROOT / "possessions" / "parquet", 2022)
        assert report["changed_complete_counts"] == []
        assert report["release"] == report["retained"]
        assert report["retained"]["delta"] == [0, 0]
        return report["retained"]

    row = pl.int_range(pl.len())
    untouched = audit()
    assert untouched["passes"] and untouched["differing_counts"] == 0
    # one possession moved between two players: the totals still match
    moved = pl.when(row == 0).then(1).when(row == 1).then(-1).otherwise(0)
    counts = audit(off_poss=pl.col("off_poss") + moved)
    assert counts["differing_counts"] == 2 and counts["max_gap"] == untouched["max_gap"]
    rating = audit(d_rapm=pl.col("d_rapm") + pl.when(row == 0).then(0.2).otherwise(0.0))
    assert rating["differing_counts"] == 0 and rating["max_gap"][1] > 0.1
    # the pass rule reads the totals and the ratings, not each player's count
    assert counts["passes"] and not rating["passes"]


def test_existing_report_fails_before_reading_inputs(tmp_path, monkeypatch):
    import sys

    from nba_model_publish.history_audit import main

    report = tmp_path / "audit.json"
    report.write_text("original")
    monkeypatch.setattr(sys, "argv", ["audit", "absent1", "absent2", str(report)])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert report.read_text() == "original"
