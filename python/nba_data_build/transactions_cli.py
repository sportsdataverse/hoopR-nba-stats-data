"""``python -m nba_data_build.transactions_cli`` -- the leagues' own transaction logs.

hoopR-nba-stats-raw stage 09 saves what nba.com, gleague.nba.com and wnba.com draw their transactions
pages from: ``player_movement/{season}/{nba|gleague|wnba}.json``. This compiles one table per league,
all with the same columns: ``nba_stats_transactions``, ``nbagl_stats_transactions`` and
``wnba_stats_transactions``. The WNBA's is built here with the other two because the three files
are one format, and because its own daily jobs rest from November to April, when most signings happen.

One row per player or asset per transaction. Every season is rebuilt from the saved pages, and only
one that differs from the committed parquet is uploaded, so a correction to an old season is picked up
and a failed upload is tried again the next day. Makes no network calls except the upload.

Example::

    python -m nba_data_build.transactions_cli --raw-root ../hoopR-nba-stats-raw/nba_stats/json --dry-run
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path
from typing import NamedTuple, Optional

import polars as pl

from .publish import upload_artifacts
from .raw_compile import REPO
from .synergy_cli import raw_root
from .v3_formats import derive_formats

ENDPOINT = "player_movement"


class League(NamedTuple):
    tag: str
    stem: str
    tree: str
    notes: str


_COLUMNS_NOTE = (
    "One row per player or asset per transaction. `transaction_id` groups the rows of one transaction, "
    "such as both sides of a trade. `team_id` is the team the row is about and `other_team_id` the one "
    "on the other side. Updated daily all year. "
)
_LEAGUE_YEAR = "One file per season, END year; a season here starts on July 1. "

LEAGUES = {
    "nba": League(
        "nba_stats_transactions",
        "nba_transactions",
        "nba_stats/transactions/parquet",
        "The NBA's own transaction log from nba.com: signings, waivers, trades, waiver claims and "
        "contracts converted to or from two-way deals, from 2015-07-01. "
        + _COLUMNS_NOTE
        + "In a trade the row's team is the one receiving; picks and cash have no `player_id`. "
        + _LEAGUE_YEAR
        + "G League assignments and recalls are in `nbagl_stats_transactions`.",
    ),
    "gleague": League(
        "nbagl_stats_transactions",
        "nbagl_transactions",
        "nbagl_stats/transactions/parquet",
        "The G League's own transaction log from gleague.nba.com, from 2021-08-03: players assigned by "
        "and recalled to their NBA team, NBA call-ups, two-way signings, trades, the draft, waivers and "
        "pool signings. "
        + _COLUMNS_NOTE
        + "For an assignment, recall, call-up or two-way signing the other team is the NBA one where the "
        "league names it; `transaction_description` tells `Recalled` from `NBA Call-Up`. Most waivers "
        "have two rows, `Waived` and then `Waivers Cleared`, the second mostly without a team. "
        + _LEAGUE_YEAR,
    ),
    "wnba": League(
        "wnba_stats_transactions",
        "wnba_transactions",
        "wnba_stats/transactions/parquet",
        "The WNBA's own transaction log from wnba.com: signings, waivers, trades, both drafts, qualifying "
        "offers, suspensions and returns to the active roster, from 2026-04-03. The league shows the "
        "current season only, so earlier ones are not available. "
        + _COLUMNS_NOTE
        + "In a trade the row's team is the one receiving. One file per calendar year.",
    ),
}

#: output column -> (raw column in capitals, dtype); 0 and "" are the feed's empty values
COLUMNS = {
    "transaction_id": ("GROUP_SORT", pl.Utf8),
    "transaction_type": ("TRANSACTION_TYPE", pl.Utf8),
    "transaction_description": ("TRANSACTION_DESCRIPTION", pl.Utf8),
    "team_id": ("TEAM_ID", pl.Int64),
    "team_slug": ("TEAM_SLUG", pl.Utf8),
    "other_team_id": ("ADDITIONAL_SORT", pl.Int64),
    "player_id": ("PLAYER_ID", pl.Int64),
    "player_slug": ("PLAYER_SLUG", pl.Utf8),
}
KEY = ["transaction_id", "team_id", "player_id", "other_team_id"]


def build_season(root: Path, season: int, league: str) -> pl.DataFrame:
    path = root / ENDPOINT / str(season) / f"{league}.json"
    rows = [
        {k.upper().replace("GROUPSORT", "GROUP_SORT"): v for k, v in row.items()}
        for row in json.loads(path.read_text(encoding="utf-8"))
    ]
    raw = pl.DataFrame(rows, infer_schema_length=None)
    df = raw.select(
        pl.lit(season, pl.Int64).alias("season"),
        pl.col("TRANSACTION_DATE")
        .str.slice(0, 10)
        .str.to_date("%Y-%m-%d")
        .alias("transaction_date"),
        *(
            pl.col(src).cast(t).replace(0, None).alias(name)
            if t == pl.Int64
            else pl.col(src)
            .str.replace_all(r"\s+", " ")
            .str.strip_chars()
            .replace("", None)
            .alias(name)
            for name, (src, t) in COLUMNS.items()
        ),
    )
    if (twice := df.filter(pl.struct(KEY).is_duplicated())).height:
        raise ValueError(f"{league} {season}: {twice['transaction_id'][0]} has the same row twice")
    if nulls := df.select("transaction_id", "transaction_type").null_count().sum_horizontal()[0]:
        raise ValueError(f"{league} {season}: {nulls} rows without an id or a type")
    return df.sort("transaction_date", *KEY)


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="nba_data_build.transactions_cli")
    p.add_argument("--raw-root", default=None)
    p.add_argument("--tree", default=".", help="the checkout whose committed parquet is compared")
    p.add_argument("--repo", default=REPO)
    p.add_argument("--publish", action="store_true", help="upload what changed and update the tree")
    p.add_argument("--dry-run", action="store_true", help="plan the uploads only")
    args = p.parse_args(argv)
    root = Path(args.raw_root) if args.raw_root else raw_root()
    failed = 0
    for name, league in LEAGUES.items():
        tree = Path(args.tree) / league.tree
        seasons = sorted(int(f.parent.name) for f in (root / ENDPOINT).glob(f"*/{name}.json"))
        if not seasons:
            print(f"ERROR {league.tag}: nothing saved under {root / ENDPOINT}")
            failed += 1
            continue
        with tempfile.TemporaryDirectory() as tmp:
            changed = []
            for season in seasons:
                df = build_season(root, season, name)
                stored = tree / f"{league.stem}_{season}.parquet"
                if stored.exists() and pl.read_parquet(stored).equals(df):
                    continue
                parquet = Path(tmp) / stored.name
                df.write_parquet(parquet)
                derive_formats(
                    parquet,
                    Path(tmp),
                    dataset=f"{league.tag} data from the sportsdataverse",
                    force=True,
                )
                changed.append(season)
                print(f"{league.tag} {season}: {df.height} rows")
            if not changed:
                print(f"{league.tag}: nothing changed in {len(seasons)} seasons")
                continue
            if not (args.publish or args.dry_run):
                continue
            result = upload_artifacts(
                Path(tmp),
                league.tag,
                args.repo,
                seasons=changed,
                exts=("parquet", "rds", "csv.gz"),
                notes=league.notes,
                dry_run=args.dry_run,
            )
            if result["failed"]:
                print(f"ERROR {league.tag}: not uploaded, tried again next run: {result['failed']}")
                failed += 1
            elif args.publish and not args.dry_run:
                tree.mkdir(parents=True, exist_ok=True)
                for season in changed:
                    shutil.copy2(Path(tmp) / f"{league.stem}_{season}.parquet", tree)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
