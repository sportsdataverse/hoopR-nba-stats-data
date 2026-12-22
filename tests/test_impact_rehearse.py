"""Release rehearsal tests using the captured card and the archived season."""

import hashlib
import json
import shutil
from pathlib import Path

import polars as pl
import pytest
from nba_model_publish.rehearse import CARD_NAME, stage

ROOT = Path(__file__).parents[1] / "nba_stats"


def test_reject_stale_card_before_reading_season(tmp_path):
    capture = Path(__file__).parent / "fixtures" / "impact_replay"
    output = tmp_path / "run"
    with pytest.raises(ValueError, match="stale release digest"):
        stage(capture, output, 2027, {})
    assert not output.exists()


@pytest.mark.archive
def test_stale_then_partial_then_complete_replay(tmp_path):
    source = tmp_path / "input"
    source.mkdir()
    output = tmp_path / "pilot"
    for folder, stem in (
        ("possessions", "possessions"),
        ("schedules", "schedule"),
        ("player_impact", "player_impact"),
    ):
        shutil.copy(ROOT / folder / "parquet" / f"nba_{stem}_2027.parquet", source)
    shutil.copy(ROOT / "player_impact" / CARD_NAME, source)

    def digests():
        return {
            f.name: "sha256:" + hashlib.sha256(f.read_bytes()).hexdigest()
            for f in source.iterdir()
        }

    correct = digests()
    path = source / "nba_possessions_2027.parquet"
    original = path.read_bytes()
    frame = pl.read_parquet(original)
    game = frame.filter(pl.col("game_id").str.starts_with("002"))["game_id"][0]
    frame.filter((pl.col("game_id") != game) | (pl.col("period") != 1)).write_parquet(path)
    with pytest.raises(ValueError, match="stale release digest"):
        stage(source, output, 2027, correct)
    with pytest.raises(ValueError, match="incomplete_games"):
        stage(source, output, 2027, digests())
    assert not output.exists()
    path.write_bytes(original)
    info = stage(source, output, 2027, correct)
    assert info["fit_source"] == "local-replay"
    assert info["parity"]["differing_counts"] == 0
    assert json.loads((output / CARD_NAME).read_bytes())["seasons"][0]["alignment"] == info
    for name, digest in info["sha256"].items():
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == digest
    with pytest.raises(FileExistsError):
        stage(source, output, 2027, correct)
