"""The per-game compile cache is keyed on the installed sportsdataverse-py identity.

A game compiled by one sdv-py (version, git commit, ``PIPELINE_VERSION``) must never
be read back under another, and ``--rebuild`` must not read the cache at all.
Offline: every test runs on tmp dirs with synthetic frames.
"""

from __future__ import annotations

import re
from pathlib import Path

import polars as pl
import pytest
from nba_data_build import v3_backfill as vb
from nba_data_build.cache_guard import cache_key, sdv_identity
from nba_data_build.process.datasets import _read_game_cache, write_game_cache
from nba_data_build.process.from_raw import ProcessedGame

A = {"sdv_version": "0.2.0", "sdv_commit": "a" * 40, "pipeline_version": 3}
OTHERS = {
    "commit": {**A, "sdv_commit": "b" * 40},
    "version": {**A, "sdv_version": "0.2.1"},
    "pipeline_version": {**A, "pipeline_version": 4},
    "no_commit": {**A, "sdv_commit": None},
}
GAME = "0022300001"


def _pg(game_id: str = GAME, value: int = 1) -> ProcessedGame:
    df = pl.DataFrame({"game_id": [game_id], "value": [value]})
    return ProcessedGame(game_id=game_id, enriched_pbp=df, possessions=df, lineups=df)


def test_installed_identity_carries_the_locked_commit() -> None:
    ident = sdv_identity()
    assert ident["sdv_version"]
    assert ident["pipeline_version"] >= 3
    # uv sync records the locked git source in direct_url.json
    assert re.fullmatch(r"[0-9a-f]{40}", ident["sdv_commit"] or ""), ident
    assert ident["sdv_commit"] in cache_key()


@pytest.mark.parametrize("field", sorted(OTHERS))
def test_cache_key_changes_with_every_identity_field(field: str) -> None:
    assert cache_key(OTHERS[field]) != cache_key(A)
    assert cache_key(dict(A)) == cache_key(A)


@pytest.mark.parametrize("field", sorted(OTHERS))
def test_cache_written_under_one_identity_is_not_read_under_another(
    tmp_path: Path, field: str
) -> None:
    write_game_cache(tmp_path, 2023, _pg(), identity=A)
    assert _read_game_cache(tmp_path, 2023, GAME, identity=OTHERS[field]) is None


def test_same_identity_hits(tmp_path: Path) -> None:
    write_game_cache(tmp_path, 2023, _pg(value=7), identity=A)
    got = _read_game_cache(tmp_path, 2023, GAME, identity=A)
    assert got is not None and got.possessions["value"].to_list() == [7]


def test_unkeyed_legacy_cache_is_not_read(tmp_path: Path) -> None:
    """The pre-key layout ``{root}/games_{season}/`` (the August 2026 cache) is never read."""
    legacy = tmp_path / "games_2023"
    legacy.mkdir()
    for name in ("enriched_pbp", "possessions", "lineups"):
        _pg().possessions.write_parquet(legacy / f"{GAME}_{name}.parquet")
    assert _read_game_cache(tmp_path, 2023, GAME, identity=A) is None


@pytest.fixture
def season(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A two-game season whose compile calls are recorded; no raw store needed."""
    games = ["0020500001", "0020500002"]
    calls: list[str] = []

    def fake_process_game(raw_root, gid):  # noqa: ANN001 - test double
        calls.append(gid)
        return _pg(gid)

    monkeypatch.setattr(
        vb, "season_schedule", lambda raw_root, season_end: pl.DataFrame({"game_id": games})
    )
    monkeypatch.setattr(vb, "resolve_raw_path", lambda raw_root, endpoint, gid: Path(gid))
    monkeypatch.setattr(vb, "process_game", fake_process_game)
    monkeypatch.setattr(vb, "with_possession_flags", lambda poss, pbp: poss)
    return calls


def _build(tmp_path: Path, staging: str, identity: dict, *, rebuild: bool = False) -> dict:
    return vb.build_season(
        tmp_path / "raw",
        2006,
        tmp_path / staging,
        tmp_path / "cache",
        rebuild=rebuild,
        identity=identity,
    )


def test_backfill_same_identity_hits(tmp_path: Path, season: list[str]) -> None:
    first = _build(tmp_path, "s1", A)
    assert (first["cache_hits"], first["cache_misses"], len(season)) == (0, 2, 2)
    again = _build(tmp_path, "s2", A)  # fresh staging, warm cache
    assert (again["cache_hits"], again["cache_misses"], len(season)) == (2, 0, 2)
    assert again["cache_key"] == cache_key(A)


def test_backfill_other_identity_misses(tmp_path: Path, season: list[str]) -> None:
    _build(tmp_path, "s1", A)
    other = _build(tmp_path, "s2", OTHERS["commit"])
    assert (other["cache_hits"], other["cache_misses"], len(season)) == (0, 2, 4)


def test_rebuild_ignores_a_valid_cache(tmp_path: Path, season: list[str]) -> None:
    _build(tmp_path, "s1", A)
    rebuilt = _build(tmp_path, "s1", A, rebuild=True)
    assert rebuilt["status"] == "built"
    assert (rebuilt["cache_hits"], rebuilt["cache_misses"], len(season)) == (0, 2, 4)


def test_staged_season_is_skipped_only_under_its_own_identity(
    tmp_path: Path, season: list[str]
) -> None:
    _build(tmp_path, "s1", A)
    assert _build(tmp_path, "s1", A)["status"] == "skipped"
    # staged by another sdv-py: rebuilt (and its per-game cache is a miss too)
    other = _build(tmp_path, "s1", OTHERS["version"])
    assert other["status"] == "built" and other["cache_misses"] == 2
    assert vb.read_summary(tmp_path / "s1", 2006)["cache_key"] == cache_key(OTHERS["version"])
