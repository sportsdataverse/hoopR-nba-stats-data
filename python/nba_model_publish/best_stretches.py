"""Stage 15: every NBA player's rating over each run of one to five straight seasons.

``best-stretches`` writes one file, ``nba_best_stretches``: a row per player and window, from one plain
RAPM fit over all of the window's regular-season possessions (the model of sdv-py's
``nba_multiseason_rapm``, at the same league penalty) with a standard error. Regular seasons 1996-97 to
the last finished one; seasons are END years.

One pooled fit, not an average of single seasons: over every window of two to five seasons from 1997 to
2026 the pooled fit explained more of the points of the other half of the same games, 110 windows of 110
(ACC-2026-0471, 2026-12-25).

The fits run on per-season Gram matrices, so a season's possessions are read once and a window is a sum.
Inputs are the ``nba_stats_possessions``, ``nba_stats_schedules`` and ``nba_player_impact`` releases (the
last for names and for the check); no stats.nba.com call.

Every check runs before anything is uploaded (:func:`check`): unique keys, no nulls, and each one-season
window equal to the published ``rapm`` of that season.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
from nba_data_build.publish import upload_artifacts
from nba_data_build.reshape.io import RDS_CLASS
from scipy.sparse import csr_matrix
from sportsdataverse._rds import write_rds
from sportsdataverse.nba.nba_rapm import RAPM_PENALTY

from .centering import SHIFTS_STEM, as_built
from .refit_check import last_finished_season
from .release_inputs import fetch

TAG = "nba_best_stretches"
FIRST_SEASON = 1997
MAX_SEASONS = 5
#: A player is listed for a window with this many offensive possessions a season on average ...
MIN_POSS_PER_SEASON = 2000
#: ... and at least this many in every one of its seasons.
MIN_POSS_ANY_SEASON = 1000
KEY = ["n_seasons", "first_season", "player_id"]
#: Seasons whose published ``rapm`` is an older fit than today's possessions give (largest gap 0.59 and
#: 0.34 points, correlation 0.999, measured 2026-12-25). Every other season agrees to 1e-9.
OLDER_FIT = frozenset({1997, 2004})
TOLERANCE = 1e-6

_OFF = [f"off_player_{i}" for i in range(1, 6)]
_DEF = [f"def_player_{i}" for i in range(1, 6)]
_NOTES = (
    "Every NBA player's regular-season rating over each run of one to five straight seasons: one regularized "
    "plus-minus fit over all of the window's possessions, in points per 100, with a standard error. Zero is the "
    "league average over the window. Compare ratings within one n_seasons only: longer windows are pulled "
    "toward zero less. The typical standard error is 2.3 for one season and 1.4 for five, so the top places are close "
    "to ties. Seasons are "
    "END years. Built by hoopR-nba-stats-data/python/nba_model_publish best-stretches."
)


@dataclass
class Gram:
    """The sums a ridge fit needs, over offense columns then defense columns of ``pid``."""

    pid: np.ndarray
    xx: np.ndarray
    xy: np.ndarray
    x: np.ndarray
    n: int
    y: float
    yy: float


def season_gram(possessions: pl.DataFrame, schedule: pl.DataFrame) -> Gram:
    """One regular season's sums; possessions without ten players on the floor are left out."""
    games = schedule.filter(pl.col("season_type") == "regular-season").select("game_id").unique()
    if possessions.schema["game_id"] != games.schema["game_id"]:
        raise TypeError("game_id differs in type between the possessions and the schedule")
    poss = (
        possessions.select("game_id", "points", *_OFF, *_DEF)
        .join(games, on="game_id", how="semi")
        .drop_nulls(_OFF + _DEF)
    )
    if poss.is_empty():
        raise ValueError("no regular-season possession with ten players on the floor")
    ids = poss.select(_OFF + _DEF).to_numpy().astype(np.int64)
    pid = np.unique(ids)
    cols = np.searchsorted(pid, ids)
    cols[:, 5:] += len(pid)
    n = len(poss)
    y = poss["points"].to_numpy().astype(np.float64)
    design = csr_matrix(
        (np.ones(10 * n), cols.ravel(), np.arange(0, 10 * n + 1, 10)), shape=(n, 2 * len(pid))
    )
    return Gram(
        pid=pid,
        xx=(design.T @ design).toarray(),
        xy=design.T @ y,
        x=np.asarray(design.sum(axis=0)).ravel(),
        n=n,
        y=float(y.sum()),
        yy=float((y**2).sum()),
    )


def pool(seasons: list[Gram]) -> Gram:
    """The seasons' sums on one common list of players."""
    pid = np.unique(np.concatenate([g.pid for g in seasons]))
    size = len(pid)
    out = Gram(
        pid, np.zeros((2 * size, 2 * size)), np.zeros(2 * size), np.zeros(2 * size), 0, 0.0, 0.0
    )
    for g in seasons:
        at = np.searchsorted(pid, g.pid)
        at = np.concatenate([at, at + size])
        out.xx[np.ix_(at, at)] += g.xx
        out.xy[at] += g.xy
        out.x[at] += g.x
        out.n += g.n
        out.y += g.y
        out.yy += g.yy
    return out


def fit(window: Gram, penalty: float) -> dict[str, np.ndarray]:
    """Plain RAPM of one window, points per 100 possessions.

    ``rating`` / ``o_rating`` / ``d_rating`` are centred so the possession-weighted league average is zero
    (positive defense is good). ``raw`` is the uncentred total, what ``nba_player_impact.rapm`` holds.
    """
    size = len(window.pid)
    xx = window.xx - np.outer(window.x, window.x) / window.n
    xy = window.xy - window.x * window.y / window.n
    ridge = xx + penalty * np.eye(2 * size)
    inverse = np.linalg.inv(ridge)
    coef = np.linalg.solve(ridge, xy)
    off_poss, def_poss = window.x[:size], window.x[size:]
    off, deff = 100 * coef[:size], -100 * coef[size:]
    o = off - (off * off_poss).sum() / off_poss.sum()
    d = deff - (deff * def_poss).sum() / def_poss.sum()
    noise = (window.yy - window.y**2 / window.n - xy @ coef) / window.n
    i = np.arange(size)
    diag = np.diag(inverse)
    variance = noise * (diag[:size] + diag[size:] - 2 * inverse[i, i + size])
    return {
        "raw": off + deff,
        "rating": o + d,
        "o_rating": o,
        "d_rating": d,
        "rating_se": 100 * np.sqrt(variance),
        "off_poss": off_poss,
        "def_poss": def_poss,
    }


def build(
    grams: dict[int, Gram], names: pl.DataFrame, *, penalty: float = RAPM_PENALTY["00"]
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """``(table, single)``: the published table, and every one-season fit for the check.

    Args:
        grams: season END year -> :func:`season_gram`, with no gap between the years.
        names: ``player_id`` (Int64), ``player_name``.
        penalty: the ridge penalty.
    """
    years = sorted(grams)
    if years != list(range(years[0], years[-1] + 1)):
        raise ValueError(f"seasons have a gap: {years}")
    frames, single = [], []
    for length in range(1, MAX_SEASONS + 1):
        for first in range(years[0], years[-1] - length + 2):
            seasons = [grams[y] for y in range(first, first + length)]
            window = pool(seasons)
            f = fit(window, penalty)
            by_season = np.zeros((length, len(window.pid)))
            for row, g in enumerate(seasons):
                by_season[row, np.searchsorted(window.pid, g.pid)] = g.x[: len(g.pid)]
            frame = pl.DataFrame(
                {
                    "n_seasons": length,
                    "first_season": first,
                    "last_season": first + length - 1,
                    "player_id": window.pid,
                    **{c: f[c] for c in ("rating", "o_rating", "d_rating", "rating_se")},
                    "off_poss": f["off_poss"].astype(np.int64),
                    "def_poss": f["def_poss"].astype(np.int64),
                    "min_season_poss": by_season.min(axis=0).astype(np.int64),
                },
                schema_overrides={
                    c: pl.Int64 for c in ("n_seasons", "first_season", "last_season", "player_id")
                },
            )
            if length == 1:
                single.append(
                    frame.select(season="first_season", player_id="player_id", raw=f["raw"])
                )
            frames.append(
                frame.filter(
                    pl.col("off_poss") >= MIN_POSS_PER_SEASON * length,
                    pl.col("min_season_poss") >= MIN_POSS_ANY_SEASON,
                )
            )
    if names.schema["player_id"] != pl.Int64:
        raise TypeError("names.player_id must be Int64")
    rank = pl.col("rating").rank("min", descending=True)
    table = (
        pl.concat(frames)
        .join(names, on="player_id", how="left")
        .with_columns(
            decade=pl.col("last_season") // 10 * 10,
            rating_rank=rank.over("n_seasons").cast(pl.Int64),
            window_rank=rank.over("n_seasons", "first_season").cast(pl.Int64),
            player_best=pl.col("rating") == pl.col("rating").max().over("n_seasons", "player_id"),
        )
        .select(
            "n_seasons",
            "first_season",
            "last_season",
            "decade",
            "player_id",
            "player_name",
            "rating",
            "o_rating",
            "d_rating",
            "rating_se",
            "off_poss",
            "def_poss",
            "min_season_poss",
            "rating_rank",
            "window_rank",
            "player_best",
        )
        .sort("n_seasons", "rating_rank", "first_season", "player_id")
    )
    return table, pl.concat(single)


def check(table: pl.DataFrame, single: pl.DataFrame, impact: pl.DataFrame) -> dict[str, Any]:
    """The card's numbers; raises ``ValueError`` naming every check that failed.

    ``impact`` holds the published ``season``, ``player_id`` and ``rapm`` of the regular seasons.
    """
    problems = []
    if nulls := [c for c in table.columns if table[c].null_count()]:
        problems.append(f"nulls in {nulls}")
    if dup := table.height - table.n_unique(KEY):
        problems.append(f"{dup} duplicate keys")
    if impact.schema["player_id"] != single.schema["player_id"]:
        raise TypeError("player_id differs in type between the fits and nba_player_impact")
    gap = (
        single.join(impact, on=["season", "player_id"], how="full", coalesce=True)
        .group_by("season")
        .agg(
            unmatched=(pl.col("raw").is_null() | pl.col("rapm").is_null()).sum(),
            gap=(pl.col("raw") - pl.col("rapm")).abs().max(),
        )
        .sort("season")
    )
    for season, unmatched, worst in gap.iter_rows():
        if season not in OLDER_FIT and (unmatched or worst is None or worst > TOLERANCE):
            problems.append(
                f"{season}: off the published rapm by {worst}, {unmatched} players unmatched"
            )
    if problems:
        raise ValueError("best-stretches: " + "; ".join(problems))
    return {
        "rows": table.height,
        "players": table["player_id"].n_unique(),
        "windows": table.group_by("n_seasons").len().sort("n_seasons").rows(),
        "largest_gap_to_published_rapm": {str(s): g for s, _, g in gap.iter_rows()},
    }


def published_rapm(
    files: Iterable[Path], shifts: Callable[[int], pl.DataFrame]
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """``(names, impact)`` from the published season files: each player's latest name, and ``rapm``.

    The windows are checked against ``rapm`` as built, so a centered season gets its league average
    back (``centering.as_built``); *shifts* is ``season -> that season's shifts file``.
    """
    read = ["season", "season_type", "player_id", "player_name"]
    read += ["o_rapm", "d_rapm", "rapm", "off_poss", "def_poss"]
    impact = pl.concat(
        as_built(pl.read_parquet(p, columns=read), shifts).with_columns(
            pl.col("season", "player_id").cast(pl.Int64)
        )
        for p in files
    ).filter(pl.col("season_type") == "Regular Season")
    names = (
        impact.drop_nulls("player_name")
        .sort("season")
        .group_by("player_id")
        .agg(pl.col("player_name").last())
    )
    return names, impact.select("season", "player_id", "rapm")


def load(inputs: Path, repo: str, last: int) -> tuple[dict[int, Gram], pl.DataFrame, pl.DataFrame]:
    """``(grams, names, impact)`` from the releases, through a download folder."""
    years = range(FIRST_SEASON, last + 1)
    poss = fetch(
        repo, "nba_stats_possessions", [f"nba_possessions_{y}.parquet" for y in years], inputs
    )
    sched = fetch(repo, "nba_stats_schedules", [f"nba_schedule_{y}.parquet" for y in years], inputs)
    imp = fetch(
        repo, "nba_player_impact", [f"nba_player_impact_{y}.parquet" for y in years], inputs
    )
    grams = {
        y: season_gram(
            pl.read_parquet(p, columns=["game_id", "points", *_OFF, *_DEF]), pl.read_parquet(s)
        )
        for y, p, s in zip(years, poss, sched)
    }

    def shifts(season: int) -> pl.DataFrame:
        (path,) = fetch(repo, "nba_player_impact", [f"{SHIFTS_STEM}_{season}.parquet"], inputs)
        return pl.read_parquet(path)

    return grams, *published_rapm(imp, shifts)


def run(args: Any) -> int:
    """CLI body of ``nba_model_publish best-stretches``."""
    now = dt.datetime.now(dt.timezone.utc)
    last = args.last_season or last_finished_season(now.date())
    out = Path(args.out) / TAG
    out.mkdir(parents=True, exist_ok=True)
    grams, names, impact = load(Path(args.inputs), args.repo, last)
    table, single = build(grams, names)
    card = {
        "dataset": TAG,
        "producer": "hoopR-nba-stats-data/python/nba_model_publish best-stretches",
        "seasons": [FIRST_SEASON, last],
        "penalty": RAPM_PENALTY["00"],
        "min_poss_per_season": MIN_POSS_PER_SEASON,
        "min_poss_any_season": MIN_POSS_ANY_SEASON,
        **check(table, single, impact),
        "built_at": now.isoformat(timespec="seconds"),
    }
    table.write_parquet(out / f"{TAG}.parquet")
    table.write_csv(out / f"{TAG}.csv")
    write_rds(table, out / f"{TAG}.rds", cls=list(RDS_CLASS))
    (out / f"{TAG}_card.json").write_text(json.dumps(card, indent=2), encoding="utf-8")
    print(f"{TAG}: {card['rows']} rows, {card['players']} players, seasons {FIRST_SEASON}-{last}")
    return publish(out, TAG, _NOTES, args)


def publish(out: Path, tag: str, notes: str, args: Any) -> int:
    """Upload everything in ``out`` (data first, the card last); a dry run only lists it."""
    if not (args.publish or args.dry_run):
        print(f"publish: skipped -> {out} (pass --publish or --dry-run)")
        return 0
    for pattern, exts in (("*.parquet", ("parquet", "rds", "csv")), ("*_card.json", ("json",))):
        res = upload_artifacts(
            out, tag, args.repo, pattern=pattern, exts=exts, notes=notes, dry_run=args.dry_run
        )
        verb = "would upload" if args.dry_run else "sent"
        print(f"publish: {verb} {res['files']} -> {args.repo}:{tag}")
        if res["failed"]:
            print(f"publish: failed: {res['failed']}")
            return 1
    return 0
