"""One-time repair: halve ``war`` in the published ``nba_player_impact`` files (ACC-2026-0643).

Until 2026-12-25 the builder handed ``nba_war`` the offensive plus the defensive possessions. A net
rating per 100 counts each possession once, so every published ``war`` is exactly twice the right one:
the 2025-26 players summed to 1,580 wins above replacement in a season of 1,230 games.

Refitting the seasons would move every other column too, so this changes ``war`` in the season file and
the ``war`` rows of its league-averages file, and nothing else. The ranks and percentiles stay right:
the factor is the same for every player.

Each season is checked before anything is written. The right ``war`` is computed again from the file's
own ratings and possessions and the published team game logs; the published column has to be twice that,
row by row (:func:`factor`), and the averages are checked against the season file. A file that is already
right is left alone and anything else stops the run, so a repair that was cut off is finished by running it
again, with a new ``--out``.

    python -m nba_model_publish.war_halving --seasons 1997:2027 --out out/war --dry-run
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import polars as pl
from nba_data_build.publish import _gh_runner, _release_digests, _sha256, upload_artifacts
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


def averages_factor(fixed: pl.DataFrame, averages: pl.DataFrame) -> float:
    """What the ``war`` rows of the averages file are a multiple of, given the right season file.

    The two files upload one after the other, so an interrupted run can leave them at different factors.

    Raises:
        ValueError: the rows are not the season's averages, nor twice them.
    """
    stats, war = ["mean", "median", "sd"], pl.col("war")
    category = pl.lit("player_impact_") + pl.col("season_type").str.to_lowercase().str.replace_all(" ", "_")
    right = (
        fixed.filter(war.is_finite())
        .group_by(category.alias("category"))
        .agg(mean=war.mean(), median=war.median(), sd=war.std(), n=pl.len().cast(pl.Int64))
    )
    rows = averages.filter(pl.col("metric") == "war")
    both = rows.join(right, on=["category", "n"], suffix="_right")
    if both.height and both.height == right.height == rows.height:
        for f in (2.0, 1.0):
            gaps = both.select((pl.col(c) - f * pl.col(f"{c}_right")).abs().max() for c in stats)
            if max(gaps.row(0)) <= TOLERANCE:
                return f
    raise ValueError("the averages are neither the season's nor twice them")


def _write(frame: pl.DataFrame, stem: Path) -> None:
    frame.write_parquet(stem.with_suffix(".parquet"))
    frame.write_csv(stem.with_suffix(".csv"))
    write_rds(frame, stem.with_suffix(".rds"), cls=list(RDS_CLASS))


def repair(seasons: list[int], published: Path, out: Path) -> list[int]:
    """Write the files that need the repair, and the card if it changes; the seasons with a repaired file."""
    published_card = (published / TAG / CARD_NAME).read_text(encoding="utf-8")
    card = json.loads(published_card)
    rows = {int(r["season"]): r for r in card["seasons"]}
    done = []
    for season in seasons:
        path = published / TAG / f"{TAG}_{season}.parquet"
        averages_path = published / TAG / f"{TAG}_league_averages_{season}.parquet"
        impact, averages = pl.read_parquet(path), pl.read_parquet(averages_path)
        logs = pl.read_parquet(published / LOGS_TAG / f"team_game_logs_{season}.parquet")
        hashes = rows[season].get("alignment", {}).get("sha256", {})
        described = not hashes or f"sha256:{hashes[path.name]}" == _sha256(path)
        was = factor(impact, logs)
        # An interrupted repair leaves a right file beside the old card. Any other mismatch is not ours.
        if not described and was != 1.0:
            raise ValueError(f"{season}: the file is not the one the model card describes")
        fixed = impact.with_columns(pl.col("war") / was)
        if factor(fixed, logs) != 1.0:
            raise ValueError(f"{season}: still wrong after the repair")
        averages_was = averages_factor(fixed, averages)
        if was != 1.0:
            _write(fixed, out / path.stem)
        if averages_was != 1.0:
            is_war = pl.col("metric") == "war"
            halved = averages.with_columns(
                pl.when(is_war).then(pl.col(c) / averages_was).otherwise(pl.col(c)).alias(c)
                for c in ("mean", "median", "sd")
            )
            _write(halved, out / averages_path.stem)
        if hashes:
            final = out / path.name if was != 1.0 else path
            hashes[path.name] = _sha256(final).removeprefix("sha256:")
        if was == averages_was == 1.0:
            print(f"{season}: already right")
            continue
        total = [f.filter(pl.col("season_type") == "Regular Season")["war"].sum() for f in (impact, fixed)]
        print(f"{season}: {fixed.height} rows, regular-season war {total[0]:,.0f} -> {total[1]:,.0f}")
        done.append(season)
    card["models"]["war"] = WAR_NOTE.format(replacement_level=DEFAULT_REPLACEMENT_LEVEL)
    if card != json.loads(published_card):
        (out / CARD_NAME).write_text(json.dumps(card, indent=2), encoding="utf-8")
    return done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--seasons", type=_parse_seasons, required=True, help="END years, e.g. 1997:2027")
    parser.add_argument("--out", type=Path, required=True, help="a new or empty directory")
    parser.add_argument("--repo", default="sportsdataverse/sportsdataverse-data")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--publish", action="store_true")
    mode.add_argument("--dry-run", action="store_true", help="list the uploads")
    args = parser.parse_args(argv)
    # Files left by an earlier run would be repaired, or uploaded, in place of what the release holds now.
    if args.out.exists() and any(args.out.iterdir()):
        parser.error(f"--out {args.out} is not empty")

    before = _release_digests(TAG, args.repo, _gh_runner)
    published = args.out / "published"
    names = [f"{TAG}_{part}{s}.parquet" for s in args.seasons for part in ("", "league_averages_")]
    fetch(args.repo, TAG, [CARD_NAME, *names], published)
    fetch(args.repo, LOGS_TAG, [f"team_game_logs_{s}.parquet" for s in args.seasons], published)
    out = args.out / "files"
    out.mkdir(parents=True, exist_ok=True)
    done = repair(args.seasons, published, out)
    # What the release holds afterwards, for the repository's copy: also the seasons that were already right.
    tree = args.out / "tree"
    tree.mkdir()
    for name in [CARD_NAME, *names]:
        shutil.copy(out / name if (out / name).is_file() else published / TAG / name, tree)
    print(f"{len(done)} seasons to repair, card {'changes' if (out / CARD_NAME).is_file() else 'unchanged'}")
    if not (args.publish or args.dry_run):
        print(f"nothing uploaded -> {out}")
        return 0
    if _release_digests(TAG, args.repo, _gh_runner) != before:
        raise SystemExit("the release changed while the files were built: run again")
    # Data first, the card last: a card never names files that did not arrive.
    for pattern, exts in (("*.parquet", ("parquet", "rds", "csv")), ("*_card.json", ("json",))):
        if not any(out.glob(pattern)):
            continue
        if args.publish and pattern == "*_card.json":
            now = _release_digests(TAG, args.repo, _gh_runner) or {}
            if now.get(CARD_NAME) != before[CARD_NAME]:
                raise SystemExit("another publish replaced the card: run again")
        res = upload_artifacts(
            out, TAG, args.repo, seasons=done, pattern=pattern, exts=exts, dry_run=args.dry_run
        )
        print(f"{'would upload' if args.dry_run else 'uploaded'} {len(res['files'])} files -> {args.repo}:{TAG}")
        if res["failed"]:
            print(f"failed, run again to finish: {res['failed']}")
            return 1
    if args.publish:
        now = _release_digests(TAG, args.repo, _gh_runner) or {}
        if wrong := [p.name for p in sorted(tree.iterdir()) if now.get(p.name) != _sha256(p)]:
            print(f"the release does not hold what was checked here, run again: {wrong}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
