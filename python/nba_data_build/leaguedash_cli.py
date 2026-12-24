"""Build + publish the season-level league-dash datasets (full parameter cube).

NBA-only (the WNBA half moved to wehoop-wnba-stats-data's python/wnba_data_build/
— WNBA has its own producer repo, mirroring the hoopR/wehoop R-package split).

For each season this scrapes every curated :class:`Variant` (player/team stats
x measure type, lineups x measure type with 2/3/4/5-man stacked, the 12
player-tracking categories, bio, standings — Regular Season + Playoffs stacked
and tagged), assembles the wide **mega tables** (``player_master`` /
``team_master`` / ``lineups_master``), and writes one parquet per
``(table, season)`` as an **asset** inside the ``nba_stats_leaguedash`` release.

With ``--publish`` the output dir is uploaded to that tag (asset uploads
clobber), so sdv-py ``load_*`` and sdv-db pull by asset name.

Usage::

    python -m nba_data_build.leaguedash_cli --seasons 2024 2025
    python -m nba_data_build.leaguedash_cli --seasons 2024 --publish
    python -m nba_data_build.leaguedash_cli --seasons 2024 --dry-run
"""

from __future__ import annotations

import argparse
import logging
import os
import time
from pathlib import Path
from typing import Optional

import polars as pl

from .publish import upload_artifacts
from .scrape.leaguedash import LeagueDashClient, Variant, build_mega, megas, variants
from .scrape.proxy import RoundRobin, load_proxies
from .scrape.rate_limit import TokenBucket

logger = logging.getLogger(__name__)

_REPO = "sportsdataverse/sportsdataverse-data"
_TAG = "nba_stats_leaguedash"


def _write(out: Path, table: str, season: int, df: pl.DataFrame) -> None:
    dest = out / _TAG / f"{table}_{season}.parquet"
    dest.parent.mkdir(parents=True, exist_ok=True)
    df.write_parquet(dest)


def _keep_vanished_slices(
    df: pl.DataFrame, prior_path: Path, v: Variant
) -> tuple[pl.DataFrame, list[str]]:
    """Carry over the slices the prior file has and ``df`` lost.

    A slice is one ``(season_type, *row-slice tags)`` combination, e.g.
    ``("Playoffs", 5)`` for lineups. The client skips an empty slice, so one bad
    answer would overwrite the prior file with a narrower table. A slice never
    empties mid-season: keep its prior rows and return a label for each one, so
    the run fails (NM-0377). A prior file that cannot be read is replaced, not
    fatal: one truncated file must not stop every other table.
    """
    if not prior_path.exists():
        return df, []
    keys = ["season_type", *v.row_slices[0]]
    try:
        prior = pl.read_parquet(prior_path)
        lost = prior.select(keys).unique().join(df.select(keys).unique(), on=keys, how="anti")
    except Exception as exc:  # noqa: BLE001 - reported, and the run still fails
        logger.warning("leaguedash_prior_unreadable %s: %s", prior_path.name, exc)
        return df, ["prior file unreadable"]
    if lost.is_empty():
        return df, []
    kept = prior.join(lost, on=keys, how="semi")
    labels = ["/".join(map(str, row)) for row in lost.sort(keys).iter_rows()]
    return pl.concat([df, kept], how="diagonal_relaxed"), labels


def build(
    seasons: list[int],
    out: Path,
    *,
    client: Optional[LeagueDashClient] = None,
    skipped: Optional[list[str]] = None,
    lineups_max_age_days: Optional[float] = None,
) -> dict[str, int]:
    """Scrape the full cube into the release dir (+ megas).

    Writes ``out/nba_stats_leaguedash/<table>_<season>.parquet`` for every
    table and returns ``{"nba_stats_leaguedash/<table>": rows}``. A
    variant-season that errors is skipped and logged (best-effort — one bad
    corner never sinks the run); megas assemble from whatever granular
    frames landed. Each skipped ``<table>_<season>`` is appended to ``skipped``
    when a list is passed -- an empty frame too, when an earlier run already
    wrote that table for the season (data does not vanish mid-season; an empty
    2xx is an outage that would otherwise read as success). A table that lost only
    some slices keeps the prior rows of those (:func:`_keep_vanished_slices`), is
    written, and is appended as ``<table>_<season>[<slice>, ...]``.

    ``lineups_max_age_days``: keep a lineup table whose file is younger than this instead of
    fetching it. A full lineup table takes one request per team and slice (about 1,000 a season),
    too many for every night. A missing or older file is always fetched.
    """
    if client is None:
        client = LeagueDashClient(RoundRobin(load_proxies()), TokenBucket(n_hits=1))
    written: dict[str, int] = {}
    for season in seasons:
        frames: dict[str, pl.DataFrame] = {}
        for v in variants():
            if lineups_max_age_days is not None and v.entity_key == "group_id":
                prior = out / _TAG / f"{v.table}_{season}.parquet"
                age = time.time() - prior.stat().st_mtime if prior.exists() else None
                if age is not None and age < lineups_max_age_days * 86400:
                    logger.info("leaguedash_keep table=%s season=%s", v.table, season)
                    continue
            try:
                df = client.fetch_variant(v, season)
            except Exception as exc:  # noqa: BLE001 - best-effort: skip one bad corner
                logger.warning(
                    "leaguedash_skip table=%s season=%s error=%s",
                    v.table,
                    season,
                    str(exc)[:120],
                )
                if skipped is not None:
                    skipped.append(f"{v.table}_{season}")
                continue
            if df.is_empty():
                logger.info("leaguedash_empty table=%s season=%s", v.table, season)
                # _write only ever writes non-empty frames, so a prior file had rows
                if skipped is not None and (out / _TAG / f"{v.table}_{season}.parquet").exists():
                    skipped.append(f"{v.table}_{season}")
                continue
            df, lost = _keep_vanished_slices(df, out / _TAG / f"{v.table}_{season}.parquet", v)
            if lost:
                label = f"{v.table}_{season}[{', '.join(lost)}]"
                logger.warning("leaguedash_slice_lost %s", label)
                if skipped is not None:
                    skipped.append(label)
            frames[v.table] = df
            _write(out, v.table, season, df)
            if lost:  # looks old, so the weekly lineup skip does not keep a short table
                os.utime(out / _TAG / f"{v.table}_{season}.parquet", (0, 0))
            written[f"{_TAG}/{v.table}"] = (
                written.get(f"{_TAG}/{v.table}", 0) + df.height
            )
            logger.info(
                "leaguedash_write table=%s season=%s rows=%s",
                v.table,
                season,
                df.height,
            )
        # megas assemble from DISK state, not just this run's frames: a
        # partial re-run (skipped tables keep their prior files) then
        # converges to the full-width mega instead of overwriting it
        # with a narrow one built from whatever happened to scrape.
        for v in variants():
            prior = out / _TAG / f"{v.table}_{season}.parquet"
            if prior.exists():
                frames[v.table] = pl.read_parquet(prior)
        for mega in megas():
            mdf = build_mega(mega, frames)
            if mdf is None or mdf.is_empty():
                continue
            _write(out, mega, season, mdf)
            written[f"{_TAG}/{mega}"] = written.get(f"{_TAG}/{mega}", 0) + mdf.height
            logger.info(
                "leaguedash_mega table=%s season=%s rows=%s cols=%s",
                mega,
                season,
                mdf.height,
                mdf.width,
            )
    return written


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Build + publish NBA league-dash season datasets."
    )
    ap.add_argument(
        "--seasons",
        type=int,
        nargs="+",
        required=True,
        help="end-year seasons, e.g. 2024 2025",
    )
    ap.add_argument("--out", default="build_out/leaguedash", help="output directory")
    ap.add_argument("--repo", default=_REPO, help="release repo")
    ap.add_argument(
        "--publish", action="store_true", help="upload the league dir to its release"
    )
    ap.add_argument(
        "--dry-run", action="store_true", help="plan publish without uploading"
    )
    ap.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 without scraping when no proxy pool loads, and exit 3 after "
        "publishing when any table was skipped or lost a slice (the droplet nightly)",
    )
    ap.add_argument(
        "--lineups-max-age-days",
        type=float,
        help="keep lineup tables younger than this instead of refetching them (the nightly)",
    )
    return ap


def main(argv: Optional[list[str]] = None) -> int:
    # long proxied job: make per-table progress visible in the redirected log
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    args = _parser().parse_args(argv)
    out = Path(args.out)
    client = None
    if args.strict:
        # A droplet must never reach stats.nba.com unproxied: with no pool every
        # call would go direct and hang into a skip, so stop before the first one.
        pool = load_proxies() or load_proxies()  # one retry: a vendor blip costs the night
        if not pool:
            print(
                "ERROR: --strict and no proxy pool loaded "
                "(PROXY_ENDPOINT/KEY/PKG unset or unreachable)"
            )
            return 1
        client = LeagueDashClient(RoundRobin(pool), TokenBucket(n_hits=1))
    skipped: list[str] = []
    written = build(
        args.seasons,
        out,
        client=client,
        skipped=skipped,
        lineups_max_age_days=args.lineups_max_age_days,
    )
    for key, rows in sorted(written.items()):
        print(f"{key}: {rows} rows")
    if (args.publish or args.dry_run) and (out / _TAG).exists():
        result = upload_artifacts(
            out / _TAG, _TAG, args.repo, seasons=args.seasons, dry_run=args.dry_run
        )
        if result["failed"]:
            print(
                f"WARNING: {len(result['failed'])} file(s) failed to publish: {result['failed']}"
            )
            return 1
    if args.strict and skipped:
        # What landed is published above (3, not 1, tells the nightly so); the skips
        # still fail the run, so the cron alert fires instead of an exit 0 hiding them.
        print(f"ERROR: {len(skipped)} table(s) skipped or short a slice: {'; '.join(skipped)}")
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
