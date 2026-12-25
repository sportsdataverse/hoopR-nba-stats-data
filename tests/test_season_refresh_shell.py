"""Bash-level smoke tests for scripts/_season_refresh_lib.sh (the nightly's lock + tree_copy).

The lock tests use a fake ``flock`` (exit code from FAKE_FLOCK_RC): they pin OUR logic -- the
WARN with the lock's age, the non-zero exit, the nested-run bypass -- not the kernel's flock(1),
which is absent from Git Bash on Windows.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import polars as pl
import pytest

LIB = Path(__file__).resolve().parents[1] / "scripts" / "_season_refresh_lib.sh"


def _find_bash() -> str | None:
    for cand in ("C:/Program Files/Git/bin/bash.exe", "C:/Program Files/Git/usr/bin/bash.exe"):
        if Path(cand).exists():
            return cand
    return shutil.which("bash")


BASH = _find_bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="no bash")


def _run(script: str, tmp_path: Path, **env: str) -> subprocess.CompletedProcess[str]:
    full = {**os.environ, **env}
    full.pop("SEASON_REFRESH_LOCK_HELD", None) if "SEASON_REFRESH_LOCK_HELD" not in env else None
    return subprocess.run(
        [BASH, "-c", f'source "{LIB.as_posix()}"\n{script}'],
        cwd=tmp_path,
        env=full,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.fixture
def fake_flock(tmp_path: Path) -> str:
    """A PATH prefix whose ``flock`` exits FAKE_FLOCK_RC."""
    bindir = tmp_path / "fakebin"
    bindir.mkdir()
    exe = bindir / "flock"
    exe.write_text('#!/usr/bin/env bash\nexit "${FAKE_FLOCK_RC:-0}"\n', newline="\n")
    exe.chmod(0o755)
    return f"{bindir.as_posix()}{os.pathsep}{os.environ['PATH']}"


def test_held_lock_warns_with_the_age_and_exits_nonzero(tmp_path: Path, fake_flock: str) -> None:
    (tmp_path / ".season_refresh.lock.since").write_text(str(int(time.time()) - 7200))
    r = _run(
        f'sdv_season_lock "{tmp_path.as_posix()}"; echo NOT_REACHED',
        tmp_path,
        PATH=fake_flock,
        FAKE_FLOCK_RC="1",
    )
    assert r.returncode == 1
    assert "EXIT=1" in r.stdout and "NOT_REACHED" not in r.stdout
    assert "WARN" in r.stderr and "held for 72" in r.stderr  # 7200s, give or take a tick
    assert ".season_refresh.lock" in r.stderr  # the pinned repo-dir path, not ${TMPDIR:-/tmp}


def test_held_lock_with_no_since_file_says_unknown(tmp_path: Path, fake_flock: str) -> None:
    r = _run(
        f'sdv_season_lock "{tmp_path.as_posix()}"', tmp_path, PATH=fake_flock, FAKE_FLOCK_RC="1"
    )
    assert r.returncode == 1 and "held for unknown" in r.stderr


def test_acquired_lock_stamps_the_start_and_marks_the_env(tmp_path: Path, fake_flock: str) -> None:
    r = _run(
        f'sdv_season_lock "{tmp_path.as_posix()}"; echo "HELD=${{SEASON_REFRESH_LOCK_HELD:-}}"',
        tmp_path,
        PATH=fake_flock,
        FAKE_FLOCK_RC="0",
    )
    assert r.returncode == 0 and "HELD=1" in r.stdout
    assert (tmp_path / ".season_refresh.lock.since").read_text().strip().isdigit()


def test_a_child_of_the_lock_holder_skips_the_lock(tmp_path: Path, fake_flock: str) -> None:
    """The nightly exports SEASON_REFRESH_LOCK_HELD, so a wrapper it calls cannot deadlock on its parent."""
    r = _run(
        f'sdv_season_lock "{tmp_path.as_posix()}"; echo REACHED',
        tmp_path,
        PATH=fake_flock,
        FAKE_FLOCK_RC="1",
        SEASON_REFRESH_LOCK_HELD="1",
    )
    assert r.returncode == 0 and "REACHED" in r.stdout


@pytest.mark.skipif(shutil.which("flock") is not None, reason="a real flock is on PATH")
def test_missing_flock_warns_instead_of_silently_skipping(tmp_path: Path) -> None:
    r = _run(f'sdv_season_lock "{tmp_path.as_posix()}"; echo REACHED', tmp_path)
    assert r.returncode == 0 and "REACHED" in r.stdout
    assert "WARN: flock not found" in r.stderr


def _tree_copy(tmp_path: Path, src: Path) -> tuple[subprocess.CompletedProcess[str], Path]:
    dest = tmp_path / "tree"
    r = _run(
        f'EXECUTE=--execute; PY="$TEST_PY"; rc=0; TREE_PATHS=()\n'
        f'tree_copy "{src.as_posix()}" "{dest.as_posix()}"\n'
        f'echo "rc=$rc paths=${{#TREE_PATHS[@]}}"',
        tmp_path,
        TEST_PY=Path(sys.executable).as_posix(),
    )
    return r, dest / src.name


def test_tree_copy_copies_a_parquet_with_rows(tmp_path: Path) -> None:
    src = tmp_path / "rows.parquet"
    pl.DataFrame({"a": [1, 2]}).write_parquet(src)
    r, copied = _tree_copy(tmp_path, src)
    assert copied.exists() and "rc=0 paths=1" in r.stdout


def test_tree_copy_skips_an_empty_parquet_without_error(tmp_path: Path) -> None:
    src = tmp_path / "empty.parquet"
    pl.DataFrame({"a": pl.Series([], dtype=pl.Int64)}).write_parquet(src)
    r, copied = _tree_copy(tmp_path, src)
    assert not copied.exists()
    assert "has no rows" in r.stdout and "rc=0 paths=0" in r.stdout


def test_tree_copy_treats_an_unreadable_parquet_as_an_error_not_no_rows(tmp_path: Path) -> None:
    src = tmp_path / "corrupt.parquet"
    src.write_bytes(b"this is not a parquet file")
    r, copied = _tree_copy(tmp_path, src)
    assert not copied.exists()
    assert "could not read" in r.stdout and "rc=1 paths=0" in r.stdout
    assert "has no rows" not in r.stdout


def test_tree_copy_failure_sets_rc_and_stages_nothing(tmp_path: Path) -> None:
    src = tmp_path / "rows.parquet"
    pl.DataFrame({"a": [1]}).write_parquet(src)
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, so mkdir -p under it fails")
    r = _run(
        f'EXECUTE=--execute; PY="$TEST_PY"; rc=0; TREE_PATHS=()\n'
        f'tree_copy "{src.as_posix()}" "{(blocker / "sub").as_posix()}"\n'
        f'echo "rc=$rc paths=${{#TREE_PATHS[@]}}"',
        tmp_path,
        TEST_PY=Path(sys.executable).as_posix(),
    )
    assert "could not copy" in r.stdout and "rc=1 paths=0" in r.stdout


@pytest.mark.parametrize("committed", [False, True])
def test_team_strength_waits_for_a_committed_season(tmp_path: Path, committed: bool) -> None:
    """The nightly's own block: no build and no upload until a season of the table is committed."""
    script = (LIB.parent / "nightly_nba_season_refresh.sh").read_text(encoding="utf-8")
    block = re.search(r"^    if ! tree_committed .*?^    fi$", script, re.M | re.S)
    assert block and script.count("--datasets team_strength") == 1
    season = tmp_path / "nba_stats" / "team_strength" / "parquet" / "team_strength_2026.parquet"
    season.parent.mkdir(parents=True)
    season.write_bytes(b"x")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null"]
    subprocess.run([*git, "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "first"], cwd=tmp_path, check=True)
    # staged either way: only a committed file may switch the step on
    subprocess.run([*git, "add", season.as_posix()], cwd=tmp_path, check=True)
    if committed:
        subprocess.run([*git, "commit", "-q", "-m", "season"], cwd=tmp_path, check=True)
    r = _run(
        'built() { echo "BUILT $*"; }; PY=built; SEASON=2027; LD_MODE=--publish; EXECUTE=--execute; rc=0; copy_rc=0\n'
        f'{block.group()}\necho "rc=$rc"',
        tmp_path,
    )
    assert "rc=0" in r.stdout, r.stderr
    assert ("BUILT" in r.stdout) is committed
    assert ("skipped" in r.stdout) is not committed


@pytest.mark.parametrize("earlier_rc", [0, 1])
@pytest.mark.parametrize("bad", ["none", "possessions", "schedules"])
def test_team_strength_is_not_built_from_older_inputs(
    tmp_path: Path, bad: str, earlier_rc: int
) -> None:
    """A v3 file that did not reach the tree stops the build; an earlier failure alone does not."""
    script = (LIB.parent / "nightly_nba_season_refresh.sh").read_text(encoding="utf-8")
    block = re.search(r"^    rc_before=.*?^    fi$", script, re.M | re.S).group()
    r = _run(
        """
        tree_copy() { case "$2" in */"${BAD}"/*) rc=1 ;; esac; }
        tree_committed() { return 0; }
        build() { echo BUILT; }
        declare -A V3_KEY=([schedule]=schedules [possessions]=possessions)
        PY=build; SEASON=2027; LD_MODE=--publish; rc=${EARLIER_RC}
        """
        + f'{block}\necho "rc=$rc"',
        tmp_path,
        BAD=bad,
        EARLIER_RC=str(earlier_rc),
    )
    assert ("BUILT" in r.stdout) is (bad == "none"), r.stdout + r.stderr
    assert f"rc={int(bad != 'none' or earlier_rc)}" in r.stdout


@pytest.mark.parametrize(
    "said, code",
    [("no assets match the file pattern", 0), ("no assets to download", 0), ("release not found", 5), ("HTTP 502", 5)],
)
def test_hydrate_counts_only_a_missing_bundle_as_unpublished(tmp_path, said, code):
    """Any other gh failure left a store without that season and still said "store ready"."""
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text(f"#!/bin/sh\necho '{said}' >&2\nexit 1\n", encoding="utf-8", newline="\n")
    gh.chmod(0o755)
    script = (Path(__file__).parents[1] / "scripts" / "hydrate_raw_store.sh").as_posix()
    cmd = f'PATH="$(cd bin && pwd):$PATH" RAW_STORE_DIR="$PWD/store" bash "{script}" 2025:2025'
    r = subprocess.run([BASH, "-c", cmd], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == code, r.stderr
    assert ("store ready" in r.stdout) is (code == 0)
