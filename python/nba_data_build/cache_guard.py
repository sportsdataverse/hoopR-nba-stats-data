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
import re
from functools import lru_cache
from importlib import metadata
from pathlib import Path
from typing import Any, Optional

#: Keys of an identity dict.
IDENTITY_FIELDS = ("sdv_version", "sdv_source", "sdv_commit", "sdv_archive", "pipeline_version")

#: ``sdv_source`` values. ``vcs`` / ``archive`` / ``dir`` come from ``direct_url.json``
#: (PEP 610); ``index`` is a registry wheel (no ``direct_url.json``, a RECORD); ``local`` is
#: code that is not the installed distribution's (a ``PYTHONPATH`` checkout, an egg-info
#: source tree, an editable ``.pth``).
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


def _direct_url(dist: Any) -> dict[str, Any]:
    raw = dist.read_text("direct_url.json")
    if not raw:
        return {}
    try:
        info = json.loads(raw)
    except ValueError:
        return {}
    return info if isinstance(info, dict) else {}


def _archive_hash(archive_info: dict[str, Any]) -> Optional[str]:
    """``sha256=<hex>`` from PEP 610 ``archive_info`` (``hashes`` first, then legacy ``hash``)."""
    hashes = archive_info.get("hashes")
    if isinstance(hashes, dict) and hashes:
        algo = "sha256" if "sha256" in hashes else sorted(hashes)[0]
        return f"{algo}={hashes[algo]}"
    legacy = archive_info.get("hash")
    return str(legacy) if legacy else None


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def identity_from(dist: Any, code_file: str, pipeline_version: int) -> dict[str, Any]:
    """Build the identity of the sportsdataverse code at *code_file*, given its distribution.

    The commit or archive hash recorded in the distribution's metadata describes the
    code only when that code is the distribution's own files: *code_file* must lie
    under ``dist.locate_file("")``. Code imported from anywhere else (a ``PYTHONPATH``
    checkout whose egg-info supplies the metadata, an editable install) is ``local``.

    Args:
        dist: An :class:`importlib.metadata.Distribution` (or anything with
            ``version``, ``read_text`` and ``locate_file``).
        code_file: ``sportsdataverse.__file__`` of the code actually imported.
        pipeline_version: ``sportsdataverse.nba.nba_season_compile.PIPELINE_VERSION``.

    Returns:
        ``{"sdv_version", "sdv_source", "sdv_commit", "sdv_archive", "pipeline_version"}``;
        ``sdv_commit`` is set only for ``vcs`` and ``sdv_archive`` only for ``archive``.
    """
    info = _direct_url(dist)
    root = Path(str(dist.locate_file(""))).resolve()
    source, commit, archive = "local", None, None
    if _is_within(Path(code_file).resolve(), root):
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
        elif not info and dist.read_text("RECORD") is not None:
            source = "index"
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

    return identity_from(
        metadata.distribution("sportsdataverse"), str(sportsdataverse.__file__), PIPELINE_VERSION
    )


def identity_pinned(identity: Optional[dict[str, Any]] = None) -> bool:
    """True when the identity names one exact build of the code, so its cache may be reused.

    Pinned: a git install with a commit, an archive with a hash, a registry wheel.
    Not pinned: ``local``, ``dir``, an archive known only by URL. An unpinned
    identity's cache and staged seasons are rebuilt unless the caller opts in.
    """
    ident = sdv_identity() if identity is None else identity
    source = ident.get("sdv_source")
    if source == "vcs":
        return bool(ident.get("sdv_commit"))
    if source == "archive":
        return bool(ident.get("sdv_archive")) and not str(ident["sdv_archive"]).startswith("url:")
    return source == "index"


_UNSAFE = re.compile(r"[^A-Za-z0-9._=-]")


def _safe(value: Any) -> str:
    return _UNSAFE.sub("_", str(value))


def cache_key(identity: Optional[dict[str, Any]] = None) -> str:
    """Directory-safe name for a cache identity.

    ``sdv-{version}-{ref}-pv{PIPELINE_VERSION}``, where ``ref`` is ``git-{commit}`` (the
    full 40-char commit), ``archive-{algo=hash}``, ``archive-url-{16 hex of sha256(url)}``,
    ``index``, ``dir`` or ``local``. Equal identities always give equal keys. Distinct
    identities give distinct keys unless they differ only in characters outside
    ``[A-Za-z0-9._=-]`` (each replaced by ``_``) or in archive URLs whose hashes share
    a 64-bit prefix.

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
    else:
        ref = source
    return f"sdv-{_safe(ident['sdv_version'])}-{ref}-pv{int(ident['pipeline_version'])}"


def newest_dirs(names_with_mtime: list[tuple[str, float]], n: int = 3) -> list[str]:
    """The *n* most recently modified names, newest first (for short log lines)."""
    return [name for name, _ in sorted(names_with_mtime, key=lambda t: t[1], reverse=True)[:n]]
