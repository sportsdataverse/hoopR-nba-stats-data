"""One-time repair: halve ``war`` in the published ``nba_player_impact`` files (ACC-2026-0643).

Until 2026-12-25 the builder handed ``nba_war`` the offensive plus the defensive possessions. A net
rating per 100 counts each possession once, so every published ``war`` is exactly twice the right one:
the 2025-26 players summed to 1,580 wins above replacement in a season of 1,230 games.

Refitting the seasons would move every other column too, so this changes ``war`` in the season file and
the ``war`` rows of its league-averages file, and nothing else. The ranks and percentiles stay right:
the factor is the same for every player.

Each season is checked before anything is written. The right ``war`` is computed again from the file's
own ratings and possessions and the published team game logs; the published column has to be twice that,
row by row (:func:`factor`). A season that is already right is left alone, so a second run is harmless,
and anything else stops the run.

    python -m nba_model_publish.war_halving --seasons 1997:2027 --out out/war --dry-run
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import polars as pl
from nba_data_build.publish import _gh_runner, _release_digests, upload_artifacts
from nba_data_build.reshape.io import RDS_CLASS
from sportsdataverse._rds import write_rds
from sportsdataverse.nba.nba_war import calibrate_pts_per_win

from .builders import CARD_NAME, DEFAULT_REPLACEMENT_LEVEL, WAR_NOTE, _team_season, player_war
from .cli import _parse_seasons
from .release_inputs import fetch

TAG = "nba_player_impact"
LOGS_TAG = "nba_stats_team_game_logs"
TOLERANCE = 1e-9


def factor(impact: pl.DataFrame, team_logs: pl.DataFrame) -> float:
    """What the published ``war`` is a multiple of: 2.0 before the repair, 1.0 after it.

    Raises:
        ValueError: the rows don't share one factor, or it is neither 1 nor 2.
    """
    regular = team_logs.filter(pl.col("season_type") == "regular-season")
    # A player has a row for each season type, so the row number is the key here.
    right = player_war(
        impact.drop("player_id").with_row_index("player_id"),
        replacement_level=DEFAULT_REPLACEMENT_LEVEL,
        pts_per_win=calibrate_pts_per_win(_team_season(regular)),
    ).sort("player_id")["war"]
    for f in (2.0, 1.0):
        gap = (impact["war"] - f * right).abs().max()
        if gap is not None and gap <= TOLERANCE:
            return f
    raise ValueError("war is neither the right number nor twice it")


def halve(impact: pl.DataFrame, averages: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Both frames with ``war`` halved and every other value untouched."""
    is_war = pl.col("metric") == "war"
    return (
        impact.with_columns(pl.col("war") / 2),
        averages.with_columns(
            pl.when(is_war).then(pl.col(c) / 2).otherwise(pl.col(c)).alias(c)
            for c in ("mean", "median", "sd")
        ),
    )


def _write(frame: pl.DataFrame, stem: Path) -> None:
    frame.write_parquet(stem.with_suffix(".parquet"))
    frame.write_csv(stem.with_suffix(".csv"))
    write_rds(frame, stem.with_suffix(".rds"), cls=list(RDS_CLASS))


def repair(seasons: list[int], published: Path, out: Path) -> list[int]:
    """Write the repaired files and card of every season that needs it; the seasons written."""
    card = json.loads((published / TAG / CARD_NAME).read_text(encoding="utf-8"))
    rows = {int(r["season"]): r for r in card["seasons"]}
    done = []
    for season in seasons:
        name = f"{TAG}_{season}.parquet"
        path = published / TAG / name
        hashes = rows[season].get("alignment", {}).get("sha256", {})
        if hashes and hashes[name] != hashlib.sha256(path.read_bytes()).hexdigest():
            raise ValueError(f"{season}: the file is not the one the model card describes")
        impact = pl.read_parquet(path)
        averages = pl.read_parquet(published / TAG / f"{TAG}_league_averages_{season}.parquet")
        logs = pl.read_parquet(published / LOGS_TAG / f"team_game_logs_{season}.parquet")
        if factor(impact, logs) == 1.0:
            print(f"{season}: already right")
            continue
        fixed, fixed_averages = halve(impact, averages)
        if factor(fixed, logs) != 1.0:
            raise ValueError(f"{season}: still wrong after the repair")
        _write(fixed, out / f"{TAG}_{season}")
        _write(fixed_averages, out / f"{TAG}_league_averages_{season}")
        if hashes:
            hashes[name] = hashlib.sha256((out / name).read_bytes()).hexdigest()
        total = [f.filter(pl.col("season_type") == "Regular Season")["war"].sum() for f in (impact, fixed)]
        print(f"{season}: {fixed.height} rows, regular-season war {total[0]:,.0f} -> {total[1]:,.0f}")
        done.append(season)
    if done:
        card["models"]["war"] = WAR_NOTE.format(replacement_level=DEFAULT_REPLACEMENT_LEVEL)
        (out / CARD_NAME).write_text(json.dumps(card, indent=2), encoding="utf-8")
    return done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--seasons", type=_parse_seasons, required=True, help="END years, e.g. 1997:2027")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repo", default="sportsdataverse/sportsdataverse-data")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--publish", action="store_true")
    mode.add_argument("--dry-run", action="store_true", help="list the uploads")
    args = parser.parse_args(argv)

    before = _release_digests(TAG, args.repo, _gh_runner)
    published = args.out / "published"
    names = [f"{TAG}_{part}{s}.parquet" for s in args.seasons for part in ("", "league_averages_")]
    fetch(args.repo, TAG, [CARD_NAME, *names], published)
    fetch(args.repo, LOGS_TAG, [f"team_game_logs_{s}.parquet" for s in args.seasons], published)
    out = args.out / "files"
    out.mkdir(parents=True, exist_ok=True)
    done = repair(args.seasons, published, out)
    if not done or not (args.publish or args.dry_run):
        print(f"repaired {len(done)} seasons -> {out}; nothing uploaded")
        return 0
    if _release_digests(TAG, args.repo, _gh_runner) != before:
        raise SystemExit("the release changed while the files were built: run again")
    # Data first, the card last: a card never names files that did not arrive.
    for pattern, exts in (("*.parquet", ("parquet", "rds", "csv")), ("*_card.json", ("json",))):
        res = upload_artifacts(out, TAG, args.repo, pattern=pattern, exts=exts, dry_run=args.dry_run)
        print(f"{'would upload' if args.dry_run else 'uploaded'} {len(res['files'])} files -> {args.repo}:{TAG}")
        if res["failed"]:
            print(f"failed: {res['failed']}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
