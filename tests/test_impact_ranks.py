"""The minimum samples SPM, BPM and adjusted RAPM are ranked on, on the published 1998 and 1999 files."""

from pathlib import Path

import polars as pl
import pytest
from nba_model_publish import boban_repair, builders
from nba_model_publish import impact_ranks as ir
from sportsdataverse.nba import nba_player_impact as package
from sportsdataverse.nba.nba_player_impact import (
    nba_player_impact_context,
    nba_player_impact_league_averages,
)

FIXTURES = Path(__file__).parent / "fixtures" / "boban_repair"


@pytest.fixture(params=[1998, 1999])
def impact(request):
    return pl.read_parquet(FIXTURES / f"impact_{request.param}.parquet")


def test_the_minimums_are_the_approved_ones():
    """Written out again on purpose: the other tests read them from ``MIN_N``."""
    assert ir.MIN_N == {
        "ospm": 480,
        "dspm": 500,
        "spm": 1100,
        "obpm": 740,
        "dbpm": 370,
        "bpm": 1400,
        "o_adj_rapm": 1600,
        "adj_rapm": 3400,
    }


def test_a_rating_is_ranked_exactly_from_its_own_minimum(impact):
    got = ir.impact_context(impact).filter(pl.col("season_type") == "Regular Season")
    for m, least in ir.MIN_N.items():
        enough = (pl.col(f"{m}_n") >= least) & pl.col(m).is_finite()
        assert got.filter(enough != pl.col(f"{m}_rank").is_not_null()).is_empty(), m
        assert got.filter(enough != pl.col(f"{m}_pct").is_not_null()).is_empty(), m
        ranked = got.drop_nulls(f"{m}_rank")
        assert ranked[f"{m}_rank"].equals(ranked[m].rank("average", descending=True).alias(f"{m}_rank"))
        n = ranked.height
        pct = 100 * (n + 1 - ranked[f"{m}_rank"]) / (n + 1)
        assert ranked[f"{m}_pct"].to_list() == pytest.approx(pct.to_list()), m


def test_only_the_ranks_of_those_ratings_move(impact):
    got = ir.impact_context(impact)
    assert got.schema == impact.schema
    moved = [c for c in impact.columns if not got[c].equals(impact[c])]
    assert moved and set(moved) <= set(ir.RANK_COLS)
    assert ir.impact_context(got).equals(got)
    for m in ("spm", "bpm"):
        assert got[f"{m}_rank"].count() > impact[f"{m}_rank"].count()


def test_the_averages_describe_the_ranked_players(impact):
    table = ir.impact_context(impact)
    got = ir.impact_league_averages(table)
    seen = set()
    for row in got.filter(pl.col("metric").is_in(list(ir.MIN_N))).iter_rows(named=True):
        kind = row["category"].removeprefix("player_impact_").replace("_", " ").title()
        m = row["metric"]
        group = table.filter((pl.col("season_type") == kind) & (pl.col(f"{m}_n") >= ir.MIN_N[m]))[m]
        assert (row["n"], row["mean"]) == (group.count(), pytest.approx(group.mean()))
        seen.add((kind, m))
    for kind in table["season_type"].unique():
        for m, least in ir.MIN_N.items():
            group = table.filter((pl.col("season_type") == kind) & (pl.col(f"{m}_n") >= least))[m]
            assert ((kind, m) in seen) == (group.count() > 0), (kind, m)
    theirs = nba_player_impact_league_averages(impact, league_id="00")
    rest = ~pl.col("metric").is_in(list(ir.MIN_N))
    assert got.schema == theirs.schema
    assert got.filter(rest).equals(theirs.filter(rest))


def test_with_the_packages_samples_it_is_the_packages_own_output(impact, monkeypatch):
    """Order, types and numbers: only the samples differ from ``nba_player_impact_context``."""
    monkeypatch.setattr(ir, "MIN_N", {m: package._gates("nba")[m] for m in ir.MIN_N})
    table = ir.impact_context(impact)
    assert table.equals(nba_player_impact_context(impact, league_id="00"))
    theirs = nba_player_impact_league_averages(impact, league_id="00")
    assert ir.impact_league_averages(table).equals(theirs)


def test_the_build_and_the_repair_rank_alike():
    for module in (builders, boban_repair):
        assert module.impact_context is ir.impact_context
        assert module.impact_league_averages is ir.impact_league_averages


def test_the_copy_is_still_needed():
    """Fails once the pinned package ranks on these samples: delete the module and use the package's functions."""
    assert any(package._gates("nba")[m] != least for m, least in ir.MIN_N.items())
