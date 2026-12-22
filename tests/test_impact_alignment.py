"""Verify fit alignment on real release captures, never fabricated lineups."""

import hashlib
import json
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
    card = tmp_path / A.CARD_NAME
    card.write_text(json.dumps({"seasons": [{"season": year}]}))
    files = {p.stem: p, s.stem: s}
    monkeypatch.setattr(A, "release_bytes", lambda repo, tag, name: files[name].read_bytes())
    with pytest.raises(ValueError, match="changed before publication"):
        A.stamp(tmp_path, [year], "offline", "auto", {})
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
