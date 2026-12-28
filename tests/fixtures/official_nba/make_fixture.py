"""Regenerate the official_nba fixture from the sibling raw store and the committed tree.

    uv run python tests/fixtures/official_nba/make_fixture.py [<raw store>/nba_stats/json]

Payloads are copied whole; the schedule master and box scores are cut to their games.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import polars as pl

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
STORE = Path(
    sys.argv[1] if len(sys.argv) > 1 else REPO.parent / "hoopR-nba-stats-raw/nba_stats/json"
)
REPORTS = {2026: ["0022500510", "0022501218", "0052500131"], 2027: ["0022600433"]}
DAYS = {2026: ["2025-10-02", "2026-01-08", "2026-01-29"]}

games: dict[int, set[str]] = {}
for folder, files in (("official_nba_l2m", REPORTS), ("official_nba_referee_assignments", DAYS)):
    for season, stems in files.items():
        out = HERE / "raw" / folder / str(season)
        out.mkdir(parents=True, exist_ok=True)
        for stem in stems:
            shutil.copy(STORE / folder / str(season) / f"{stem}.json", out)
            payload = json.loads((out / f"{stem}.json").read_text(encoding="utf-8"))
            rows = payload["game"] if "game" in payload else payload["nba"]["Table"]["rows"]
            games.setdefault(season, set()).update(r.get("GameId") or r["game_id"] for r in rows)

tree = HERE / "nba_stats"
(tree / "player_boxscores" / "parquet").mkdir(parents=True, exist_ok=True)
wanted = sorted(set().union(*games.values()))
pl.read_parquet(
    REPO / "nba_stats/nba_stats_schedule_master.parquet", columns=["game_id", "game_date_est"]
).filter(pl.col("game_id").is_in(wanted)).write_parquet(tree / "nba_stats_schedule_master.parquet")
for season, ids in REPORTS.items():
    name = f"player_boxscores/parquet/player_boxscores_{season}.parquet"
    cols = ["game_id", "person_id", "first_name", "family_name"]
    box = pl.read_parquet(REPO / "nba_stats" / name, columns=cols)
    box.filter(pl.col("game_id").is_in(ids)).write_parquet(tree / name)
