"""League-average centering of the published ratings, per season, season type and side.

RAPM, adjusted RAPM, SPM, the box prior and the box-prior RAPM are published with a possession-weighted league
average that is not zero (offense runs about +0.3 points per 100 above it). The published file has that average
subtracted: offense by the ``off_poss``-weighted mean of the offense column, defense by the ``def_poss``-weighted
mean of the defense column, the total as the sum of the two. Each season type is centered on its own rows.

Centering is the last step before a file is written. Everything fitted in the build (``train_spm``, the carried
adjusted-RAPM prior, ``war``, the ranks and percentiles) reads the values before it, and every reader of a written
file gets them back with :func:`as_built`. What was subtracted is published beside each season file
(``nba_player_impact_shifts_{season}``), so ``centered + shift`` is the value before centering.

``war`` is not centered: it stays on the replacement level it was built on.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import polars as pl

#: rating -> (offense column, defense column, total column).
RATINGS: dict[str, tuple[str, str, str]] = {
    "rapm": ("o_rapm", "d_rapm", "rapm"),
    "adj_rapm": ("o_adj_rapm", "d_adj_rapm", "adj_rapm"),
    "spm": ("ospm", "dspm", "spm"),
    "box_prior": ("o_box_prior", "d_box_prior", "box_prior"),
    "reml_rapm": ("o_reml_rapm", "d_reml_rapm", "reml_rapm"),
}
#: Every column centering changes.
COLUMNS: tuple[str, ...] = tuple(c for cols in RATINGS.values() for c in cols)
KEYS = ["season", "season_type"]
SHIFT_COLUMNS = [*KEYS, "rating", "o_shift", "d_shift", "shift"]
SHIFT_SCHEMA = {
    "season": pl.Int64,
    "season_type": pl.Utf8,
    "rating": pl.Utf8,
    "o_shift": pl.Float64,
    "d_shift": pl.Float64,
    "shift": pl.Float64,
}
#: A written file counts as centered when its regular-season ``o_rapm`` averages this close to zero. Before
#: centering that average is +0.27 or more in every NBA season 1998-2027 and +0.17 or more in every WNBA season.
CENTERED_WITHIN = 1e-6
#: The league average left after centering must be this close to zero (gate G1).
ZERO_WITHIN = 1e-9
REGULAR = "Regular Season"
#: ``{SHIFTS_STEM}_{season}``: the file of league averages written beside each season file.
SHIFTS_STEM = "nba_player_impact_shifts"


def _weighted_mean(col: str, weight: str) -> pl.Expr:
    """Possession-weighted mean over the rows with a finite rating and possessions above zero."""
    ok = pl.col(col).is_finite() & (pl.col(weight).fill_null(0) > 0)
    w = pl.when(ok).then(pl.col(weight).cast(pl.Float64))
    return (pl.col(col) * w).sum() / w.sum()


def shifts(impact: pl.DataFrame) -> pl.DataFrame:
    """The league averages of ``impact``: one row per (season, season type, rating) that has a rated player.

    Args:
        impact: Player-impact rows with ``season``, ``season_type``, ``off_poss`` and ``def_poss``. A rating whose
            columns are absent is left out.

    Returns:
        :data:`SHIFT_COLUMNS`, sorted. ``shift`` is ``o_shift + d_shift``.

    Raises:
        ValueError: A group has rated players and no possessions to weight them by.
    """
    out = [pl.DataFrame(schema=SHIFT_SCHEMA)]
    for rating, (o, d, _total) in RATINGS.items():
        if o not in impact.columns:
            continue
        found = (
            impact.group_by(KEYS)
            .agg(
                o_shift=_weighted_mean(o, "off_poss"),
                d_shift=_weighted_mean(d, "def_poss"),
                rated=pl.col(o).is_finite().sum(),
            )
            .filter(pl.col("rated") > 0)
        )
        bad = found.filter(~(pl.col("o_shift").is_finite() & pl.col("d_shift").is_finite()))
        if bad.height:
            raise ValueError(
                f"centering: {rating} has rated players and no league average in {bad.select(KEYS).rows()}"
            )
        out.append(
            found.select(
                pl.col("season").cast(pl.Int64),
                "season_type",
                pl.lit(rating).alias("rating"),
                "o_shift",
                "d_shift",
                (pl.col("o_shift") + pl.col("d_shift")).alias("shift"),
            )
        )
    return pl.concat(out, how="vertical").sort("rating", *KEYS)


def _moved(impact: pl.DataFrame, by: pl.DataFrame, sign: float) -> pl.DataFrame:
    """``impact`` with ``sign`` times each group's shift added to its offense and defense, totals re-added."""
    out = impact
    for rating, (o, d, total) in RATINGS.items():
        if o not in impact.columns:
            continue
        one = by.filter(pl.col("rating") == rating).select(
            pl.col("season").cast(impact.schema["season"]),
            "season_type",
            _o="o_shift",
            _d="d_shift",
        )
        joined = out.join(one, on=KEYS, how="left")
        assert joined.height == out.height, (
            f"centering: the {rating} shifts repeat a season and season type"
        )
        lost = joined.filter(pl.col(o).is_finite() & pl.col("_o").is_null())
        if lost.height:
            raise ValueError(
                f"centering: no {rating} shift for {lost.select(KEYS).unique().rows()}"
            )
        out = (
            joined.with_columns(
                (pl.col(o) + sign * pl.col("_o").fill_null(0.0)).alias(o),
                (pl.col(d) + sign * pl.col("_d").fill_null(0.0)).alias(d),
            )
            .with_columns((pl.col(o) + pl.col(d)).alias(total))
            .drop("_o", "_d")
        )
    return out.select(impact.columns)


def center(impact: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """``impact`` with its league averages subtracted, and the averages.

    Args:
        impact: One or more seasons of player-impact rows, as built.

    Returns:
        ``(centered, shifts)``: the same rows and columns, in the same order, and :func:`shifts` of ``impact``.

    Raises:
        ValueError: An average left after centering is further than :data:`ZERO_WITHIN` from zero.
    """
    by = shifts(impact)
    centered = _moved(impact, by, -1.0)
    left = shifts(centered)
    worst = left.select(
        pl.max_horizontal(pl.col("o_shift").abs().max(), pl.col("d_shift").abs().max())
    ).item()
    if worst is not None and worst > ZERO_WITHIN:
        raise ValueError(f"centering: a league average of {worst:.3e} is left after centering")
    return centered, by


def is_centered(impact: pl.DataFrame) -> bool:
    """Whether a written file has been centered: its regular-season ``o_rapm`` averages zero.

    Rows without the columns that takes (``season``, ``season_type``, ``o_rapm``, ``off_poss``), or with no
    regular-season RAPM, count as not centered: :func:`center` always writes all four.
    """
    if not {"season", "season_type", "o_rapm", "off_poss"} <= set(impact.columns):
        return False
    rows = impact.filter(pl.col("season_type") == REGULAR)
    if not rows["o_rapm"].is_finite().any():
        return False
    means = rows.group_by("season").agg(m=_weighted_mean("o_rapm", "off_poss"))["m"]
    near = means.abs() <= CENTERED_WITHIN
    if near.any() and not near.all():
        raise ValueError("centering: some seasons of these rows are centered and some are not")
    return bool(near.all())


def shifts_in(folder: Path) -> Callable[[int], pl.DataFrame]:
    """``season -> the shifts file of that season`` in a folder of built or downloaded files."""
    return lambda season: pl.read_parquet(Path(folder) / f"{SHIFTS_STEM}_{season}.parquet")


def shifts_given(shifts: pl.DataFrame | None) -> Callable[[int], pl.DataFrame]:
    """``season -> shifts``, for a caller that holds one season's shifts file or none."""

    def load(season: int) -> pl.DataFrame:
        if shifts is None:
            raise ValueError(
                f"centering: season {season} is centered and its shifts file was not given"
            )
        return shifts

    return load


def as_built(impact: pl.DataFrame, load_shifts: Callable[[int], pl.DataFrame]) -> pl.DataFrame:
    """A written season file's rows with the values the build had before centering.

    A file that was never centered is returned as it is, so a release that is only partly republished is read
    right whichever file was uploaded first.

    Args:
        impact: The rows of ONE written season file (any subset of its columns that keeps ``season``,
            ``season_type``, ``o_rapm`` and ``off_poss``; offense and defense columns of a rating come together).
        load_shifts: ``season -> that season's shifts file``. Called only for a centered file; it must raise when
            the file is missing, since the values cannot be recovered without it.

    Returns:
        The same rows and columns with each rating's shift added back.
    """
    if not is_centered(impact):
        return impact
    seasons = impact["season"].unique().to_list()
    if len(seasons) != 1:
        raise ValueError(f"centering: expected one season's rows, got {sorted(seasons)}")
    return _moved(impact, load_shifts(int(seasons[0])), 1.0)
