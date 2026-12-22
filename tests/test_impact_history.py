"""The retained parquet tree exercises the historical report without network access."""

from pathlib import Path
from shutil import copyfile

import pytest
from nba_model_publish.history_audit import audit_year

ROOT = Path(__file__).parents[1] / "nba_stats"


@pytest.mark.archive
def test_history_diagnostic_distinguishes_count_and_rating_gaps(tmp_path):
    # Both paths intentionally use the same captured files. The original 2022
    # impact at 6ff22eab differs on two players despite matching totals.
    # Keep this negative control independent of later impact-only refreshes.
    for group, stem in (
        ("schedules", "schedule"),
        ("possessions", "possessions"),
    ):
        source = ROOT / group / "parquet" / f"nba_{stem}_2022.parquet"
        copyfile(source, tmp_path / source.name)
    impact = Path(__file__).parent / "fixtures/impact_replay/nba_player_impact_2022.parquet"
    copyfile(impact, tmp_path / impact.name)
    report = audit_year(tmp_path, ROOT / "possessions" / "parquet", 2022)
    assert report["changed_complete_counts"] == []
    assert report["release"] == report["retained"]
    fit = report["retained"]
    assert fit["delta"] == [0, 0]
    assert fit["differing_counts"] == 2
    assert fit["max_gap"][1] > 0.1
    assert not fit["passes"]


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
