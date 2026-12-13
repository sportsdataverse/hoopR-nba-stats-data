"""Publish built parquet to sportsdataverse-data GitHub releases (gh CLI)."""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, Iterable, Optional

from sportsdataverse.release import upload_release_sidecars

_GH_TIMEOUT = 600
_SEASON_RE = re.compile(r"_(\d{4})\.parquet$")

# FIX 3: module-level type aliases for injectable gh-runner and exists-check callables.
Runner = Callable[[list[str]], str]
ExistsCheck = Callable[[str, str], bool]


def _gh_runner(args: list[str]) -> str:
    """Run `gh <args>`, returning stdout. Raises on non-zero."""
    return subprocess.run(
        ["gh", *args], check=True, capture_output=True, text=True, timeout=_GH_TIMEOUT
    ).stdout


def _release_digests(tag: str, repo: str, run: Runner) -> Optional[dict[str, str]]:
    """``{asset name: "sha256:<hex>"}`` for *tag* in ONE core API call; ``None`` = no release.

    The release object embeds its full asset list (GitHub caps a release at 1,000
    assets; 833 measured on nba_stats_leaguedash, all present) and every asset
    carries a server-computed ``digest``, so this replaces both the old
    ``gh release view`` existence probe and any per-file lookup.
    """
    try:
        out = run(
            [
                "api",
                f"repos/{repo}/releases/tags/{tag}",
                "--jq",
                r'.assets[] | "\(.name)\t\(.digest)"',
            ]
        )
    except subprocess.CalledProcessError as exc:
        # 404 = first publish; anything else (auth, rate limit) must surface.
        if "404" in (exc.stderr or "") or "not found" in (exc.stderr or "").lower():
            return None
        raise
    return dict(ln.split("\t", 1) for ln in (out or "").splitlines() if "\t" in ln)


def _sha256(path: Path) -> str:
    with open(path, "rb") as fh:
        return "sha256:" + hashlib.file_digest(fh, "sha256").hexdigest()


#: Release sidecar metadata: the loader a consumer reads each tag through.
#: R's sportsdataverse_save() writes this as package_function.txt/.json beside
#: every published asset; this repo's hand-rolled `gh release upload` dropped it
#: along with the timestamp pair. Values that the R producer already published to
#: a tag are reused verbatim; the rest name the hoopR/sdv-py loader. A tag that is not
#: listed still gets its timestamp re-stamped -- it just ships no package_function,
#: which leaves whatever is already on the release untouched.
PKG_FUNCTION: dict[str, str] = {
    "nba_stats_coaches": "sportsdataverse.nba.load_nba_stats_coaches()",
    "nba_stats_game_matchups": "sportsdataverse.nba.load_nba_stats_game_matchups()",
    "nba_stats_game_lineups": "sportsdataverse.nba.load_nba_stats_game_lineups()",
    "nba_stats_game_rosters": "sportsdataverse.nba.load_nba_stats_game_rosters()",
    "nba_stats_lineups": "sportsdataverse.nba.load_nba_stats_lineups()",
    "nba_stats_officials": "sportsdataverse.nba.load_nba_stats_officials()",
    "nba_stats_pbp": "sportsdataverse.nba.load_nba_stats_pbp()",
    "nba_stats_player_boxscores": "sportsdataverse.nba.load_nba_stats_player_boxscores()",
    "nba_stats_player_game_logs": "sportsdataverse.nba.load_nba_stats_player_game_logs()",
    "nba_stats_player_season_stats": "sportsdataverse.nba.load_nba_stats_player_season_stats()",
    "nba_stats_team_game_logs": "sportsdataverse.nba.load_nba_stats_team_game_logs()",
    "nba_stats_possessions": "sportsdataverse.nba.load_nba_stats_possessions()",
    "nba_stats_rosters": "sportsdataverse.nba.load_nba_stats_rosters()",
    "nba_stats_schedules": "hoopR::load_nba_schedule()",
    "nba_stats_shots": "sportsdataverse.nba.load_nba_stats_shots()",
    "nba_stats_standings": "sportsdataverse.nba.load_nba_stats_standings()",
    "nba_stats_team_boxscores": "sportsdataverse.nba.load_nba_stats_team_boxscores()",
    "nba_stats_team_season_stats": "sportsdataverse.nba.load_nba_stats_team_season_stats()",
}

def plan_uploads(
    artifacts_dir: Path,
    seasons: Optional[Iterable[int]] = None,
    *,
    pattern: str = "*.parquet",
    exts: tuple[str, ...] = ("parquet",),
) -> list[Path]:
    """Return the files under *artifacts_dir* to upload (sorted).

    Two selection modes:

    * default (``pattern="*.parquet"``): glob each extension in *exts* and,
      when *seasons* is given, keep only files ending in ``_{season}.{ext}``
      for one of those seasons. *exts* defaults to ``("parquet",)`` so existing
      callers (the v3/modeling tags) are parquet-only exactly as before; the
      reshaper passes ``("parquet","rds","csv")`` because ``hoopR::load_nba_*()``
      reads the ``.rds`` and the release is the only channel that ships it.
      Season scoping avoids re-uploading the whole backfill-to-date on every
      single-season call (O(n^2) across a multi-season run).
    * custom *pattern* (e.g. a model-card ``*_card.json`` sidecar): returned
      unscoped, *exts* ignored.
    """
    if pattern != "*.parquet":
        return sorted(Path(artifacts_dir).glob(pattern))
    files = sorted(f for ext in exts for f in Path(artifacts_dir).glob(f"*.{ext}"))
    if seasons is None:
        return files
    suffixes = tuple(f"_{s}.{ext}" for s in seasons for ext in exts)
    return [f for f in files if f.name.endswith(suffixes)]


def published_seasons(
    tag: str, repo: str, *, runner: Optional[Runner] = None
) -> set[int]:
    """Season end-years already on the release, parsed from `_{season}.parquet` asset names.

    Returns an empty set if the release does not exist.
    """
    # FIX 4: drop needless lambda — _gh_runner already matches the Runner signature.
    run = runner or _gh_runner
    try:
        out = run(
            [
                "release",
                "view",
                tag,
                "--repo",
                repo,
                "--json",
                "assets",
                "--jq",
                ".assets[].name",
            ]
        )
    except subprocess.CalledProcessError as exc:
        # A missing release is expected on the first run -> empty set. Any OTHER gh
        # failure (auth, permission, rate limit) must surface, not masquerade as
        # "nothing published" (which would trigger a full, multi-hour recompile).
        stderr = (exc.stderr or "").lower()
        if "not found" in stderr:
            return set()
        raise
    return {
        int(m.group(1))
        for line in (out or "").splitlines()
        if (m := _SEASON_RE.search(line))
    }


def upload_artifacts(
    artifacts_dir: Path,
    tag: str,
    repo: str,
    *,
    seasons: Optional[Iterable[int]] = None,
    pattern: str = "*.parquet",
    exts: tuple[str, ...] = ("parquet",),
    notes: Optional[str] = None,
    dry_run: bool = False,
    runner: Optional[Runner] = None,
    exists_check: Optional[ExistsCheck] = None,
) -> dict[str, object]:
    """Upload each parquet under *artifacts_dir* to release *tag* on *repo* (creating it if needed).

    ``seasons`` scopes the upload set (see :func:`plan_uploads`) -- pass the
    seasons this invocation actually built, not the whole directory. Each
    file uploads best-effort: one failed ``gh release upload`` is logged and
    skipped rather than aborting every file still queued behind it.

    ``pattern`` selects a non-default asset set (e.g. a model-card
    ``"*_card.json"`` sidecar); season scoping applies only to the default
    parquet pattern. ``notes`` overrides the release body used when the
    release has to be created (existing releases are never edited).

    ``runner`` (default: real `gh` subprocess) and ``exists_check`` are injectable for tests.

    Returns:
        dict with keys:
            ``uploaded``: int count of files uploaded (0 if *dry_run* is True).
            ``failed``: list of asset filenames whose upload raised.
            ``skipped``: asset filenames whose sha256 already matched the release.
            ``files``: list of asset filenames that were (or would be) uploaded.
    """
    # FIX 4: drop needless lambda — _gh_runner already matches the Runner signature.
    run = runner or _gh_runner
    files = plan_uploads(artifacts_dir, seasons, pattern=pattern, exts=exts)
    if dry_run:
        return {"uploaded": 0, "failed": [], "files": [f.name for f in files]}
    # One listing per tag: an asset whose sha256 already matches the release is
    # skipped, so a nightly that rebuilds an unchanged season costs one API call
    # instead of ~3 per file (the shared 5,000/h droplet quota). An injected
    # exists_check (tests) keeps the old probe and uploads everything.
    if exists_check is not None:
        remote: Optional[dict[str, str]] = {} if exists_check(tag, repo) else None
    else:
        remote = _release_digests(tag, repo, run)
    if remote is None:
        run(
            [
                "release",
                "create",
                tag,
                "--repo",
                repo,
                "--title",
                tag,
                "--notes",
                notes or f"{tag} datasets (NBA model zoo)",
            ]
        )
        remote = {}
    # rds embeds a write timestamp so it never matches itself; it and the csv
    # are derived from the parquet. Per stem the upload order is csv, rds,
    # parquet, and the first failure stops the stem, so after any partial
    # upload the csv (deterministic) differs from a rebuild of the release's
    # parquet. A stem whose parquet AND csv match and whose siblings are all on
    # the release is therefore skipped whole: its last upload completed.
    # ponytail: one window stays open. A rebuild whose csv is byte-identical but
    # whose parquet differs skips the csv, uploads the rds, then fails on the
    # parquet; a later rebuild back to the release's parquet skips the stem
    # over that rds. Identical csv bytes mean the same values but not the same
    # dtypes (an Int32 -> Float64 change can keep the csv bytes), so that rds can
    # differ in type; close it (track rds by its source digest) if that matters.
    order = {".csv": 0, ".rds": 1, ".parquet": 2}
    by_stem: dict[str, list[Path]] = {}
    for f in files:
        by_stem.setdefault(f.name[: -len(f.suffix)] if f.suffix else f.name, []).append(f)
    uploaded: list[str] = []
    failed: list[str] = []
    skipped: list[str] = []
    for group in by_stem.values():
        group.sort(key=lambda f: order.get(f.suffix, 1))
        pq = group[-1] if group[-1].suffix == ".parquet" else None
        if pq is not None and all(
            f.name in remote and (f.suffix == ".rds" or remote[f.name] == _sha256(f)) for f in group
        ):
            skipped += [f.name for f in group]
            continue
        sibling_failed = False
        for f in group:
            if sibling_failed:
                failed.append(f.name)
                continue
            if f is not pq and remote.get(f.name) == _sha256(f):
                skipped.append(f.name)
                continue
            try:
                run(["release", "upload", tag, str(f), "--repo", repo, "--clobber"])
                uploaded.append(f.name)
            except subprocess.CalledProcessError as exc:
                print(f"WARNING: upload failed for {f.name}: {exc}", file=sys.stderr)
                failed.append(f.name)
                sibling_failed = True
    if skipped:
        print(f"{tag}: {len(skipped)} unchanged asset(s) skipped, {len(uploaded)} uploaded")
    # stamp LAST so the timestamp describes a finished upload, and only when
    # something actually uploaded -- a stamp on a no-op run would claim data
    # moved when it did not
    if uploaded:
        upload_release_sidecars(tag, runner=run, pkg_function=PKG_FUNCTION.get(tag), repo=repo)
    return {
        "uploaded": len(uploaded),
        "failed": failed,
        "skipped": skipped,
        "files": [f.name for f in files],
    }
