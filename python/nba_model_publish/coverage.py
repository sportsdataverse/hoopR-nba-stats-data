"""Identify the exact common playing dates for an NBA possession release."""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

import polars as pl
from sportsdataverse.nba.nba_player_factor_rapm import nba_factor_rapm_rows


def coverage(
    possessions: pl.DataFrame,
    schedule: pl.DataFrame,
    *,
    through: str | None = None,
) -> dict:
    """Compare completed regular games and possessions. Only full days count."""
    played = schedule.filter(pl.col("season_type") == "regular-season")
    if played["game_id"].n_unique() != played.height or played["game_id"].null_count():
        raise ValueError("missing or duplicate regular-season game ID")
    if played.filter(pl.col("home_pts").is_null() != pl.col("away_pts").is_null()).height:
        raise ValueError("incomplete final score")
    played = played.drop_nulls(["home_pts", "away_pts"])
    if played.is_empty() or played["game_date"].null_count():
        raise ValueError("expected dated regular games with final scores")
    # A game ID alone also matches a truncated capture. Check each team's
    # points independently, so swaps cannot cancel across the game.
    scores = possessions.group_by("game_id", "offense_team_id").agg(
        pl.col("points").sum().alias("points"),
        pl.col("points").null_count().alias("nulls"),
    )
    incomplete = set()
    for side in ("home", "away"):
        totals = played.join(
            scores,
            left_on=["game_id", f"{side}_team_id"],
            right_on=["game_id", "offense_team_id"],
            how="left",
        )
        bad = totals.filter(
            pl.col("points").is_null()
            | (pl.col("nulls") > 0)
            | (pl.col("points") != pl.col(f"{side}_pts"))
        )
        incomplete.update(bad["game_id"])
    dates = dict(played.select("game_id", "game_date").iter_rows())
    if through is not None:
        through = dt.date.fromisoformat(through).isoformat()
        if through not in dates.values():
            raise ValueError("cutoff must be a played date in this season")
    if possessions["game_id"].null_count():
        raise ValueError("missing possession game ID")
    observed = {g for g in possessions["game_id"].unique() if g.startswith("002")}
    end = through or max(dates.values())
    eligible = {g for g, day in dates.items() if day <= end}
    games = sorted(eligible & observed)
    return {
        "cutoff": end,
        "game_ids": games,
        "missing_games": sorted(eligible - observed),
        "incomplete_games": sorted(incomplete & eligible & observed),
        "unscheduled_games": sorted(observed - dates.keys()),
        "later_games": sorted(dates.keys() - eligible),
    }


def check_coverage(info: dict) -> None:
    excluded = {
        k: info[k]
        for k in ("missing_games", "incomplete_games", "unscheduled_games", "later_games")
        if info[k]
    }
    if excluded or not info["game_ids"]:
        raise ValueError(f"partial regular-season coverage: {excluded}")


def main() -> None:
    """Explain drift without making a common-date replay publishable."""
    from .alignment import compare
    from .centering import as_built, shifts_in

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("year", type=int)
    parser.add_argument("--through", required=True, help="last matched game date, YYYY-MM-DD")
    args = parser.parse_args()
    p, s, i = (
        pl.read_parquet(args.directory / f"nba_{stem}_{args.year}.parquet")
        for stem in ("possessions", "schedule", "player_impact")
    )
    if any(frame["season"].unique().to_list() != [args.year] for frame in (p, s, i)):
        raise ValueError("season mismatch")
    i = as_built(i, shifts_in(args.directory))  # a centered file is compared as it was built
    info = coverage(p, s, through=args.through)
    rows = nba_factor_rapm_rows(p, s, "regular-season")
    matched = rows.filter(pl.col("game_id").is_in(info["game_ids"]))
    print(
        json.dumps(
            {
                **info,
                "excluded_rows": rows.height - matched.height,
                "all_rows": compare(rows, i) if rows.height else None,
                "common_date": compare(matched, i) if matched.height else None,
            },
            indent=2,
            allow_nan=False,
        )
    )
    # This diagnostic intentionally cannot pass a partial release.
    check_coverage(info)


if __name__ == "__main__":
    main()
