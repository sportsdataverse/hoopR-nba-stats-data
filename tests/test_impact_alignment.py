"""Verify fit alignment on real release captures, never fabricated lineups."""

import hashlib
import json
import os
from pathlib import Path

import polars as pl
import pytest
from nba_model_publish import alignment as A
from sportsdataverse.nba.nba_player_factor_rapm import nba_factor_rapm_rows

FIX = Path(__file__).parent / "fixtures" / "team_strength"
ROOT = Path(__file__).parents[1] / "nba_stats"


def test_capture_reader_refuses_a_replaced_asset(monkeypatch):
    raw = (FIX / "possessions/parquet/nba_possessions_2025.parquet").read_bytes()
    monkeypatch.setattr(A, "release_bytes", lambda *a: raw)
    digests = {}
    read = A.capture_reader(digests)
    rows = read("offline", "test", "nba_possessions_2025")
    assert rows.height == 23915
    assert digests["nba_possessions_2025"] == hashlib.sha256(raw).hexdigest()
    digests["nba_possessions_2025"] = "changed"
    with pytest.raises(ValueError, match="changed during fitting"):
        read("offline", "test", "nba_possessions_2025")


def test_components_sum_on_120_captured_games():
    p = pl.read_parquet(FIX / "possessions/parquet/nba_possessions_2025.parquet")
    s = pl.read_parquet(FIX / "schedules/parquet/nba_schedule_2025.parquet")
    A.check_split(nba_factor_rapm_rows(p, s, "regular-season"))


@pytest.mark.archive
@pytest.mark.parametrize("year,players", [(2025, 569), (2026, 582)])
def test_retained_release_matches(tmp_path, monkeypatch, year, players):
    p = ROOT / f"possessions/parquet/nba_possessions_{year}.parquet"
    s = ROOT / f"schedules/parquet/nba_schedule_{year}.parquet"
    i = ROOT / f"player_impact/parquet/nba_player_impact_{year}.parquet"
    (tmp_path / i.name).write_bytes(i.read_bytes())
    moved = i.with_name(f"nba_player_impact_shifts_{year}.parquet")
    if moved.is_file():  # a centered season is read with its shifts file
        (tmp_path / moved.name).write_bytes(moved.read_bytes())
    card = tmp_path / A.CARD_NAME
    card.write_text(json.dumps({"seasons": [{"season": year}]}))
    files = {p.stem: p, s.stem: s}
    monkeypatch.setattr(A, "release_bytes", lambda repo, tag, name: files[name].read_bytes())
    with pytest.raises(ValueError, match="changed before publication"):
        A.stamp(tmp_path, [year], "offline", "auto", {})
    # The 2026-12-22 impact rebuild updated only one side of the retained 2025
    # snapshot. First require the precise known stale pair to fail, then replay
    # the matching retained card input from c7fe6bef. New pairs always face
    # the unchanged positive gate below.
    if (
        year == 2025
        and hashlib.sha256(p.read_bytes()).hexdigest()
        == "5cd2b86dee609e2a6b436605be53a275c9da30582285b6080813fb3f4ba7eec5"
        and hashlib.sha256(i.read_bytes()).hexdigest()
        == "6317256f5c8d71be528d241cca13ee8bd1cefd517887847c33dd6f6633e86e8a"
    ):
        with pytest.raises(ValueError, match=r"release RAPM mismatch: .*'delta': \[-60, -60\]"):
            A.stamp(tmp_path, [year], "offline", "auto", None)
        i = Path(__file__).parent / "fixtures" / "impact_replay" / i.name
        assert hashlib.sha256(i.read_bytes()).hexdigest() == (
            "6c2c539c47824cfc42946b512fbad9d055a141e2918d1cf756c477df5fff4cdf"
        )
        (tmp_path / i.name).write_bytes(i.read_bytes())
    # These retained files came from a separate compile. Aggregate parity
    # suffices only for that path, never for a fit claiming the same bytes.
    A.stamp(tmp_path, [year], "offline", "auto", None)
    entry = json.loads(card.read_text())["seasons"][0]["alignment"]
    assert entry["sha256"] == {
        f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in (p, s, i)
    }
    assert entry["parity"]["passes"]
    assert entry["parity"]["players"] == players
    assert len(entry["game_ids"]) == 1230
    if entry["parity"]["differing_counts"]:
        with pytest.raises(ValueError, match="per-player possession counts"):
            A.stamp(
                tmp_path,
                [year],
                "offline",
                "auto",
                {p.stem: hashlib.sha256(p.read_bytes()).hexdigest()},
            )


@pytest.mark.archive
@pytest.mark.parametrize("year,players", [(2025, 569), (2026, 582), (2027, None)])
def test_release_snapshot_replay(tmp_path, year, players):
    """Use independent release digests and strictly check every player count."""
    from nba_model_publish.rehearse import stage

    directory = os.environ.get("NBA_IMPACT_SNAPSHOT")
    if not directory:
        pytest.skip("provide NBA_IMPACT_SNAPSHOT for the complete release replay")
    root = Path(directory)
    digests = json.loads((root / "digests.json").read_bytes())
    result = stage(root, tmp_path / "replay", year, digests)
    assert result["parity"]["passes"]
    assert result["parity"]["differing_counts"] == 0
    if players is not None:
        assert result["parity"]["players"] == players
        assert len(result["game_ids"]) == 1230
