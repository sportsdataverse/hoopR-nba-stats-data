"""Optimistic publication checks on captured possessions and schedules."""

import hashlib
import json
from pathlib import Path

import pytest
from nba_model_publish import release_guard as G


def _digest(path):
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def candidate(monkeypatch, tmp_path):
    root = Path(__file__).parent / "fixtures/team_strength"
    p = root / "possessions/parquet/nba_possessions_2025.parquet"
    s = root / "schedules/parquet/nba_schedule_2025.parquet"
    i = "nba_player_impact_2025.parquet"
    assets = {
        "nba_stats_possessions": {p.name: _digest(p)},
        "nba_stats_schedules": {s.name: _digest(s)},
        "nba_player_impact": {},
    }
    hashes = {
        p.name: _digest(p)[7:],
        s.name: _digest(s)[7:],
        i: "6317256f5c8d71be528d241cca13ee8bd1cefd517887847c33dd6f6633e86e8a",
    }
    row = {"season": 2025, "alignment": {"sha256": hashes}}
    (tmp_path / G.CARD_NAME).write_text(json.dumps({"seasons": [row]}))
    (tmp_path / G.SPM_SIDECAR_NAME).write_text("{}")
    monkeypatch.setattr(G, "_release_digests", lambda tag, repo, run: assets[tag].copy())
    guard = G.ReleaseGuard("offline", "nba_player_impact")
    return guard, assets, i, "sha256:" + hashes[i]


def test_refuse_stale_card_or_input(candidate, tmp_path):
    guard, assets, impact, digest = candidate
    assert guard.read(G.CARD_NAME) is None
    guard.check(tmp_path, [2025], phase="data")
    assets["nba_player_impact"][impact] = digest
    guard.check(tmp_path, [2025], phase="sidecars")
    assets["nba_player_impact"][G.CARD_NAME] = "concurrent writer"
    with pytest.raises(ValueError, match="card.json"):
        guard.check(tmp_path, [2025], phase="sidecars")
    for name in G.SIDECARS:
        assets["nba_player_impact"][name] = _digest(tmp_path / name)
    guard.check(tmp_path, [2025], phase="finished")
    assets["nba_stats_schedules"].clear()
    with pytest.raises(ValueError, match="nba_schedule_2025"):
        guard.check(tmp_path, [2025], phase="finished")


def test_refuse_missing_data_after_upload(candidate, tmp_path):
    guard, *_ = candidate
    with pytest.raises(ValueError, match="nba_player_impact_2025"):
        guard.check(tmp_path, [2025], phase="sidecars")
