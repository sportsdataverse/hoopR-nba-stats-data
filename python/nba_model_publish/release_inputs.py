"""Download the published release files a builder reads (gh CLI)."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from nba_data_build.publish import Runner, _gh_runner

#: ``gh release download`` takes one ``--pattern`` per file; keep the command line short.
_BATCH = 40


def fetch(
    repo: str, tag: str, names: Iterable[str], dest: Path, *, run: Runner = _gh_runner
) -> list[Path]:
    """``{dest}/{tag}/{name}`` for every name, downloading only the ones not there yet.

    Raises:
        FileNotFoundError: the release does not hold one of the names.
    """
    folder = dest / tag
    folder.mkdir(parents=True, exist_ok=True)
    paths = [folder / name for name in names]
    missing = [p.name for p in paths if not p.is_file()]
    for i in range(0, len(missing), _BATCH):
        patterns = [arg for name in missing[i : i + _BATCH] for arg in ("--pattern", name)]
        run(["release", "download", tag, "--repo", repo, "--dir", str(folder), *patterns])
    if absent := [p.name for p in paths if not p.is_file()]:
        raise FileNotFoundError(f"{repo}:{tag} has no {absent[:5]}")
    return paths
