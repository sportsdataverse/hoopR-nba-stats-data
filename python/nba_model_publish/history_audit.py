"""Read-only comparison of release versus retained NBA possession inputs."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import polars as pl
from sportsdataverse.nba.nba_player_factor_rapm import nba_factor_rapm_rows

from .alignment import compare
from .centering import SHIFTS_STEM


def _read(path: Path, hashes: dict) -> pl.DataFrame:
    raw = path.read_bytes()
    hashes[path.name] = hashlib.sha256(raw).hexdigest()
    return pl.read_parquet(raw)


def audit_year(public: Path, retained: Path, year: int) -> dict:
    """Hold ratings, schedule, code and penalty fixed. Vary only possession bytes."""
    hashes = {}
    schedule = _read(public / f"nba_schedule_{year}.parquet", hashes)
    impact = _read(public / f"nba_player_impact_{year}.parquet", hashes)
    moved = public / f"{SHIFTS_STEM}_{year}.parquet"
    shifts = _read(moved, hashes) if moved.is_file() else None  # a centered season needs it
    if any(x["season"].unique().to_list() != [year] for x in (schedule, impact)):
        raise ValueError(f"wrong release season for {year}")
    result = {"season": year, "shared_sha256": hashes}
    groups = []
    slots = [f"{side}_player_{i}" for side in ("off", "def") for i in range(1, 6)]
    for label, directory in (("release", public), ("retained", retained)):
        name = f"nba_possessions_{year}.parquet"
        source = {}
        p = _read(directory / name, source)
        if p["season"].unique().to_list() != [year]:
            raise ValueError(f"wrong possession season for {year}")
        rows = nba_factor_rapm_rows(p, schedule, "regular-season")
        result[label] = {"sha256": source[name], **compare(rows, impact, shifts)}
        groups.append(rows.drop_nulls(slots).group_by("game_id").len(label))
    changed = groups[0].join(groups[1], on="game_id", how="full", coalesce=True).fill_null(0)
    result["changed_complete_counts"] = (
        changed.filter(pl.col("release") != pl.col("retained")).sort("game_id").to_dicts()
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("public", type=Path, help="flat directory with all three input releases")
    parser.add_argument("retained", type=Path, help="earlier possession files")
    parser.add_argument("report", type=Path, help="new JSON report path")
    parser.add_argument("--years", type=int, nargs="+", default=range(1997, 2027))
    args = parser.parse_args()
    if args.report.exists():
        parser.error(f"report already exists: {args.report}")
    rows = []
    for year in args.years:
        row = audit_year(args.public, args.retained, year)
        print(year, row["release"]["delta"], row["retained"]["delta"], flush=True)
        rows.append(row)
    with args.report.open("x", encoding="utf-8") as out:
        json.dump(rows, out, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()
