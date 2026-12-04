"""The per-game compile cache is keyed on the identity of the sportsdataverse-py code that runs.

A game compiled by one sdv-py (version, source, git commit or archive hash,
``PIPELINE_VERSION``) must never be read back under another; ``--rebuild`` must not
read the cache at all; an unpinned sdv-py (local checkout, directory install) must
not reuse anything unless the caller opts in. Offline: tmp dirs, synthetic frames,
fake distributions.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Optional

import polars as pl
import pytest
from nba_data_build import cache_guard as cg
from nba_data_build import v3_backfill as vb
from nba_data_build.cache_guard import (
    cache_key,
    identity_from,
    identity_pinned,
    lock_problem,
    locked_commit,
    sdv_identity,
)
from nba_data_build.process.datasets import _game_cache_paths, _read_game_cache, write_game_cache
from nba_data_build.process.from_raw import ProcessedGame

A: dict[str, Any] = {
    "sdv_version": "0.2.0",
    "sdv_source": "vcs",
    "sdv_commit": "a" * 40,
    "sdv_archive": None,
    "pipeline_version": 3,
}
LOCAL = {**A, "sdv_source": "local", "sdv_commit": None}
OTHERS = {
    "commit": {**A, "sdv_commit": "b" * 40},
    "version": {**A, "sdv_version": "0.2.1"},
    "pipeline_version": {**A, "pipeline_version": 4},
    "archive": {
        **A,
        "sdv_source": "archive",
        "sdv_commit": None,
        "sdv_archive": "sha256=" + "c" * 64,
    },
    "index": {
        **A,
        "sdv_source": "index",
        "sdv_commit": None,
        "sdv_archive": "record-sha256=" + "9" * 64,
    },
    "local": LOCAL,
}
GAME = "0022300001"


def _pg(game_id: str = GAME, value: int = 1) -> ProcessedGame:
    df = pl.DataFrame({"game_id": [game_id], "value": [value]})
    return ProcessedGame(game_id=game_id, enriched_pbp=df, possessions=df, lineups=df)


# -- identity detection ------------------------------------------------------------------


class FakeDist:
    """Just enough of importlib.metadata.Distribution for identity_from."""

    def __init__(
        self,
        root: Path,
        direct_url: Optional[dict] = None,
        *,
        record: Optional[str] = "sportsdataverse/__init__.py,sha256=x,1\n",
        raw_direct_url: Optional[str] = None,
    ):
        self.version = "0.2.0"
        self._root = root
        self._files: dict[str, str] = {}
        if direct_url is not None:
            self._files["direct_url.json"] = json.dumps(direct_url)
        if raw_direct_url is not None:
            self._files["direct_url.json"] = raw_direct_url
        if record is not None:
            self._files["RECORD"] = record

    def read_text(self, name: str) -> Optional[str]:
        return self._files.get(name)

    def locate_file(self, path: str) -> Path:
        return self._root / path


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    return path


def _ident(tmp_path: Path, direct_url: Optional[dict] = None, *, code=None, **kw: Any):
    site = tmp_path / "site-packages"
    own = site / "sportsdataverse" / "__init__.py"
    if not own.exists() and not own.is_symlink():
        _touch(own)
    code = _touch(code) if code is not None else own
    return identity_from(FakeDist(site, direct_url, **kw), str(code), 7)


VCS = {"url": "https://github.com/x/y", "vcs_info": {"vcs": "git", "commit_id": "d" * 40}}


def test_identity_from_vcs_install(tmp_path: Path) -> None:
    ident = _ident(tmp_path, VCS)
    assert (ident["sdv_source"], ident["sdv_commit"]) == ("vcs", "d" * 40)
    assert identity_pinned(ident) and cache_key(ident) == f"sdv-0.2.0-git-{'d' * 40}-pv7"


def test_identity_from_code_outside_the_distribution_is_local(tmp_path: Path) -> None:
    """PYTHONPATH=<sdv-py checkout>: metadata says one thing, the imported code is another."""
    ident = _ident(tmp_path, VCS, code=tmp_path / "checkout" / "sportsdataverse" / "__init__.py")
    assert ident["sdv_source"] == "local" and ident["sdv_commit"] is None
    assert not identity_pinned(ident)


def test_identity_from_egg_info_source_tree_is_local(tmp_path: Path) -> None:
    """A checkout's egg-info: no direct_url.json, no RECORD, code inside its root."""
    assert _ident(tmp_path, None, record=None)["sdv_source"] == "local"


def test_identity_from_a_symlinked_install_is_still_the_distribution(tmp_path: Path) -> None:
    """``uv sync --link-mode symlink``: the installed file is a link into uv's cache."""
    target = _touch(tmp_path / "uv-cache" / "sdv" / "sportsdataverse" / "__init__.py")
    own = tmp_path / "site-packages" / "sportsdataverse" / "__init__.py"
    own.parent.mkdir(parents=True)
    try:
        os.symlink(target, own)
    except OSError as exc:  # pragma: no cover - Windows without symlink rights
        pytest.skip(f"cannot create a symlink here: {exc}")
    ident = _ident(tmp_path, VCS)
    assert (ident["sdv_source"], ident["sdv_commit"]) == ("vcs", "d" * 40)


def test_identity_from_unreadable_direct_url_is_local(tmp_path: Path) -> None:
    """A malformed direct_url.json says nothing about the code; it is not an index wheel."""
    ident = _ident(tmp_path, raw_direct_url="{not json")
    assert ident["sdv_source"] == "local" and not identity_pinned(ident)


def test_identity_from_registry_wheel_is_index_keyed_on_its_record(tmp_path: Path) -> None:
    ident = _ident(tmp_path, None)
    assert ident["sdv_source"] == "index" and identity_pinned(ident)
    assert ident["sdv_archive"].startswith("record-sha256=")
    other = _ident(tmp_path / "b", None, record="sportsdataverse/__init__.py,sha256=y,1\n")
    assert other["sdv_source"] == "index"
    # same version, different files (a --find-links wheel, a rebuilt wheel): another key
    assert cache_key(other) != cache_key(ident)


def test_identity_from_dir_install_is_unpinned(tmp_path: Path) -> None:
    ident = _ident(tmp_path, {"url": "file:///c/sdv-py", "dir_info": {"editable": False}})
    assert ident["sdv_source"] == "dir" and not identity_pinned(ident)


@pytest.mark.parametrize(
    "archive_info",
    [{"hashes": {"sha256": "e" * 64}}, {"hash": "sha256=" + "e" * 64}],
    ids=["hashes", "legacy_hash"],
)
def test_identity_from_archive_keys_on_its_hash(tmp_path: Path, archive_info: dict) -> None:
    ident = _ident(tmp_path, {"url": "file:///w.whl", "archive_info": archive_info})
    assert ident["sdv_archive"] == "sha256=" + "e" * 64 and identity_pinned(ident)
    assert "e" * 64 in cache_key(ident)
    other = {**ident, "sdv_archive": "sha256=" + "f" * 64}
    assert cache_key(other) != cache_key(ident)


def test_identity_from_archive_without_hash_is_unpinned_and_keyed_on_url(tmp_path: Path) -> None:
    a = _ident(tmp_path, {"url": "file:///a.whl", "archive_info": {}})
    b = _ident(tmp_path, {"url": "file:///b.whl", "archive_info": {}})
    assert not identity_pinned(a)
    assert "archive-url-" in cache_key(a) and cache_key(a) != cache_key(b)


def test_installed_identity_is_the_locked_commit() -> None:
    ident = sdv_identity()
    if ident["sdv_source"] != "vcs":
        pytest.skip(
            f"sportsdataverse is a {ident['sdv_source']} install here, not the locked git one"
        )
    assert ident["pipeline_version"] >= 3
    assert re.fullmatch(r"[0-9a-f]{40}", ident["sdv_commit"] or ""), ident
    assert ident["sdv_commit"] == locked_commit(), "the venv is not synced to uv.lock"
    assert ident["sdv_commit"] in cache_key()
    assert lock_problem() is None


def test_no_metadata_at_all_is_local(monkeypatch: pytest.MonkeyPatch) -> None:
    """A bare PYTHONPATH clone with no dist-info or egg-info: local, not a crash."""

    def missing(name: str):  # noqa: ANN202 - test double
        raise cg.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(cg.metadata, "distribution", missing)
    ident = cg.sdv_identity.__wrapped__()
    assert ident["sdv_source"] == "local" and not identity_pinned(ident)
    assert cache_key(ident).endswith("-local-pv" + str(ident["pipeline_version"]))


# -- uv.lock ---------------------------------------------------------------------------------

LOCK = """version = 1

[[package]]
name = "polars"
version = "2.0.0"
source = {{ registry = "https://pypi.org/simple" }}

[[package]]
name = "sportsdataverse"
version = "0.2.0"
source = {{ git = "https://github.com/sportsdataverse/sportsdataverse-py?rev=main#{sha}" }}
dependencies = []
"""


def test_locked_commit_reads_the_repo_lock() -> None:
    assert re.fullmatch(r"[0-9a-f]{40}", locked_commit() or "")


def test_locked_commit_parses_the_sportsdataverse_git_source(tmp_path: Path) -> None:
    lock = tmp_path / "uv.lock"
    lock.write_text(LOCK.format(sha="a" * 40), encoding="utf-8")
    assert locked_commit(lock) == "a" * 40
    lock.write_text(LOCK.replace("git = ", "registry = ").format(sha="a" * 40), encoding="utf-8")
    assert locked_commit(lock) is None
    assert locked_commit(tmp_path / "absent.lock") is None


def test_lock_problem_passes_only_a_git_install_at_the_locked_commit(tmp_path: Path) -> None:
    lock = tmp_path / "uv.lock"
    lock.write_text(LOCK.format(sha="a" * 40), encoding="utf-8")
    assert lock_problem(A, lock_path=lock) is None
    stale = lock_problem(OTHERS["commit"], lock_path=lock)  # a pinned but stale venv
    assert stale and "b" * 40 in stale and "a" * 40 in stale
    for name in ("archive", "index", "local"):
        assert lock_problem(OTHERS[name], lock_path=lock), name
    assert lock_problem(A, lock_path=tmp_path / "absent.lock")


# -- the key and the per-game cache ------------------------------------------------------


@pytest.mark.parametrize("field", sorted(OTHERS))
def test_cache_key_changes_with_every_identity_field(field: str) -> None:
    assert cache_key(OTHERS[field]) != cache_key(A)
    assert cache_key(dict(A)) == cache_key(A)


@pytest.mark.parametrize("field", sorted(OTHERS))
def test_cache_written_under_one_identity_is_not_read_under_another(
    tmp_path: Path, field: str
) -> None:
    write_game_cache(tmp_path, 2023, _pg(), identity=A)
    other = OTHERS[field]
    assert _read_game_cache(tmp_path, 2023, GAME, identity=other, allow_unpinned=True) is None


def test_same_identity_hits(tmp_path: Path) -> None:
    write_game_cache(tmp_path, 2023, _pg(value=7), identity=A)
    got = _read_game_cache(tmp_path, 2023, GAME, identity=A)
    assert got is not None and got.possessions["value"].to_list() == [7]


def test_unpinned_identity_reads_only_with_opt_in(tmp_path: Path) -> None:
    write_game_cache(tmp_path, 2023, _pg(), identity=LOCAL)
    assert _read_game_cache(tmp_path, 2023, GAME, identity=LOCAL) is None
    assert _read_game_cache(tmp_path, 2023, GAME, identity=LOCAL, allow_unpinned=True) is not None


def test_unreadable_cache_file_is_a_miss(tmp_path: Path) -> None:
    write_game_cache(tmp_path, 2023, _pg(), identity=A)
    _game_cache_paths(tmp_path, 2023, GAME, A)["possessions"].write_bytes(b"not a parquet")
    assert _read_game_cache(tmp_path, 2023, GAME, identity=A) is None


def test_unkeyed_legacy_cache_is_not_read(tmp_path: Path) -> None:
    """The pre-key layout ``{root}/games_{season}/`` (the August 2026 cache) is never read."""
    legacy = tmp_path / "games_2023"
    legacy.mkdir()
    for name in ("enriched_pbp", "possessions", "lineups"):
        _pg().possessions.write_parquet(legacy / f"{GAME}_{name}.parquet")
    assert _read_game_cache(tmp_path, 2023, GAME, identity=A) is None


# -- the backfill --------------------------------------------------------------------------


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


def _build(tmp_path: Path, staging: str, identity: dict, **kw: Any) -> dict:
    return vb.build_season(
        tmp_path / "raw", 2006, tmp_path / staging, tmp_path / "cache", identity=identity, **kw
    )


def test_backfill_same_identity_hits(tmp_path: Path, season: list[str]) -> None:
    first = _build(tmp_path, "s1", A)
    assert (first["cache_hits"], first["cache_misses"], len(season)) == (0, 2, 2)
    again = _build(tmp_path, "s2", A)  # fresh staging, warm cache
    assert (again["cache_hits"], again["cache_misses"], len(season)) == (2, 0, 2)
    assert again["cache_key"] == cache_key(A) and again["sdv_pinned"] is True


def test_backfill_other_identity_misses(tmp_path: Path, season: list[str]) -> None:
    _build(tmp_path, "s1", A)
    other = _build(tmp_path, "s2", OTHERS["commit"])
    assert (other["cache_hits"], other["cache_misses"], len(season)) == (0, 2, 4)


def test_backfill_unreadable_cache_file_recompiles_the_game(
    tmp_path: Path, season: list[str]
) -> None:
    _build(tmp_path, "s1", A)
    _game_cache_paths(tmp_path / "cache", 2005, "0020500001", A)["lineups"].write_bytes(b"junk")
    again = _build(tmp_path, "s2", A)
    assert (again["cache_hits"], again["cache_misses"], again["games_failed"]) == (1, 1, 0)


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


def test_unpinned_sdv_rebuilds_unless_opted_in(tmp_path: Path, season: list[str]) -> None:
    first = _build(tmp_path, "s1", LOCAL)
    assert first["sdv_pinned"] is False
    again = _build(tmp_path, "s1", LOCAL)  # staged + cached under the same key: still rebuilt
    assert again["status"] == "built" and again["cache_hits"] == 0 and len(season) == 4
    assert _build(tmp_path, "s1", LOCAL, allow_unpinned=True)["status"] == "skipped"
    reused = _build(tmp_path, "s2", LOCAL, allow_unpinned=True)
    assert reused["cache_hits"] == 2 and len(season) == 4


def test_an_interrupted_rewrite_is_a_miss_not_a_mixed_hit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--rebuild rewrites a game's frames under the same key; a crash part-way must not
    leave old and new frames that read back as one game."""
    write_game_cache(tmp_path, 2023, _pg(value=1), identity=A)
    real = pl.DataFrame.write_parquet
    calls = {"n": 0}

    def fail_on_second(self, *a, **k):  # noqa: ANN001, ANN202 - test double
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk full")
        return real(self, *a, **k)

    monkeypatch.setattr(pl.DataFrame, "write_parquet", fail_on_second)
    with pytest.raises(OSError):
        write_game_cache(tmp_path, 2023, _pg(value=2), identity=A)
    monkeypatch.setattr(pl.DataFrame, "write_parquet", real)
    assert _read_game_cache(tmp_path, 2023, GAME, identity=A) is None
    write_game_cache(tmp_path, 2023, _pg(value=3), identity=A)  # a clean rewrite hits again
    got = _read_game_cache(tmp_path, 2023, GAME, identity=A)
    assert got is not None and got.possessions["value"].to_list() == [3]
