"""BOBAN for the NBA: each season rated from its lineups, its box score and every season before it.

sportsdataverse's joint filter (:mod:`.joint_impact`) keeps a belief about each player's offense and defense, moves
it a year with age, reads the season's box prior (``o_box_prior`` / ``d_box_prior``) and then fits every
regular-season possession at once from those beliefs. The belief is never saved: a build rolls it through the
published seasons again (about 40 seconds and 60 MB for thirty of them), so it cannot drift from the files.
"""

from __future__ import annotations

from typing import Callable, Optional

import polars as pl

from .joint_impact import joint_impact_season
from .prior_informed import GAME_ID_PREFIX, POSSESSIONS_TAG, _release_parquet

LEAGUE_ID = "00"

BOBAN_COLS = ["boban_filtered_skill", "boban_projected_rating", "boban_projected_sd"]

#: The model card's text on BOBAN.
BOBAN_NOTE = (
    "sportsdataverse.nba.joint_impact_season, one season after another since 1997: a belief about each player's "
    "offense and defense is aged a year, updated with the season's box prior (o_box_prior / d_box_prior) and then "
    "with every regular-season possession at once. boban_filtered_skill is the season's rating, "
    "boban_projected_rating the same a year of aging later and boban_projected_sd its standard deviation, per 100 "
    "possessions, 0 = the possession-weighted league average. No later season's games enter a rating, but the "
    "filter's settings, and the box prior's weights for 1997 to 2005, were fitted on later seasons. Both "
    "season_type rows carry the same values; a player with playoff games only has none. boban_* is null in the "
    "first season. Files "
    "published before 2027-01-05 held a Kalman filter of plain RAPM that came back as the season's own RAPM"
)

#: Games whose possessions are incomplete in every source (docs/GAME_RECONCILIATION.md); the coverage guard
#: refuses 1997 and 2004 for them. A past season is read without them.
INCOMPLETE_GAMES = ("0029600070", "0029600332", "0029600370", "0020300778")

#: ``past(season)`` -> the season's regular-season possessions, by END year.
Possessions = Callable[[int], pl.DataFrame]


def released_possessions(
    repo: str, *, read: Callable[[str, str, str], pl.DataFrame] = _release_parquet
) -> Possessions:
    """Read a finished season's regular-season possessions from the published release."""

    def past(season: int) -> pl.DataFrame:
        rows = read(repo, POSSESSIONS_TAG, f"nba_possessions_{season}").with_columns(
            pl.col("game_id").cast(pl.Utf8).str.zfill(10)
        )
        return rows.filter(
            pl.col("game_id").str.starts_with(GAME_ID_PREFIX["Regular Season"])
            & ~pl.col("game_id").is_in(INCOMPLETE_GAMES)
        )

    return past


def rate(
    possessions: pl.DataFrame,
    box_prior: pl.DataFrame,
    ages: pl.DataFrame,
    season: int,
    belief: Optional[pl.DataFrame],
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """One season's BOBAN and the belief to start the next season from.

    Args:
        possessions: The season's regular-season possessions.
        box_prior: ``player_id, o_box_prior, d_box_prior`` of the season. A player without them is rated on the
            past and the lineups.
        ages: ``player_id, season, age`` of this and every earlier season.
        season: Season END year.
        belief: What the season before returned, or None in the first season.

    Returns:
        ``(columns, belief)``: ``player_id`` and :data:`BOBAN_COLS`, one row per player of the season, and the
        belief after it.
    """
    prior = box_prior.select("player_id", pl.lit(season, dtype=pl.Int64).alias("season"), "o_box_prior", "d_box_prior")
    ratings, belief = joint_impact_season(possessions, prior, ages, season, state=belief, league_id=LEAGUE_ID)
    columns = ratings.select(
        "player_id",
        pl.col("joint_impact").alias("boban_filtered_skill"),
        pl.col("projected_rating").alias("boban_projected_rating"),
        pl.col("projected_sd").alias("boban_projected_sd"),
    )
    return columns, belief
