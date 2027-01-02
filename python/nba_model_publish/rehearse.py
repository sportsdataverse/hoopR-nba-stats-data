"""Verify a captured release snapshot and stage a local, single-season card.

No network calls or uploads. The supplied digests must come from a trusted
release inventory, independent of the directory under test.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import polars as pl

from .alignment import manifest
from .builders import CARD_NAME
from .centering import SHIFTS_STEM


def stage(source: Path, output: Path, year: int, digests: dict[str, str]) -> dict:
    """Replay the regular-season fit. Commit the card last to a fresh directory."""
    if output.exists():
        raise FileExistsError(output)

    def read(name: str) -> bytes:
        raw = (source / name).read_bytes()
        if digests.get(name) != "sha256:" + hashlib.sha256(raw).hexdigest():
            raise ValueError(f"missing or stale release digest: {name}")
        return raw

    card = json.loads(read(CARD_NAME))
    if card.get("dataset") != "nba_player_impact":
        raise ValueError("wrong model card")
    entries = [r for r in card["seasons"] if r["season"] == year]
    if len(entries) != 1 or not entries[0].get("lineup_source"):
        raise ValueError(f"missing or ambiguous model card entry for {year}")
    entry = entries[0]
    files = {
        f"nba_{stem}_{year}.parquet": read(f"nba_{stem}_{year}.parquet")
        for stem in ("possessions", "schedule", "player_impact")
    }
    impact = files[f"nba_player_impact_{year}.parquet"]
    moved = f"{SHIFTS_STEM}_{year}.parquet"
    if entry.get("rows") != pl.read_parquet(impact).height:
        raise ValueError("model card row count differs from impact")
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=Path(__file__).parent, text=True
    ).strip()
    info = manifest(
        year,
        files[f"nba_possessions_{year}.parquet"],
        files[f"nba_schedule_{year}.parquet"],
        impact,
        revision=revision,
        lineup_source=entry["lineup_source"],
        shifts=read(moved) if (source / moved).is_file() else None,
    )
    if info["parity"]["differing_counts"]:
        raise ValueError("per-player possession counts differ from replay")

    # An older card cannot prove which bytes were read by the original fit.
    # Never promote a replay to a production fit_source=release claim.
    info["fit_source"] = "local-replay"
    info["source_card_digest"] = digests[CARD_NAME]
    result = {
        "dataset": card["dataset"],
        "local_rehearsal": True,
        "seasons": [{**entry, "alignment": info}],
    }
    encoded = json.dumps(result, indent=2, allow_nan=False).encode()
    output.mkdir(parents=True)
    for name, blob in files.items():
        (output / name).write_bytes(blob)
    pending = output / (CARD_NAME + ".pending")
    pending.write_bytes(encoded)
    pending.rename(output / CARD_NAME)
    return info


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("digests", type=Path, help="JSON map of asset name to sha256:hex")
    parser.add_argument("year", type=int)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    info = stage(
        args.source, args.output, args.year, json.loads(args.digests.read_text(encoding="utf8"))
    )
    print(f"Local replay: {len(info['game_ids'])} games through {info['cutoff']}")


if __name__ == "__main__":
    main()
