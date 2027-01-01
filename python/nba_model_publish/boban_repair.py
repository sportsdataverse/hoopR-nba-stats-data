"""One-time repair: BOBAN and the rank minimums in the published ``nba_player_impact`` files (ACC-2026-0426).

Until 2027-01-05 BOBAN filtered each player's seasons of plain RAPM, reading RAPM as skill plus noise that
shrinks with playing time. RAPM is a ridge rating, already pulled toward zero for players with few possessions,
so the fit gave earlier seasons no weight and BOBAN came back as the season's own RAPM: 99.7% of 12,150
player-seasons within 0.01. It is now the joint filter of :mod:`~nba_model_publish.boban_joint`.

The ranks and percentiles of SPM, BPM and adjusted RAPM move to those ratings' own minimum samples in the same
publish (:mod:`~nba_model_publish.impact_ranks`), and so do their league averages.

Refitting the seasons would move every other column too, so this changes the three BOBAN columns with their sample
sizes, ranks and percentiles, the ranks and percentiles of SPM, BPM and adjusted RAPM, the rows of both in the
league-averages file, and the card, and nothing else. A season's BOBAN uses the released possessions and published
box priors up to it and no later ones, as the build does.

Each season is checked before anything is written: the published BOBAN has to be what the old filter gives from
the same published ratings and ages. A file that already holds the new numbers is left alone and anything
else stops the run, so a repair that was cut off is finished by running it again, with a new ``--out``. The publish
floors then run on every season, and the card records them: one of them reads BOBAN.

    python -m nba_model_publish.boban_repair --out out/boban --dry-run
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
from pathlib import Path
from typing import Callable

import polars as pl
from nba_data_build.publish import _gh_runner, _release_digests, _sha256, upload_artifacts
from sportsdataverse.nba import nba_darko, nba_player_ages

from .boban_joint import BOBAN_COLS, BOBAN_NOTE, Possessions, rate, released_possessions
from .builders import CARD_NAME, FIRST_SEASON, _season_str, _store_only, carry_forward
from .gates import check_publish_floors
from .impact_ranks import MIN_N, RANK_COLS, impact_context, impact_league_averages
from .release_inputs import fetch
from .war_halving import _write

TAG = "nba_player_impact"
RAW_STORE = "https://raw.githubusercontent.com/sportsdataverse/hoopR-nba-stats-raw/main/nba_stats/json"
#: How far a published value may sit from the one computed again: the old filter's fit stops at slightly different
#: points from one version of the optimizer's libraries to the next, and the season under way gains games.
TOLERANCE = 0.1
#: ``ages_of(season)`` -> ``player_id, age`` of a season, by END year.
Ages = Callable[[int], pl.DataFrame]


def store_ages(raw_store_dir: str) -> Ages:
    """The ages the impact build reads, from the committed raw store."""
    read = _store_only("leaguedashplayerbiostats", raw_store_dir, label="boban")
    return lambda season: nba_player_ages(_season_str(season - 1), fetch=read)


def old_boban(panel: pl.DataFrame, ages: pl.DataFrame, season: int) -> pl.DataFrame:
    """One season's BOBAN as published before 2027-01-05, from the seasons in ``panel``."""
    return nba_darko(panel, ages).filter(pl.col("last_season") == season).select(
        "player_id", *[pl.col(c.removeprefix("boban_")).alias(c) for c in BOBAN_COLS]
    )


def gap(impact: pl.DataFrame, columns: pl.DataFrame) -> float:
    """The largest distance between a file's BOBAN and ``columns``; infinite when a value is on one side only."""
    both = impact.select("player_id", *BOBAN_COLS).join(columns, on="player_id", how="left", suffix="_right")
    worst = 0.0
    for c in BOBAN_COLS:
        if (both[c].is_null() != both[f"{c}_right"].is_null()).any():
            return float("inf")
        worst = max(worst, both.select((pl.col(c) - pl.col(f"{c}_right")).abs().max()).item() or 0.0)
    return worst


def same(a: pl.DataFrame, b: pl.DataFrame) -> bool:
    """Equal in shape, names and text, and in numbers to twelve digits (sums run in another order)."""
    if a.columns != b.columns or a.height != b.height:
        return False
    for c in a.columns:
        if a[c].dtype.is_float():
            apart = ((a[c] - b[c]).abs() > 1e-12 * a[c].abs().clip(1.0)).any()
            if apart or not a[c].is_null().equals(b[c].is_null()):
                return False
        elif not a[c].equals(b[c]):
            return False
    return True


def replaced(impact: pl.DataFrame, columns: pl.DataFrame) -> pl.DataFrame:
    """``impact`` with the BOBAN columns of ``columns``, every other column as it was."""
    joined = impact.drop(BOBAN_COLS).join(columns, on="player_id", how="left", maintain_order="left")
    return joined.select(impact.columns)


def ranked(table: pl.DataFrame, impact: pl.DataFrame) -> pl.DataFrame:
    """``table`` with its ranks made again; only BOBAN's and the :data:`RANK_COLS` may differ from ``impact``."""
    fixed = impact_context(table).select(impact.columns)
    others = [c for c in impact.columns if not c.startswith("boban_") and c not in RANK_COLS]
    if not fixed.select(others).equals(impact.select(others)):
        raise ValueError("a column other than BOBAN's and the re-ranked ratings' changed")
    return fixed


def repair(seasons: list[int], published: Path, out: Path, ages_of: Ages, possessions_of: Possessions) -> list[int]:
    """Write the season and league-averages files that need the repair; the seasons with a repaired file."""
    card = json.loads((published / CARD_NAME).read_text(encoding="utf-8"))
    rows = {int(row["season"]): row for row in card["seasons"]}
    belief = None
    panels: list[pl.DataFrame] = []
    ages: list[pl.DataFrame] = []
    done = []
    for season in range(FIRST_SEASON, max(seasons) + 1):
        path = published / f"{TAG}_{season}.parquet"
        impact = pl.read_parquet(path)
        tag = pl.lit(season, dtype=pl.Int64).alias("season")
        panels.append(carry_forward(impact)[1].with_columns(tag))
        ages.append(ages_of(season).with_columns(tag))
        panel_ages = pl.concat(ages)
        box_prior = impact.filter(pl.col("season_type") == "Regular Season")
        new, belief = rate(possessions_of(season), box_prior, panel_ages, season, belief)
        if season == FIRST_SEASON or season not in seasons:
            continue
        right = gap(impact, new) <= TOLERANCE
        if not right:
            was = gap(impact, old_boban(pl.concat(panels), panel_ages, season))
            if was > TOLERANCE:
                raise ValueError(f"{season}: BOBAN is neither the old filter's nor the new one ({was:.3f})")
        fixed = ranked(impact if right else replaced(impact, new), impact)
        finished = fixed.equals(impact)
        if not finished:
            # An interrupted repair leaves a right file beside the old card. Any other mismatch is not ours.
            sha = rows[season].get("alignment", {}).get("sha256", {}).get(path.name)
            if sha and f"sha256:{sha}" != _sha256(path):
                raise ValueError(f"{season}: the file is not the one the model card describes")
        averages_path = published / f"{TAG}_league_averages_{season}.parquet"
        averages = pl.read_parquet(averages_path)
        fixed_averages = impact_league_averages(fixed)
        others = ~(pl.col("metric").str.starts_with("boban_") | pl.col("metric").is_in(list(MIN_N)))
        if not same(fixed_averages.filter(others), averages.filter(others)):
            raise ValueError(f"{season}: a league average other than BOBAN's and the re-ranked ratings' changed")
        if finished and same(fixed_averages, averages):
            print(f"{season}: already right", flush=True)
            continue
        if not finished:
            _write(fixed, out / path.stem)
        _write(fixed_averages, out / averages_path.stem)
        moved = (fixed["boban_filtered_skill"] - impact["boban_filtered_skill"]).abs().mean()
        ranks = " ".join(f"{m} {impact[f'{m}_rank'].count()}->{fixed[f'{m}_rank'].count()}" for m in MIN_N)
        print(f"{season}: {fixed.height} rows, BOBAN moves {moved or 0.0:.2f} points on average", flush=True)
        print(f"{season}: players ranked {ranks}", flush=True)
        done.append(season)
    return done


def finished_card(tree: Path, seasons: list[int]) -> None:
    """Run the publish floors on the files in ``tree`` and bring its card up to date with them."""
    path = tree / CARD_NAME
    before = json.loads(path.read_text(encoding="utf-8"))
    check_publish_floors(tree, seasons)
    card = json.loads(path.read_text(encoding="utf-8"))
    gates = card["publish_gates"]
    gates["full_history_gates_as_of"] = before["publish_gates"].get("full_history_gates_as_of")
    card["models"]["darko"] = BOBAN_NOTE
    for row in card["seasons"]:
        hashes, name = row.get("alignment", {}).get("sha256", {}), f"{TAG}_{row['season']}.parquet"
        if name in hashes:
            hashes[name] = _sha256(tree / name).removeprefix("sha256:")
    # A second run over repaired files changes nothing, the time of the gates included.
    if card == before:
        path.write_text(json.dumps(before, indent=2), encoding="utf-8")
        return
    gates["full_history_gates_as_of"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    path.write_text(json.dumps(card, indent=2), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--out", type=Path, required=True, help="a new or empty directory")
    parser.add_argument("--repo", default="sportsdataverse/sportsdataverse-data")
    parser.add_argument("--raw-store-dir", default=RAW_STORE)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--publish", action="store_true")
    mode.add_argument("--dry-run", action="store_true", help="list the uploads")
    args = parser.parse_args(argv)
    # Files left by an earlier run would be repaired, or uploaded, in place of what the release holds now.
    if args.out.exists() and any(args.out.iterdir()):
        parser.error(f"--out {args.out} is not empty")

    before = _release_digests(TAG, args.repo, _gh_runner)
    fetch(args.repo, TAG, [CARD_NAME], args.out / "published")
    published = args.out / "published" / TAG
    card = json.loads((published / CARD_NAME).read_text(encoding="utf-8"))
    seasons = sorted(int(row["season"]) for row in card["seasons"])
    if seasons != list(range(FIRST_SEASON, max(seasons) + 1)):
        raise SystemExit(f"the card lists {seasons}: every season since {FIRST_SEASON} is needed")
    names = [f"{TAG}_{part}{s}.parquet" for s in seasons for part in ("", "league_averages_")]
    fetch(args.repo, TAG, names, args.out / "published")
    out = args.out / "files"
    out.mkdir(parents=True, exist_ok=True)
    done = repair(seasons, published, out, store_ages(args.raw_store_dir), released_possessions(args.repo))
    # What the release holds afterwards, for the repository's copy: also the seasons that were already right.
    tree = args.out / "tree"
    tree.mkdir()
    for name in [CARD_NAME, *names]:
        shutil.copy(out / name if (out / name).is_file() else published / name, tree)
    finished_card(tree, seasons)
    if (tree / CARD_NAME).read_bytes() != (published / CARD_NAME).read_bytes():
        shutil.copy(tree / CARD_NAME, out)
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
