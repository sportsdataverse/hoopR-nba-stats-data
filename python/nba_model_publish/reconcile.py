"""Trace regular-season coverage exceptions to real games and player scoring.

A diagnostic only. Never convert a disputed box total into a possession.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import polars as pl

from .coverage import coverage


def _events(pbp: pl.DataFrame, home: int, away: int) -> Counter:
    """Use the raw running total, skipping non-scoring rows that carry a zero."""
    scores = Counter()
    previous = 0
    tally = Counter()
    for row in pbp.sort("order_index").iter_rows(named=True):
        total = row["points_total"]
        if not total or total == previous:
            continue
        diff = total - previous
        if diff not in (1, 2, 3) or row["team_id"] not in (home, away) or not row["person_id"]:
            raise ValueError(f"unresolved scoring event at index {row['order_index']}")
        scores[row["team_id"], row["person_id"]] += diff
        tally[row["team_id"]] += diff
        if (tally[home], tally[away]) != (int(row["score_home"]), int(row["score_away"])):
            raise ValueError(f"event team differs from scoreboard at index {row['order_index']}")
        previous = total
    return scores


def trace_game(
    game_id: str,
    schedule: pl.DataFrame,
    possessions: pl.DataFrame,
    pbp: pl.DataFrame,
    team_log: pl.DataFrame,
    player_log: pl.DataFrame,
) -> dict:
    """Account for each point by team, separating compile drift from source drift."""
    match = pl.col("game_id") == game_id
    game = schedule.row(by_predicate=match, named=True)
    teams = {game[f"{side}_team_id"] for side in ("home", "away")}
    if len(teams) != 2 or None in teams:
        raise ValueError(f"{game_id}: invalid scheduled teams")
    team = team_log.filter(match)
    if team.height != 2 or set(team["team_id"]) != teams:
        raise ValueError(f"{game_id}: missing or duplicate team log")
    players = player_log.filter(match)
    events = pbp.filter(match)
    rows = possessions.filter(match)
    if not set(rows["offense_team_id"]).issubset(teams) or not set(players["team_id"]).issubset(
        teams
    ):
        raise ValueError(f"{game_id}: unexpected team")
    if rows["points"].null_count() or players["pts"].null_count():
        raise ValueError(f"{game_id}: missing point values")
    points = _events(events, game["home_team_id"], game["away_team_id"])
    official = Counter()
    for t, p, value in players.select("team_id", "player_id", "pts").iter_rows():
        if (t, p) in official or p is None:
            raise ValueError(f"{game_id}: duplicate or missing player")
        official[t, p] = value
    result = {}
    for side in ("home", "away"):
        tid = game[f"{side}_team_id"]
        target = game[f"{side}_pts"]
        logged = team.filter(pl.col("team_id") == tid)["pts"].item()
        subtotal = sum(v for (t, _), v in official.items() if t == tid)
        if target is None or target != logged or target != subtotal:
            raise ValueError(f"{game_id}: team, player and schedule scores disagree")
        diff = {
            p: official[t, p] - points[t, p]
            for t, p in sorted(official.keys() | points.keys())
            if t == tid and official[t, p] != points[t, p]
        }
        compiled = rows.filter(pl.col("offense_team_id") == tid)
        event_score = sum(v for (t, _), v in points.items() if t == tid)
        score = compiled["points"].sum() if compiled.height else None
        result[side] = {
            "team_id": tid,
            "official": target,
            "possessions": score,
            "events": event_score if events.height else None,
            "events_minus_possessions": event_score - score
            if events.height and score is not None
            else None,
            "official_minus_events_by_player": diff if events.height else None,
        }
    return {"game_id": game_id, "plays": events.height, "rows": rows.height, **result}


def audit(root: Path, release: Path, year: int) -> list[dict]:
    """Read flat released files and the corresponding producer archive."""
    p = pl.read_parquet(release / f"nba_possessions_{year}.parquet")
    s = pl.read_parquet(release / f"nba_schedule_{year}.parquet")
    info = coverage(p, s)
    ids = info["missing_games"] + info["incomplete_games"]
    if not ids:
        return []

    def archive(kind: str, name: str) -> pl.DataFrame:
        path = root / kind / "parquet" / f"{name}_{year}.parquet"
        return pl.scan_parquet(path).filter(pl.col("game_id").is_in(ids)).collect()

    pbp = archive("pbp", "nba_play_by_play")
    team = archive("team_game_logs", "team_game_logs")
    player = archive("player_game_logs", "player_game_logs")
    return [trace_game(g, s, p, pbp, team, player) for g in ids]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path)
    parser.add_argument("years", type=int, nargs="+")
    parser.add_argument("--archive", type=Path, default=Path("nba_stats"))
    args = parser.parse_args()
    report = {y: audit(args.archive, args.release, y) for y in args.years}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
