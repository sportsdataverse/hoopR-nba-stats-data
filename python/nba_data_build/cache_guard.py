"""Guards on the sdv-py engine a dataset or a per-game compile cache was built with.

Two checks live here:

- :func:`assert_pipeline_version` is a floor on the *installed* engine: a
  publishable dataset needs Phase-B possession boundaries (``PIPELINE_VERSION >= 3``).
- :func:`sdv_identity` / :func:`cache_key` name the exact engine a per-game cache
  entry (and a staged season) was built with. A cache is read back only under an
  identical identity (version, source, git commit or archive hash, and
  ``PIPELINE_VERSION``), so a cache built by an older sportsdataverse-py is a miss,
  never silently republished. An identity that does not pin the code
  (:func:`identity_pinned` is False: a local checkout, an editable or directory
  install, an archive without a hash) is never reused unless the caller opts in.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from functools import lru_cache
from importlib import metadata
from pathlib import Path
from typing import Any, Optional

#: Keys of an identity dict.
IDENTITY_FIELDS = ("sdv_version", "sdv_source", "sdv_commit", "sdv_archive", "pipeline_version")

#: ``sdv_source`` values. ``vcs`` / ``archive`` / ``dir`` come from ``direct_url.json``
#: (PEP 610); ``index`` is a wheel installed without one (a registry or ``--find-links``
#: wheel), pinned by the sha256 of its RECORD; ``local`` is code that is not the installed
#: distribution's (a ``PYTHONPATH`` checkout, an egg-info source tree, an editable ``.pth``,
#: no metadata at all) or whose ``direct_url.json`` cannot be read.
SOURCES = ("vcs", "archive", "index", "dir", "local")


def assert_pipeline_version(minimum: int = 3) -> int:
    """Assert the installed sdv-py possession pipeline is >= *minimum*.

    Phase-B possession boundaries require PIPELINE_VERSION >= 3. Any dataset
    written for publish/commit must clear this. This is a floor on the installed
    engine only; whether a *cached* game may be reused is decided by
    :func:`cache_key`, which requires the cache's ``PIPELINE_VERSION`` to equal
    the installed one.

    Args:
        minimum: Lowest acceptable ``PIPELINE_VERSION``. Defaults to 3
            (Phase-B possession boundaries).

    Returns:
        The installed ``sportsdataverse.nba.nba_season_compile.PIPELINE_VERSION``.

    Raises:
        RuntimeError: If the installed ``PIPELINE_VERSION`` is below *minimum*.
    """
    from sportsdataverse.nba.nba_season_compile import PIPELINE_VERSION

    if PIPELINE_VERSION < minimum:
        raise RuntimeError(
            f"sdv-py PIPELINE_VERSION={PIPELINE_VERSION} < required {minimum} — "
            "refusing to build a publishable dataset from a pre-Phase-B compile cache. "
            "Sync sportsdataverse to a main commit at/after Phase B."
        )
    return PIPELINE_VERSION


def _direct_url(dist: Any) -> Optional[dict[str, Any]]:
    """PEP 610 ``direct_url.json``: ``{}`` when absent, ``None`` when present but unreadable."""
    raw = dist.read_text("direct_url.json")
    if not raw:
        return {}
    try:
        info = json.loads(raw)
    except ValueError:
        return None
    return info if isinstance(info, dict) else None


def _archive_hash(archive_info: dict[str, Any]) -> Optional[str]:
    """``sha256=<hex>`` from PEP 610 ``archive_info`` (``hashes`` first, then legacy ``hash``)."""
    hashes = archive_info.get("hashes")
    if isinstance(hashes, dict) and hashes:
        algo = "sha256" if "sha256" in hashes else sorted(hashes)[0]
        return f"{algo}={hashes[algo]}"
    legacy = archive_info.get("hash")
    return str(legacy) if legacy else None


def _is_dist_code(dist: Any, code_file: str) -> bool:
    """True when *code_file* is the distribution's own ``sportsdataverse/__init__.py``.

    Compared with :func:`os.path.samefile`, not by resolving paths: a symlinked or
    hard-linked install (``uv sync --link-mode symlink``) is still the distribution's
    code, and a ``PYTHONPATH`` checkout is not.
    """
    own = Path(str(dist.locate_file("sportsdataverse/__init__.py")))
    try:
        return os.path.samefile(own, code_file)
    except OSError:
        return False


def identity_from(dist: Any, code_file: str, pipeline_version: int) -> dict[str, Any]:
    """Build the identity of the sportsdataverse code at *code_file*, given its distribution.

    The commit or hash recorded in the distribution's metadata describes the code only
    when that code is the distribution's own files: *code_file* must be the same file
    as ``dist.locate_file("sportsdataverse/__init__.py")``. Code imported from anywhere
    else (a ``PYTHONPATH`` checkout whose egg-info supplies the metadata, an editable
    install) is ``local``, and so is an install whose ``direct_url.json`` is unreadable.

    Args:
        dist: An :class:`importlib.metadata.Distribution` (or anything with
            ``version``, ``read_text`` and ``locate_file``).
        code_file: ``sportsdataverse.__file__`` of the code actually imported.
        pipeline_version: ``sportsdataverse.nba.nba_season_compile.PIPELINE_VERSION``.

    Returns:
        ``{"sdv_version", "sdv_source", "sdv_commit", "sdv_archive", "pipeline_version"}``;
        ``sdv_commit`` is set only for ``vcs``; ``sdv_archive`` is the archive hash (or
        ``url:<url>``) for ``archive`` and ``record-sha256=<hex>`` for ``index``.
    """
    info = _direct_url(dist)
    source, commit, archive = "local", None, None
    if info is not None and _is_dist_code(dist, code_file):
        vcs = info.get("vcs_info")
        arch = info.get("archive_info")
        if isinstance(vcs, dict):
            commit = vcs.get("commit_id") or None
            source = "vcs" if commit else "local"
        elif isinstance(arch, dict):
            source = "archive"
            archive = _archive_hash(arch) or f"url:{info.get('url', '')}"
        elif "dir_info" in info:
            source = "dir"
        elif not info:
            record = dist.read_text("RECORD")
            if record:
                source = "index"
                archive = "record-sha256=" + hashlib.sha256(record.encode("utf-8")).hexdigest()
    return {
        "sdv_version": str(dist.version),
        "sdv_source": source,
        "sdv_commit": str(commit) if commit else None,
        "sdv_archive": archive,
        "pipeline_version": int(pipeline_version),
    }


@lru_cache(maxsize=1)
def sdv_identity() -> dict[str, Any]:
    """The identity of the sportsdataverse-py code this process actually imports.

    ``sdv_commit`` is the git commit ``uv sync`` records in ``direct_url.json`` for the
    locked ``git+https://...`` source; ``sdv_archive`` the archive's hash. See
    :func:`identity_from` for how an import from outside the distribution is caught.

    Returns:
        The identity dict (see :func:`identity_from`).
    """
    import sportsdataverse
    from sportsdataverse.nba.nba_season_compile import PIPELINE_VERSION

    try:
        dist = metadata.distribution("sportsdataverse")
    except metadata.PackageNotFoundError:
        # A bare PYTHONPATH clone with no metadata at all: nothing pins it.
        return {
            "sdv_version": str(getattr(sportsdataverse, "__version__", "") or "0+unknown"),
            "sdv_source": "local",
            "sdv_commit": None,
            "sdv_archive": None,
            "pipeline_version": int(PIPELINE_VERSION),
        }
    return identity_from(dist, str(sportsdataverse.__file__), PIPELINE_VERSION)


def identity_pinned(identity: Optional[dict[str, Any]] = None) -> bool:
    """True when the identity names one exact build of the code, so its cache may be reused.

    Pinned: a git install with a commit, an archive with a hash, a wheel with a RECORD.
    Not pinned: ``local``, ``dir``, an archive known only by URL. An unpinned
    identity's cache and staged seasons are rebuilt unless the caller opts in.
    """
    ident = sdv_identity() if identity is None else identity
    source = ident.get("sdv_source")
    if source == "vcs":
        return bool(ident.get("sdv_commit"))
    if source in ("archive", "index"):
        return bool(ident.get("sdv_archive")) and not str(ident["sdv_archive"]).startswith("url:")
    return False


_UNSAFE = re.compile(r"[^A-Za-z0-9._=-]")


def _safe(value: Any) -> str:
    return _UNSAFE.sub("_", str(value))


def cache_key(identity: Optional[dict[str, Any]] = None) -> str:
    """Directory-safe name for a cache identity.

    ``sdv-{version}-{ref}-pv{PIPELINE_VERSION}``, where ``ref`` is ``git-{commit}`` (the
    full 40-char commit), ``archive-{algo=hash}``, ``archive-url-{16 hex of sha256(url)}``,
    ``index-{16 hex of the RECORD sha256}``, ``dir`` or ``local``. Equal identities always give equal keys. Distinct
    identities give distinct keys unless they differ only in characters outside
    ``[A-Za-z0-9._=-]`` (each replaced by ``_``), or in archive URLs or RECORD files whose
    sha256 share a 64-bit prefix.

    Args:
        identity: An identity dict as returned by :func:`sdv_identity`. Defaults
            to the installed one.

    Returns:
        The key, e.g. ``sdv-0.2.0-git-09ceb8da451d4c6dc33c2049f1ab80c70219c612-pv7``.

    Raises:
        ValueError: If *identity* is missing a field, has no version, or has an
            unknown source.
    """
    ident = sdv_identity() if identity is None else identity
    missing = [f for f in IDENTITY_FIELDS if f not in ident]
    if missing or not ident["sdv_version"] or ident["sdv_source"] not in SOURCES:
        raise ValueError(f"incomplete sdv-py cache identity {ident!r} (missing {missing})")
    source = ident["sdv_source"]
    if source == "vcs" and ident["sdv_commit"]:
        ref = f"git-{_safe(ident['sdv_commit'])}"
    elif source == "archive" and str(ident["sdv_archive"] or "").startswith("url:"):
        digest = hashlib.sha256(str(ident["sdv_archive"])[4:].encode("utf-8")).hexdigest()
        ref = f"archive-url-{digest[:16]}"
    elif source == "archive" and ident["sdv_archive"]:
        ref = f"archive-{_safe(ident['sdv_archive'])}"
    elif source == "index" and ident["sdv_archive"]:
        ref = f"index-{_safe(str(ident['sdv_archive']).rsplit('=', 1)[-1][:16])}"
    else:
        ref = source
    return f"sdv-{_safe(ident['sdv_version'])}-{ref}-pv{int(ident['pipeline_version'])}"


def newest_dirs(names_with_mtime: list[tuple[str, float]], n: int = 3) -> list[str]:
    """The *n* most recently modified names, newest first (for short log lines)."""
    return [name for name, _ in sorted(names_with_mtime, key=lambda t: t[1], reverse=True)[:n]]


_LOCK_SDV_SOURCE = re.compile(r'^source = \{ git = "[^"#]*#([0-9a-f]{40})" \}', re.MULTILINE)


def lock_path_default() -> Path:
    """The repo's ``uv.lock`` (…/python/nba_data_build/cache_guard.py -> repo root)."""
    return Path(__file__).resolve().parents[2] / "uv.lock"


def locked_commit(lock_path: Optional[Path] = None) -> Optional[str]:
    """The sportsdataverse-py git commit ``uv.lock`` pins, or ``None`` when it pins none.

    Reads the ``source = { git = "...#<sha>" }`` line of the ``sportsdataverse``
    ``[[package]]`` entry.

    Args:
        lock_path: The lock file. Defaults to this repo's ``uv.lock``.

    Returns:
        The 40-hex commit, or ``None`` if the lock is absent or the package is not a
        git source.
    """
    path = Path(lock_path) if lock_path else lock_path_default()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    for block in text.split("[[package]]"):
        if re.search(r'^name = "sportsdataverse"$', block, re.MULTILINE):
            m = _LOCK_SDV_SOURCE.search(block)
            return m.group(1) if m else None
    return None


def lock_problem(
    identity: Optional[dict[str, Any]] = None, *, lock_path: Optional[Path] = None
) -> Optional[str]:
    """Why the installed sdv-py is not the one ``uv.lock`` pins, or ``None`` when it is.

    A staged season is only as good as the engine that built it. Comparing a staged
    season's key with the *installed* engine catches a season built by another
    engine, but not a stale venv gating its own output: only a git install at exactly
    the locked commit passes.

    Args:
        identity: An identity dict. Defaults to the installed one.
        lock_path: The lock file. Defaults to this repo's ``uv.lock``.

    Returns:
        ``None`` when the installed sdv-py is a git install at the locked commit,
        otherwise a one-line reason.
    """
    ident = sdv_identity() if identity is None else identity
    want = locked_commit(lock_path)
    if want is None:
        return "uv.lock pins no sportsdataverse git commit, so the engine cannot be verified"
    if ident.get("sdv_source") != "vcs" or ident.get("sdv_commit") != want:
        return (
            f"installed sdv-py is {cache_key(ident)} but uv.lock pins {want} -- "
            "run `uv sync --frozen` and use the repo .venv"
        )
    return None
