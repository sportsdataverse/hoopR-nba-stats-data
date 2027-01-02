"""Publish built parquet to sportsdataverse-data GitHub releases (gh CLI)."""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Iterable, Optional

from sportsdataverse.release import upload_release_sidecars

_GH_TIMEOUT = 600
_SEASON_RE = re.compile(r"_(\d{4})\.parquet$")

# FIX 3: module-level type aliases for injectable gh-runner and exists-check callables.
Runner = Callable[[list[str]], str]
ExistsCheck = Callable[[str, str], bool]


def _why_not_found(args: list[str]) -> str:
    """The real reason behind a ``gh release`` command's "release not found".

    gh looks a tag up twice at once, REST for a published release and GraphQL for a draft, and says
    "release not found" when either one does. A spent hourly request limit (GraphQL has its own) or a
    5xx is hidden that way for a release that exists, so ask REST alone: only its 404 means missing.
    """
    flag = "--repo" if "--repo" in args else "-R"
    repo = args[args.index(flag) + 1]
    try:
        p = subprocess.run(
            ["gh", "api", f"repos/{repo}/releases/tags/{args[2]}", "--silent"],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        return "release lookup timed out"
    if p.returncode == 0:
        return "gh missed the tag, but the release exists"
    why = (p.stderr or "").strip()
    if "HTTP 404" in why:
        return "release not found"
    return why or "gh failed without a reason"


def _gh_runner(args: list[str]) -> str:
    """Run `gh <args>`, returning stdout. Raises on non-zero, with the real reason in ``stderr``."""
    try:
        return subprocess.run(
            ["gh", *args], check=True, capture_output=True, text=True, timeout=_GH_TIMEOUT
        ).stdout
    except subprocess.CalledProcessError as exc:
        if args[0] == "release" and "release not found" in (exc.stderr or "").lower():
            exc.stderr = _why_not_found(args)
        print(
            f"gh {' '.join(args[:3])}: {exc.stderr}", file=sys.stderr
        )  # the traceback leaves it out
        raise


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
        if "HTTP 404" in (exc.stderr or ""):
            return None
        raise
    return dict(ln.split("\t", 1) for ln in (out or "").splitlines() if "\t" in ln)


def _clear_unfinished(tag: str, repo: str, name: str, run: Runner) -> bool:
    """Delete the half-uploaded asset *name* of *tag*, if any; True when one was deleted.

    An upload GitHub drops midway leaves an asset in state ``starter``: it downloads
    as a 404, the release object (and so ``--clobber``) does not list it, and it makes
    every later upload of that name fail. Only the assets listing shows it.
    """
    try:
        rid = run(["api", f"repos/{repo}/releases/tags/{tag}", "--jq", ".id"]).strip()
        if not rid.isdigit():
            return False
        listing = run(
            [
                "api",
                "--paginate",
                f"repos/{repo}/releases/{rid}/assets?per_page=100",
                "--jq",
                r'.[] | select(.state != "uploaded") | "\(.id)\t\(.name)"',
            ]
        )
        ids = [ln.split("\t")[0] for ln in listing.splitlines() if ln.split("\t")[1:] == [name]]
        for asset_id in ids:
            run(["api", "-X", "DELETE", f"repos/{repo}/releases/assets/{asset_id}"])
    except subprocess.CalledProcessError as exc:
        print(f"WARNING: could not clear {name}: {exc.stderr or exc}", file=sys.stderr)
        return False
    return bool(ids)


#: Waits (seconds) before an upload that GitHub answered with a 5xx is repeated.
_UPLOAD_RETRY_WAITS = (5, 20)


def _upload(path: Path, tag: str, repo: str, run: Runner) -> None:
    """Upload one asset, up to three times: after clearing a half-uploaded copy of it, or after a 5xx.

    ``--clobber`` deletes the old asset first, so a failure in between leaves the file missing for
    users (wnba_player_impact_2021.csv, 2026-12-31). Any other error, a spent request limit
    included, is final.
    """
    for wait in (*_UPLOAD_RETRY_WAITS, None):
        try:
            run(["release", "upload", tag, str(path), "--repo", repo, "--clobber"])
            return
        except subprocess.CalledProcessError as exc:
            if wait is None:
                raise
            if _clear_unfinished(tag, repo, path.name, run):
                print(
                    f"{path.name}: cleared a half-uploaded asset, uploading again", file=sys.stderr
                )
                continue
            if not re.search(r"HTTP 5\d\d", exc.stderr or ""):
                raise
            time.sleep(wait)


def _sha256(path: Path) -> str:
    with open(path, "rb") as fh:
        return "sha256:" + hashlib.file_digest(fh, "sha256").hexdigest()


def _extension(path: Path) -> str:
    """The file's extension, with ``.csv.gz`` as one."""
    return ".csv.gz" if path.name.endswith(".csv.gz") else path.suffix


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
    name_prefix: Optional[str] = None,
) -> list[Path]:
    """Return the files under *artifacts_dir* to upload (sorted).

    *name_prefix* keeps only the files whose name starts with it, in either mode: a caller
    that must land one family of a tag before the rest uploads it in a call of its own.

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
        files = sorted(Path(artifacts_dir).glob(pattern))
    else:
        files = sorted(f for ext in exts for f in Path(artifacts_dir).glob(f"*.{ext}"))
        if seasons is not None:
            suffixes = tuple(f"_{s}.{ext}" for s in seasons for ext in exts)
            files = [f for f in files if f.name.endswith(suffixes)]
    if name_prefix is not None:
        files = [f for f in files if f.name.startswith(name_prefix)]
    return files


def published_seasons(tag: str, repo: str, *, runner: Optional[Runner] = None) -> set[int]:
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
        if "release not found" in stderr:
            return set()
        raise
    return {int(m.group(1)) for line in (out or "").splitlines() if (m := _SEASON_RE.search(line))}


def upload_artifacts(
    artifacts_dir: Path,
    tag: str,
    repo: str,
    *,
    seasons: Optional[Iterable[int]] = None,
    pattern: str = "*.parquet",
    exts: tuple[str, ...] = ("parquet",),
    name_prefix: Optional[str] = None,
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
    parquet pattern. ``name_prefix`` narrows either set to the files whose name
    starts with it. ``notes`` overrides the release body used when the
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
    files = plan_uploads(
        artifacts_dir, seasons, pattern=pattern, exts=exts, name_prefix=name_prefix
    )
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
    order = {".csv": 0, ".csv.gz": 0, ".rds": 1, ".parquet": 2}
    by_stem: dict[str, list[Path]] = {}
    for f in files:
        ext = _extension(f)
        by_stem.setdefault(f.name[: -len(ext)] if ext else f.name, []).append(f)
    uploaded: list[str] = []
    failed: list[str] = []
    skipped: list[str] = []
    for group in by_stem.values():
        group.sort(key=lambda f: order.get(_extension(f), 1))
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
                _upload(f, tag, repo, run)
                uploaded.append(f.name)
            except subprocess.CalledProcessError as exc:
                print(
                    f"WARNING: upload failed for {f.name}: {exc} {exc.stderr or ''}".rstrip(),
                    file=sys.stderr,
                )
                failed.append(f.name)
                sibling_failed = True
    if skipped:
        print(f"{tag}: {len(skipped)} unchanged asset(s) skipped, {len(uploaded)} uploaded")
    # stamp LAST so the timestamp describes a finished upload, and only when
    # something actually uploaded -- a stamp on a no-op run would claim data
    # moved when it did not
    if uploaded:
        # through _upload, so a 5xx on a stamp is repeated like one on a data file
        upload_release_sidecars(
            tag,
            runner=lambda args: _upload(Path(args[3]), tag, repo, run),
            pkg_function=PKG_FUNCTION.get(tag),
            repo=repo,
        )
    return {
        "uploaded": len(uploaded),
        "failed": failed,
        "skipped": skipped,
        "files": [f.name for f in files],
    }
