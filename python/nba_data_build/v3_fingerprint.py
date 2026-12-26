"""One fingerprint per staged v3 table, so a publish can prove it built the reviewed files.

A rebuild of finished seasons is test-built and compared with the published files before anyone
approves it. ``ops/v3_rebuild_fingerprints.json`` records what that test build produced, and
``.github/workflows/nba_v3_rebuild.yml`` publishes a season only when its own build has the same
fingerprints (``--expect``).

The hash covers column names, dtypes and every value (floats at six decimals, the order of the rows
left out), so it does not depend on the parquet writer, the machine or the column order.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Optional

import polars as pl

from .cache_guard import sdv_identity
from .v3_backfill import season_paths


def table_fingerprint(df: pl.DataFrame) -> str:
    """Hash one table's columns, dtypes and rows.

    Args:
        df: The table.

    Returns:
        ``"<rows>:<sha256>"``.
    """
    df = df.select(sorted(df.columns))
    nested = [c for c, t in df.schema.items() if t.is_nested()]
    schema = json.dumps([[c, str(t)] for c, t in df.schema.items()])
    # json, not a String cast: polars shortens a long list when it casts one
    flat = df.with_columns(
        pl.Series(c, [json.dumps(v) for v in df[c].to_list()], dtype=pl.String) for c in nested
    )
    # `null_value` keeps an empty string and a missing value apart
    lines = flat.write_csv(
        include_header=False, float_precision=6, null_value="\\N", line_terminator="\x1e\n"
    ).split("\x1e\n")
    digest = hashlib.sha256(schema.encode())
    digest.update("\n".join(sorted(lines)).encode())
    return f"{df.height}:{digest.hexdigest()}"


def season_fingerprints(staging: Path, season: int) -> dict[str, str]:
    """Fingerprint the four staged tables of one END-year season.

    Args:
        staging: Directory ``v3_backfill`` wrote to.
        season: END-year season.

    Returns:
        Family name to fingerprint.
    """
    return {
        family: table_fingerprint(pl.read_parquet(path))
        for family, path in season_paths(staging, season).items()
    }


def compare(expected: dict[str, dict[str, str]], season: int, got: dict[str, str]) -> list[str]:
    """List what differs from the reviewed build; a season nobody reviewed differs too."""
    want = expected.get(str(season))
    if want is None:
        return [f"{season}: no reviewed fingerprints"]
    return [
        f"{season} {family}: built {got.get(family)}, reviewed {want.get(family)}"
        for family in sorted(set(want) | set(got))
        if want.get(family) != got.get(family)
    ]


def main(argv: Optional[list[str]] = None) -> int:
    """CLI: ``python -m nba_data_build.v3_fingerprint -s 1997 -e 2026 --staging D``."""
    ap = argparse.ArgumentParser(prog="nba_data_build.v3_fingerprint", description=__doc__)
    ap.add_argument("-s", "--start-season", type=int, required=True)
    ap.add_argument("-e", "--end-season", type=int, required=True)
    ap.add_argument("--staging", required=True)
    ap.add_argument("--expect", default=None, help="fail unless the tables match this file")
    ap.add_argument("--write", default=None, help="record the fingerprints in this file")
    args = ap.parse_args(argv)
    if args.start_season > args.end_season:
        ap.error("the first season is after the last")

    built: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    expected = (
        json.loads(Path(args.expect).read_text(encoding="utf-8"))["seasons"] if args.expect else {}
    )
    for season in range(args.start_season, args.end_season + 1):
        built[str(season)] = season_fingerprints(Path(args.staging), season)
        for family, value in built[str(season)].items():
            print(f"{season} {family} {value}")
        if args.expect:
            problems += compare(expected, season, built[str(season)])
    if args.write:
        Path(args.write).write_text(
            json.dumps(
                {"sportsdataverse": sdv_identity()["sdv_commit"], "seasons": built}, indent=1
            )
            + "\n",
            encoding="utf-8",
        )
    for line in problems:
        print(f"::error::not the reviewed build: {line}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
