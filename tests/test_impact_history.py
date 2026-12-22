"""The retained parquet tree exercises the historical report without network access."""

from pathlib import Path
from shutil import copyfile

import pytest
from nba_model_publish.history_audit import audit_year

ROOT = Path(__file__).parents[1] / "nba_stats"


@pytest.mark.archive
def test_history_diagnostic_distinguishes_count_and_rating_gaps(tmp_path):
    # Both paths intentionally use the same captured files. The published
    # 2022 impact differs on two players despite both season totals matching.
    for group, stem in (
        ("schedules", "schedule"),
        ("possessions", "possessions"),
        ("player_impact", "player_impact"),
    ):
        source = ROOT / group / "parquet" / f"nba_{stem}_2022.parquet"
        copyfile(source, tmp_path / source.name)
    report = audit_year(tmp_path, ROOT / "possessions" / "parquet", 2022)
    assert report["changed_complete_counts"] == []
    assert report["release"] == report["retained"]
    fit = report["retained"]
    assert fit["delta"] == [0, 0]
    assert fit["differing_counts"] == 2
    assert fit["max_gap"][1] > 0.1
    assert not fit["passes"]
