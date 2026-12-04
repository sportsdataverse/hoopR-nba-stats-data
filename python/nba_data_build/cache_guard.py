"""Guards on the sdv-py engine a dataset or a per-game compile cache was built with.

Two checks live here:

- :func:`assert_pipeline_version` is a floor on the *installed* engine: a
  publishable dataset needs Phase-B possession boundaries (``PIPELINE_VERSION >= 3``).
- :func:`sdv_identity` / :func:`cache_key` name the exact engine a per-game cache
  entry was compiled with. A cache is read back only under an identical identity
  (version, git commit and ``PIPELINE_VERSION`` all equal), so a cache built by an
  older sportsdataverse-py is a miss, never silently republished.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from importlib import metadata
from typing import Any, Optional

#: Keys of an identity dict, in key order.
IDENTITY_FIELDS = ("sdv_version", "sdv_commit", "pipeline_version")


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


def _direct_url(dist: metadata.Distribution) -> dict[str, Any]:
    raw = dist.read_text("direct_url.json")
    if not raw:
        return {}
    try:
        info = json.loads(raw)
    except ValueError:
        return {}
    return info if isinstance(info, dict) else {}


@lru_cache(maxsize=1)
def sdv_identity() -> dict[str, Any]:
    """The installed sportsdataverse-py identity a per-game cache is keyed on.

    ``sdv_commit`` is the git commit recorded in the distribution's
    ``direct_url.json`` (``vcs_info.commit_id``), which ``uv sync`` writes for the
    locked ``git+https://...`` source. It is ``None`` for an install without one
    (a PyPI wheel, an editable or local-directory install): the key then falls
    back to the version alone.

    Returns:
        ``{"sdv_version": str, "sdv_commit": str | None, "pipeline_version": int}``.
    """
    from sportsdataverse.nba.nba_season_compile import PIPELINE_VERSION

    dist = metadata.distribution("sportsdataverse")
    vcs = _direct_url(dist).get("vcs_info") or {}
    commit = vcs.get("commit_id") if isinstance(vcs, dict) else None
    return {
        "sdv_version": str(dist.version),
        "sdv_commit": str(commit) if commit else None,
        "pipeline_version": int(PIPELINE_VERSION),
    }


def sdv_install_is_local() -> bool:
    """True when sportsdataverse-py is installed from a local directory (editable or not).

    Such an install has no commit to key on, so edits to its source do not change
    :func:`cache_key`; callers should warn and expect ``--rebuild``.
    """
    try:
        dist = metadata.distribution("sportsdataverse")
    except metadata.PackageNotFoundError:
        return False
    return "dir_info" in _direct_url(dist)


_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")


def cache_key(identity: Optional[dict[str, Any]] = None) -> str:
    """Directory-safe name for a cache identity; equal iff the identities are equal.

    ``sdv-{version}-{commit}-pv{PIPELINE_VERSION}``, with the full 40-char commit
    (``nocommit`` for the version-only fallback). Nothing is truncated or hashed,
    so two different identities never share a key.

    Args:
        identity: An identity dict as returned by :func:`sdv_identity`. Defaults
            to the installed one.

    Returns:
        The key, e.g. ``sdv-0.2.0-09ceb8da451d4c6dc33c2049f1ab80c70219c612-pv3``.

    Raises:
        ValueError: If *identity* is missing a field or has no version.
    """
    ident = sdv_identity() if identity is None else identity
    missing = [f for f in IDENTITY_FIELDS if f not in ident]
    if missing or not ident["sdv_version"]:
        raise ValueError(f"incomplete sdv-py cache identity {ident!r} (missing {missing})")
    version = _UNSAFE.sub("_", str(ident["sdv_version"]))
    commit = _UNSAFE.sub("_", str(ident["sdv_commit"])) if ident["sdv_commit"] else "nocommit"
    return f"sdv-{version}-{commit}-pv{int(ident['pipeline_version'])}"
