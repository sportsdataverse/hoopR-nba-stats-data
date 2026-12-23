"""Publish one season's committed schedule over its release copy, for a reviewed correction.

The nightly refresh publishes the current season only, and the full cutover needs the whole raw
store and a staged season. A correction to a finished season's schedule goes through here instead:
the corrected parquet is reviewed and committed first, and this publishes those exact bytes (plus
the ``.rds`` and ``.csv.gz`` made from them) to ``nba_stats_schedules``.

It refuses unless the games that differ from the release are exactly the ones named on the command
line, and it plans only unless ``--execute`` is passed. Run it from ``republish_schedule.yml``, which
holds the release token.

Example:
    Plan, then publish::

        python -m nba_data_build.schedule_republish --season 2013 --games 0021201214
        python -m nba_data_build.schedule_republish --season 2013 --games 0021201214 --execute
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

import polars as pl
import requests

from .publish import Runner, _gh_runner, _release_digests, _sha256, _upload
from .v3_backfill import repo_root_default
from .v3_cutover import REPO, TARGETS
from .v3_formats import derive_formats

TARGET = TARGETS["schedule"]


def _download(repo: str, name: str) -> bytes:
    """The release copy of *name*, by its public address (no token needed)."""
    url = f"https://github.com/{repo}/releases/download/{TARGET.tag}/{name}"
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    return response.content


def changed_games(published: pl.DataFrame, corrected: pl.DataFrame) -> dict[str, list[str]]:
    """``{game_id: [changed columns]}`` between two copies of one season's schedule.

    Args:
        published: The release copy.
        corrected: The committed copy.

    Returns:
        One entry per game with a changed cell; empty when every cell agrees.

    Raises:
        ValueError: The columns, dtypes, games or their order differ. A correction changes cells only.
    """
    if published.schema != corrected.schema:
        raise ValueError("the committed schedule's columns or types differ from the release")
    ids = published["game_id"].to_list()
    if ids != corrected["game_id"].to_list() or len(set(ids)) != len(ids):
        raise ValueError("the committed schedule's games or their order differ from the release")
    out: dict[str, list[str]] = {}
    for col in published.columns:
        same = published[col].eq_missing(corrected[col])
        for game_id in published.filter(~same)["game_id"]:
            out.setdefault(game_id, []).append(col)
    return out


def _check_changes(source: Path, digest: str, games: list[str], repo: str, tmp: Path) -> None:
    """Raise unless *source* changes exactly *games* against the release copy with *digest*."""
    published = tmp / source.name
    published.write_bytes(_download(repo, source.name))
    if _sha256(published) != digest:
        raise RuntimeError(f"{source.name}: the download does not match the release digest")
    changes = changed_games(pl.read_parquet(published), pl.read_parquet(source))
    for game_id, cols in changes.items():
        print(f"{game_id}: {', '.join(cols)}")
    if set(changes) != set(games):
        raise ValueError(f"changed games {sorted(changes)} are not the ones named {sorted(games)}")


def republish(
    season: int,
    games: list[str],
    *,
    committed: Path,
    repo: str = REPO,
    execute: bool = False,
    runner: Optional[Runner] = None,
) -> list[str]:
    """Check one corrected schedule against the release and, with *execute*, publish it.

    Args:
        season: END-year season.
        games: The game ids the correction is meant to change, and no others.
        committed: Folder holding ``nba_schedule_{season}.parquet``.
        repo: Release repository.
        execute: Upload. Without it nothing is written anywhere but a temporary folder.
        runner: ``gh`` runner, injectable for tests.

    Returns:
        The asset names uploaded, parquet last; empty for a plan or when the release already matches.

    Raises:
        ValueError: The games that differ are not exactly *games*, or the season was never published.
        RuntimeError: An uploaded file does not read back with the bytes sent.
    """
    run = runner or _gh_runner
    source = committed / TARGET.asset.format(season=season)
    live = _release_digests(TARGET.tag, repo, run) or {}
    # The parquet is uploaded last, so a match means the earlier upload finished.
    if live.get(source.name) == _sha256(source):
        print(f"{source.name}: the release already has these bytes; nothing to do")
        return []

    with tempfile.TemporaryDirectory() as td:
        files = derive_formats(source, Path(td) / "derived")
        order = [files["csv.gz"], files["rds"], files["parquet"]]
        if source.name in live:
            _check_changes(source, live[source.name], games, repo, Path(td))
        # An upload deletes the old asset first, so a dropped one can leave no parquet at all. The
        # csv.gz of the same (already checked) correction is then on the release: finish that run.
        elif live.get(order[0].name) != _sha256(order[0]):
            raise ValueError(f"{source.name} is not on {TARGET.tag}: this only replaces a published file")
        if not execute:
            print(f"plan only; would replace on {TARGET.tag}: {[f.name for f in order]}")
            return []
        for path in order:
            _upload(path, TARGET.tag, repo, run)
            got = (_release_digests(TARGET.tag, repo, run) or {}).get(path.name)
            if got != _sha256(path):
                raise RuntimeError(f"{path.name}: the release has {got} after the upload")
            print(f"published {path.name} {got}")
        return [f.name for f in order]


def main(argv: Optional[list[str]] = None) -> int:
    """Command line entry point. Returns 0, or raises on a refusal."""
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--season", type=int, required=True, help="END year (2013 = 2012-13)")
    ap.add_argument("--games", nargs="+", required=True, help="the game ids the correction changes")
    ap.add_argument("--committed", type=Path, default=None, help="folder of the committed parquet")
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--execute", action="store_true", help="publish; default is a plan")
    args = ap.parse_args(argv)
    committed = args.committed or repo_root_default() / "nba_stats" / "schedules" / "parquet"
    try:
        republish(args.season, args.games, committed=committed, repo=args.repo, execute=args.execute)
    except subprocess.CalledProcessError as exc:
        print(f"gh failed: {exc.stderr}", file=sys.stderr)  # the traceback leaves this out
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
