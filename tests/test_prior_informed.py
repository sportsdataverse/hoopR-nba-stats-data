"""BB-D38 columns and the BB-D39 current-impact build, on real NBA slices (tests/fixtures/prior_informed)."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from nba_model_publish import prior_informed as P
from sportsdataverse.errors import RawStoreMissError
from sportsdataverse.nba import nba_box_logs
from sportsdataverse.nba.nba_box_prior import BOX_PRIOR_FEATURES, apply_box_prior
from sportsdataverse.nba.nba_current_impact import CURRENT_IMPACT_SCHEMA

FX = Path(__file__).parent / "fixtures" / "prior_informed"


@pytest.fixture(scope="module")
def models():
    return P.load_box_prior_models()


@pytest.fixture(scope="module")
def data():
    return load_data()


def load_data():
    logs = pl.read_parquet(FX / "leaguegamelog_2014_2015.parquet")
    frames = {}
    for (s, pt), f in logs.group_by("_season", "_pt"):
        f = f.drop("_season", "_pt")
        frames[(f"{s - 1}-{s % 100:02d}", pt)] = f.select(
            c for c in f.columns if f[c].null_count() < f.height
        )
    return {
        "poss": pl.read_parquet(FX / "possessions_2014_2015.parquet"),
        "logs": frames,
        "index": pl.read_parquet(FX / "playerindex_2015.parquet"),
        "bio": pl.read_parquet(FX / "biostats_2015.parquet"),
    }


def _fetches(data):
    def leaguegamelog(**kw):
        pt = str(kw.get("player_or_team_abbreviation") or "T").upper()
        empty = data["logs"][("2013-14", pt)].clear()  # 2012-13 is not in the fixture
        return data["logs"].get((kw["season"], pt), empty)

    # one season of bio stats in the fixture (2014-15), used for 2013-14's window priors too
    return {
        "leaguegamelog": leaguegamelog,
        "playerindex": lambda **kw: data["index"],
        "biostats": lambda **kw: data["bio"],
    }


def test_committed_models_reproduce_the_d38_fit_priors(models):
    """The JSON export is the fit: applying it to the fit's own features gives the fit's priors."""
    fx = pl.read_parquet(FX / "d38_fit_features_priors.parquet")
    for (s,), f in fx.group_by("season"):
        got = apply_box_prior(f.select("player_id", *BOX_PRIOR_FEATURES), models[s])
        np.testing.assert_allclose(got["o_prior"], f["o_prior"], rtol=0, atol=1e-9)
        np.testing.assert_allclose(got["d_prior"], f["d_prior"], rtol=0, atol=1e-9)


def test_models_are_walk_forward(models):
    assert sorted(models) == list(range(1997, 2028))
    for s, m in models.items():
        assert s not in m.train_seasons
        if s > 2005:
            assert max(m.train_seasons) == s - 1, s  # every earlier season, nothing later
    assert models[2027].train_seasons == list(range(1997, 2027))


def test_box_prior_columns_on_a_real_season_slice(data, models):
    poss = data["poss"].filter(pl.col("season") == 2015)
    lg = nba_box_logs(
        "2014-15", season_type="Regular Season", fetch=_fetches(data)["leaguegamelog"]
    )
    bio = P.season_bio(
        P.nba_player_ages("2014-15", fetch=_fetches(data)["biostats"]), data["index"]
    )
    out = P.box_prior_columns(poss, lg["player"], lg["team"], bio, models[2015])
    on_court = poss.select(
        pl.concat_list([c for c in poss.columns if "_player_" in c]).explode().unique()
    )
    assert out.columns == ["player_id", *P.D38_COLUMNS]
    assert out["player_id"].n_unique() == out.height == on_court.height
    assert out.select(pl.all().null_count()).sum_horizontal().item() == 0
    np.testing.assert_allclose(out["box_prior"], out["o_box_prior"] + out["d_box_prior"])
    np.testing.assert_allclose(out["reml_rapm"], out["o_reml_rapm"] + out["d_reml_rapm"])
    # two weeks of games are mostly prior (observed r 0.88), but the possessions still move it
    assert out.select(pl.corr("reml_rapm", "box_prior")).item() > 0.8
    assert (out["reml_rapm"] - out["box_prior"]).abs().max() > 0.1


def _build(data, models, tmp_path, poss=None):
    """The filter from 2013-14 (its April games) into 2014-15 (games before 2014-11-08)."""
    poss = data["poss"] if poss is None else poss
    return P.build_nba_current_impact(
        [2015],
        tmp_path,
        compile_season=lambda s: poss.filter(pl.col("season") == s),
        models=models,
        start=2014,
        **_fetches(data),
    )


def test_current_impact_build(data, models, tmp_path):
    (res,) = _build(data, models, tmp_path)
    out = pl.read_parquet(res["path"])
    assert res["rows"] == out.height > 0
    # weekly, then the latest game day (Nov 7) and the day after it
    days = [dt.date(2014, 10, 28), *(dt.date(2014, 11, d) for d in (4, 7, 8))]
    assert out["as_of"].unique().sort().to_list() == days
    newest = out.filter(pl.col("as_of") == days[-1])
    assert newest["last_game_date"].max() == dt.date(2014, 11, 7)
    assert out["season"].unique().to_list() == [
        2015
    ]  # opening night too (its last games are 2014's)
    assert out.select(pl.struct("player_id", "as_of").is_unique().all()).item()
    assert (out["last_game_date"] < out["as_of"]).all()
    assert (out["as_of"] - out["last_game_date"] <= dt.timedelta(days=P.ACTIVE_DAYS)).all()
    night = out.filter(pl.col("as_of") == dt.date(2014, 10, 28))
    assert night.height > 300 and (night["off_poss"] == 0).all()  # no 2014-15 game yet ...
    assert (
        night["o_prior"].abs().min() > 0
    )  # ... but last season's box lines give every player a prior
    np.testing.assert_allclose(
        out["current_impact"], out["o_current_impact"] + out["d_current_impact"]
    )
    for ext in ("csv", "rds"):
        assert Path(res["path"]).with_suffix(f".{ext}").exists()
    # sdv-py returns the filter's SDs; the release leaves them out until they are validated
    assert set(P.UNVALIDATED_COLUMNS) <= set(CURRENT_IMPACT_SCHEMA)
    assert not set(P.UNVALIDATED_COLUMNS) & set(out.columns)


def _league_average(out, poss, side):
    """Per date: the ratings averaged over the possessions of the 365 days before it, counted here by hand."""
    cols = [f"{side}_player_{i}" for i in range(1, 6)]
    rate = {"off": "o_current_impact", "def": "d_current_impact"}[side]
    got = {}
    for (day,), rated in out.group_by("as_of"):
        window = pl.col("game_date").is_between(day - dt.timedelta(days=365), day, closed="left")
        on = poss.filter(window).unpivot(on=cols, value_name="player_id").group_by("player_id").len()
        f = rated.join(on, on="player_id")
        got[day] = (f[rate] * f["len"]).sum() / f["len"].sum()
    return got


def test_current_impact_zero_is_the_league_average_on_every_date(data, models, tmp_path, monkeypatch):
    """Opening night, weekly dates, the latest game day (its own prior) and the day after it."""
    out = pl.read_parquet(_build(data, models, tmp_path / "a")[0]["path"])
    monkeypatch.setattr(P, "center_current_impact", lambda ratings, possessions: ratings)
    raw = pl.read_parquet(_build(data, models, tmp_path / "b")[0]["path"])
    for side in ("off", "def"):
        got = _league_average(out, data["poss"], side)
        assert len(got) == 4
        np.testing.assert_allclose(list(got.values()), 0, atol=1e-9)
        # the build without the centering is off zero, so the check can fail
        assert max(abs(v) for v in _league_average(raw, data["poss"], side).values()) > 0.01
    # one shift per date and side: gaps between players stay
    both = out.join(raw, on=["as_of", "player_id"], suffix="_raw", validate="1:1")
    assert both.height == out.height == raw.height
    for c in ("o_current_impact", "d_current_impact", "current_impact"):
        shift = pl.col(c) - pl.col(f"{c}_raw")
        spread = both.group_by("as_of").agg(d=shift.max() - shift.min())
        assert spread["d"].max() < 1e-12


def _at(res, day):
    return pl.read_parquet(res["path"]).filter(pl.col("as_of") == day).sort("player_id")


def test_current_impact_reads_only_games_before_the_date(data, models, tmp_path):
    """Rewriting the possessions on or after 2014-11-04 leaves that date's ratings unchanged;
    rewriting the week before it moves them (so the comparison can fail)."""
    cut = dt.date(2014, 11, 4)
    base = _at(_build(data, models, tmp_path / "a")[0], cut)

    def rewritten(cond):
        return data["poss"].with_columns(
            pl.when(cond).then(3).otherwise(pl.col("points")).alias("points")
        )

    after = _at(_build(data, models, tmp_path / "b", rewritten(pl.col("game_date") >= cut))[0], cut)
    week = pl.col("game_date").is_between(dt.date(2014, 10, 28), cut, closed="left")
    before = _at(_build(data, models, tmp_path / "c", rewritten(week))[0], cut)
    assert base["player_id"].equals(after["player_id"]) and base.height > 300
    # reruns differ by ~1e-16 (summation order), so compare to 1e-12
    np.testing.assert_allclose(after["current_impact"], base["current_impact"], rtol=0, atol=1e-12)
    assert (before["current_impact"] - base["current_impact"]).abs().max() > 0.1


def _same(a, b):
    """Same rows, ids and counts equal, floats within 1e-12 (reruns differ in the last bit)."""
    a, b = (f.sort("as_of", "player_id") for f in (a, b))
    assert a.columns == b.columns and a.height == b.height > 0
    for c in a.columns:
        if a[c].dtype.is_float():
            np.testing.assert_allclose(a[c], b[c], rtol=0, atol=1e-12, err_msg=c)
        else:
            assert a[c].equals(b[c]), c


def test_current_impact_game_day_is_the_previous_runs_newest_date(data, models, tmp_path):
    """The night's before: what the run a day earlier published as its newest date, every column, box prior
    included. The rating at the last weekly prior would differ, so the comparison can fail."""
    night = dt.date(2014, 11, 7)
    full = pl.read_parquet(_build(data, models, tmp_path / "a")[0]["path"])
    before = data["poss"].filter(pl.col("game_date") < night)
    prev = pl.read_parquet(_build(data, models, tmp_path / "b", before)[0]["path"])
    assert prev["as_of"].max() == night
    got = full.filter(pl.col("as_of") == night)
    _same(got, prev.filter(pl.col("as_of") == night))
    weekly = full.filter(pl.col("as_of") == dt.date(2014, 11, 4)).select("player_id", w="o_prior")
    assert (got.join(weekly, on="player_id").select(pl.col("o_prior") - pl.col("w")).to_series().abs().max()) > 0.1


def test_current_impact_game_day_changes_no_other_date(data, models, tmp_path, monkeypatch):
    """The dates that were published before the game day was added come out the same."""
    full = pl.read_parquet(_build(data, models, tmp_path / "a")[0]["path"])
    seen = []
    real = P.nba_current_impact

    def without_night(poss, priors, every):
        seen.append(priors["prior_date"].unique())
        return real(poss, priors, [d for d in every if d != dt.date(2014, 11, 7)])

    monkeypatch.setattr(P, "nba_current_impact", without_night)
    monkeypatch.setattr(P, "with_prior", lambda rated, prior: rated)
    old = pl.read_parquet(_build(data, models, tmp_path / "b")[0]["path"])
    assert dt.date(2014, 11, 7) not in seen[0].to_list()  # the filter never reads that date's prior
    _same(full.filter(pl.col("as_of") != dt.date(2014, 11, 7)), old)


def test_current_impact_game_day_on_a_weekly_date_adds_nothing(data, models, tmp_path):
    poss = data["poss"].filter(pl.col("game_date") <= dt.date(2014, 11, 4))
    out = pl.read_parquet(_build(data, models, tmp_path, poss)[0]["path"])
    days = [dt.date(2014, 10, 28), dt.date(2014, 11, 4), dt.date(2014, 11, 5)]
    assert out["as_of"].unique().sort().to_list() == days
    assert out.select(pl.struct("player_id", "as_of").is_unique().all()).item()


def _compile_with_no_games(data, empty):
    """The fixture's possessions, with the seasons in ``empty`` reported as not started (``None``)."""
    return lambda s: None if s in empty else data["poss"].filter(pl.col("season") == s)


def test_current_impact_skips_the_newest_season_with_no_games_yet(data, models, tmp_path):
    """October: the newest season's game log is captured with 0 rows. The earlier seasons are still written."""
    kw = dict(models=models, start=2014, **_fetches(data))
    res = P.build_nba_current_impact(
        [2014, 2015], tmp_path, compile_season=_compile_with_no_games(data, {2015}), **kw
    )
    assert [r["season"] for r in res] == [2014]
    assert not (tmp_path / "nba_current_impact_2015.parquet").exists()
    full = P.build_nba_current_impact(
        [2014, 2015], tmp_path / "full", compile_season=_compile_with_no_games(data, set()), **kw
    )
    # 2014's weekly ratings are the same with or without 2015 in the run (the filter never reads ahead); as the
    # newest season it also has its last game day and the day after
    got, ref = (pl.read_parquet(r[0]["path"]).sort("as_of", "player_id") for r in (res, full))
    extra = got.filter(~pl.col("as_of").is_in(ref["as_of"].unique().implode()))
    assert extra["as_of"].unique().sort().to_list() == [dt.date(2014, 4, 16), dt.date(2014, 4, 17)]
    got = got.join(extra, on="as_of", how="anti", maintain_order="left")
    assert got.height == ref.height > 0
    np.testing.assert_allclose(got["current_impact"], ref["current_impact"], rtol=0, atol=1e-12)


@pytest.mark.parametrize(
    ("want", "order"), [([2014, 2015], [2015, 2014, 2013]), ([2014], [2014, 2013])]
)
def test_current_impact_compiles_each_season_once_newest_first(data, models, tmp_path, want, order):
    calls = []

    def compile_season(s):
        calls.append(s)
        return _compile_with_no_games(data, set())(s)

    P.build_nba_current_impact(
        want, tmp_path, compile_season=compile_season, models=models, start=2014, **_fetches(data)
    )
    assert calls == order


def test_current_impact_with_only_a_not_started_season_writes_nothing(data, models, tmp_path):
    calls = []

    def compile_season(s):
        calls.append(s)
        return _compile_with_no_games(data, {2015})(s)

    res = P.build_nba_current_impact(
        [2015], tmp_path, compile_season=compile_season, models=models, start=2014, **_fetches(data)
    )
    assert res == [] and not list(tmp_path.glob("nba_current_impact_*"))
    assert calls == [2015]  # found before compiling the earlier seasons (October costs nothing)


@pytest.mark.parametrize("empty", [2014, 2013])
def test_current_impact_raises_when_an_earlier_season_has_no_games(data, models, tmp_path, empty):
    """Only the newest season may be empty: an earlier one (2013 is the filter's lead-in season) is a data
    error, never a skip."""
    with pytest.raises(ValueError, match="captured with 0 rows"):
        P.build_nba_current_impact(
            [2015],
            tmp_path,
            compile_season=_compile_with_no_games(data, {empty}),
            models=models,
            start=2014,
            **_fetches(data),
        )


def test_current_impact_needs_a_model_for_every_filter_season(data, models, tmp_path):
    with pytest.raises(ValueError, match="no box prior model"):
        _build(data, {k: v for k, v in models.items() if k != 2015}, tmp_path)


def _stat_build(data, out, *, poss=None, logs=None, models=None, **kw):
    """:func:`_build` with ``stat_memory`` on, its own models by default; ``logs`` replaces the game logs."""
    data = {**data, "logs": logs or data["logs"]}
    poss = data["poss"] if poss is None else poss
    kw = {"compile_season": lambda s: poss.filter(pl.col("season") == s), "stat_start": 2014, **kw}
    return P.build_nba_current_impact(
        [2015], out, models=models, start=2014, stat_memory=True, **kw, **_fetches(data)
    )


def test_stat_memory_models_are_walk_forward_and_cover_every_filter_season():
    models = P.load_box_prior_models(P.STAT_MODELS_PATH)
    assert sorted(models) == list(range(P.CURRENT_IMPACT_START, 2028))
    for s, m in models.items():
        assert m.season == s and m.train_seasons == list(range(P.STAT_GAMES_START, s))


def test_stat_memory_is_off_by_default(data, models, tmp_path, monkeypatch):
    """The default build never touches the per-stat code and fits with the published settings."""
    seen = []
    real = P.nba_current_impact

    def rate(poss, priors, every, params=None):
        seen.append(params)
        return real(poss, priors, every, params=params)

    monkeypatch.setattr(P, "nba_current_impact", rate)
    with monkeypatch.context() as m:
        for name in ("StatLines", "player_stat_games"):
            m.setattr(P, name, lambda *a: pytest.fail("per-stat code in the default build"))
        base = pl.read_parquet(_build(data, models, tmp_path / "a")[0]["path"])
    stat = pl.read_parquet(_stat_build(data, tmp_path / "b")[0]["path"])
    assert seen == [None, P.NBA_STAT_MEMORY_PARAMS]
    # same rows, columns and types; other numbers
    assert stat.schema == base.schema
    keys = ["as_of", "player_id"]
    assert stat.sort(keys).select(keys).equals(base.sort(keys).select(keys))
    diff = base.join(stat, on=keys, suffix="_s").select(
        (pl.col(c) - pl.col(f"{c}_s")).abs().max() for c in ("o_prior", "current_impact")
    )
    assert min(diff.row(0)) > 0.1


def test_stat_memory_build_equals_sdv_py_called_by_hand(data, tmp_path, monkeypatch):
    """Every date's prior is ``current_impact_prior`` on that date's ``stat_line``, each line computed from
    scratch here (the build runs the stats' filters once a season); the latest game day's too. Read before the
    ratings are centered, so the priors compare to the last digit
    (``test_current_impact_zero_is_the_league_average_on_every_date`` covers the centering)."""
    monkeypatch.setattr(P, "center_current_impact", lambda ratings, possessions: ratings)
    out = pl.read_parquet(_stat_build(data, tmp_path)[0]["path"])
    log = _fetches(data)["leaguegamelog"]
    logs = {s: list(nba_box_logs(s, fetch=log).values()) for s in ("2013-14", "2014-15")}
    poss = data["poss"].with_columns(pl.col("season").cast(pl.Int64))
    games = pl.concat(
        P.player_stat_games(logs[s][0], poss.filter(pl.col("season") == y))
        for s, y in (("2013-14", 2014), ("2014-15", 2015))
    ).sort("player_id", "game_date", "game_id")
    both = [pl.concat(f, how="diagonal_relaxed") for f in zip(*logs.values(), strict=True)]
    bio = P.season_bio(P.nba_player_ages("2014-15", fetch=lambda **kw: data["bio"]), data["index"])
    model = P.load_box_prior_models(P.STAT_MODELS_PATH)[2015]
    days = [dt.date(2014, 10, 28), dt.date(2014, 11, 4), dt.date(2014, 11, 7)]
    for day in days:
        want = P.current_impact_prior(
            *both, poss, bio, model, day, line=P.stat_line(games, P.NBA_STAT_MEMORY, day, 2015)
        )
        got = out.filter(pl.col("as_of") == day).join(want, on="player_id", suffix="_w")
        assert got.height > 300
        for c in ("o_prior", "d_prior"):
            np.testing.assert_allclose(got[c], got[f"{c}_w"], rtol=0, atol=1e-12, err_msg=f"{day} {c}")


def test_stat_memory_reads_only_games_before_the_date(data, tmp_path):
    """Tripling every player's points and turnovers from 2014-11-04 on leaves that date's ratings unchanged;
    tripling the week before it moves them (so the comparison can fail)."""
    cut = dt.date(2014, 11, 4)

    def tripled(cond):
        logs = dict(data["logs"])
        f = logs[("2014-15", "P")]
        up = {c.lower(): c for c in f.columns}
        day = pl.col(up["game_date"]).cast(pl.String).str.slice(0, 10).str.to_date()
        logs[("2014-15", "P")] = f.with_columns(
            pl.when(cond(day)).then(pl.col(up[c]) * 3).otherwise(pl.col(up[c])).alias(up[c])
            for c in ("pts", "tov")
        )
        return logs

    base = _at(_stat_build(data, tmp_path / "a")[0], cut)
    after = _at(_stat_build(data, tmp_path / "b", logs=tripled(lambda d: d >= cut))[0], cut)
    before = _at(_stat_build(data, tmp_path / "c", logs=tripled(lambda d: d < cut))[0], cut)
    _same(after, base)
    assert (before["o_prior"] - base["o_prior"]).abs().max() > 0.1


def test_stat_memory_reads_every_season_from_its_first(data, tmp_path):
    """The lines remember further back than the filter: the seasons before its lead-in are compiled too."""
    calls = []

    def compile_season(s):
        calls.append(s)
        return data["poss"].filter(pl.col("season") == s)

    _stat_build(data, tmp_path, compile_season=compile_season, stat_start=2011)
    assert calls == [2015, 2011, 2012, 2014, 2013]


def _release(data, monkeypatch, poss=None, today=dt.date(2014, 11, 8), season=2015, build_game=None):
    """``release_possessions`` over the fixture: its possessions as the release file, its log as the store's."""
    monkeypatch.setattr(P, "_today", lambda: today)
    asked = []

    def read(repo, tag, name):
        asked.append((repo, tag, name))
        f = data["poss"] if poss is None else poss
        return f.filter(pl.col("season") == season).drop("game_date")  # the release has no game_date

    out = P.release_possessions(season, _fetches(data)["leaguegamelog"], repo="o/r", read=read, build_game=build_game)
    assert asked == [("o/r", "nba_stats_possessions", f"nba_possessions_{season}")]
    return out


def test_release_possessions_match_the_compiled_season(data, monkeypatch):
    """The release rows, dated from the log, are the compiled season's."""
    want = data["poss"].filter(pl.col("season") == 2015)
    got = _release(data, monkeypatch)
    assert got.select(want.columns).equals(want)


def _without(data, cond):
    return data["poss"].filter(~((pl.col("season") == 2015) & cond))


def test_release_possessions_rate_through_the_last_complete_day(data, monkeypatch, capsys):
    """Possessions a day behind the log: the whole partly-covered day is left out, with a warning."""
    last = dt.date(2014, 11, 7)
    games = data["poss"].filter(pl.col("game_date") == last)["game_id"].unique().sort()
    assert games.len() > 1
    got = _release(data, monkeypatch, _without(data, pl.col("game_id") == games[0]))
    assert got["game_date"].max() == last - dt.timedelta(days=1)
    assert "::warning::season 2015: 1 logged games" in capsys.readouterr().out


def _build_game(data, calls, spoil=None):
    """The fixture's rows of one game, as ``nba_possessions`` returns them (no date, no season)."""

    def build(gid):
        calls.append(gid)
        g = data["poss"].filter(pl.col("game_id") == gid).drop("game_date", "season")
        return g if spoil is None or gid != spoil[0] else spoil[1](g)

    return build


def _night(data, day=dt.date(2014, 11, 7)):
    return data["poss"].filter(pl.col("game_date") == day)["game_id"].unique().sort().to_list()


@pytest.mark.parametrize("since", [7, 6])  # one game day behind the log, or two
def test_release_possessions_build_the_new_games_from_the_store(data, monkeypatch, capsys, since):
    first = dt.date(2014, 11, since)
    calls, want = [], data["poss"].filter(pl.col("season") == 2015)
    behind = _without(data, pl.col("game_date") >= first)
    got = _release(data, monkeypatch, behind, build_game=_build_game(data, calls))
    new = want.filter(pl.col("game_date") >= first)["game_id"].unique().sort().to_list()
    assert calls == new and len(new) > 1  # only the missing games are read
    cols = [c for c in want.columns if c != "season"]
    key = ["game_id", *(c for c in ("possession_number", "period") if c in cols)]
    assert got.select(cols).sort(key, maintain_order=True).equals(want.select(cols).sort(key, maintain_order=True))
    assert f"{len(new)} of {len(new)} new games built" in capsys.readouterr().out


def _raise(_):
    raise RawStoreMissError("no capture")


@pytest.mark.parametrize(
    ("spoil", "why"),
    [
        (lambda g: g.head(g.height // 2), r"\d+ points, final \d+"),  # captured part way
        (lambda g: g.clear(), "no possessions"),
        (_raise, "RawStoreMissError: no capture"),
    ],
)
def test_release_possessions_leave_a_day_with_a_broken_capture_out(
    data, monkeypatch, capsys, spoil, why
):
    """One game of the night cannot be built whole: the rating stays at the day before, as without the store."""
    night = _night(data)
    behind = _without(data, pl.col("game_date") == dt.date(2014, 11, 7))
    got = _release(
        data, monkeypatch, behind, build_game=_build_game(data, [], (night[0], spoil))
    )
    assert got["game_date"].max() == dt.date(2014, 11, 6)
    assert re.search(rf"::warning::game {night[0]} not built from the raw store \({why}", capsys.readouterr().out)


def test_release_possessions_rate_through_the_day_before_the_first_broken_one(data, monkeypatch):
    """Two nights behind, the first with a broken capture: the second is whole but may not be rated without it."""
    broken = _night(data, dt.date(2014, 11, 6))[0]
    behind = _without(data, pl.col("game_date") >= dt.date(2014, 11, 6))
    got = _release(data, monkeypatch, behind, build_game=_build_game(data, [], (broken, _raise)))
    assert got["game_date"].max() == dt.date(2014, 11, 5)


def test_release_possessions_build_the_final_night(data, monkeypatch):
    """The log is full on the season's last night: the games are still built, but all of them must be."""
    logged = data["poss"].filter(pl.col("season") == 2015)["game_id"].n_unique()
    monkeypatch.setattr(P, "FULL_SEASON_GAMES", logged)
    behind = _without(data, pl.col("game_date") == dt.date(2014, 11, 7))
    got = _release(data, monkeypatch, behind, build_game=_build_game(data, []))
    assert got["game_date"].max() == dt.date(2014, 11, 7)
    with pytest.raises(ValueError, match="1 logged games have no possessions"):
        _release(data, monkeypatch, behind, build_game=_build_game(data, [], (_night(data)[0], _raise)))
    calls = []  # an earlier season is never filled from the store
    with pytest.raises(ValueError, match="logged games have no possessions"):
        _release(data, monkeypatch, behind, dt.date(2016, 1, 1), build_game=_build_game(data, calls))
    assert not calls


@pytest.mark.parametrize("why", ["gap", "long tail"])
def test_release_possessions_do_not_paper_over_a_stopped_publish(data, monkeypatch, why):
    """More than the latest game days missing is the release's fault: fail, whatever the store holds."""
    calls = []
    if why == "gap":
        cond = pl.col("game_date") == dt.date(2014, 11, 1)
    else:
        cond = pl.col("game_date") >= dt.date(2014, 11, 5)
    with pytest.raises(ValueError, match="logged games have no possessions"):
        _release(data, monkeypatch, _without(data, cond), build_game=_build_game(data, calls))
    assert not calls


@pytest.mark.parametrize("why", ["gap", "long tail", "finished season"])
def test_release_possessions_refuse_missing_games(data, monkeypatch, why):
    today = dt.date(2014, 11, 8)
    if why == "gap":  # one game missing in the middle of the season
        gid = data["poss"].filter(pl.col("game_date") == dt.date(2014, 11, 1))["game_id"][0]
        cond = pl.col("game_id") == gid
    else:
        cond = pl.col("game_date") >= dt.date(2014, 11, 5 if why == "long tail" else 7)
        today = today if why == "long tail" else dt.date(2016, 1, 1)
    with pytest.raises(ValueError, match="logged games have no possessions"):
        _release(data, monkeypatch, _without(data, cond), today)


def test_release_possessions_refuse_a_stale_log_and_unlogged_games(data, monkeypatch):
    with pytest.raises(ValueError, match="newest game in leaguegamelog is 2014-11-07, 11 days ago"):
        _release(data, monkeypatch, today=dt.date(2014, 11, 18))
    assert _release(data, monkeypatch, today=dt.date(2014, 11, 17)).height  # the All-Star break is shorter
    extra = data["poss"].with_columns(pl.col("game_id").str.replace("^00214000", "00214009"))
    with pytest.raises(ValueError, match="not in the leaguegamelog"):
        _release(data, monkeypatch, extra)


def test_release_possessions_before_opening_night_is_a_store_miss(data, monkeypatch):
    """A log captured with 0 rows: ``skip_empty_capture`` reads this as "not started"."""
    log = data["logs"][("2014-15", "T")].clear()
    with pytest.raises(RawStoreMissError):
        P.release_possessions(2015, lambda **kw: log, repo="o/r", read=None)


def test_release_possessions_of_the_playoffs(data, monkeypatch):
    """The ``004`` games, dated from the playoff log, which may be weeks old: the playoffs end in June."""
    monkeypatch.setattr(P, "_today", lambda: dt.date(2015, 9, 1))
    to_po = pl.col("game_id").str.replace("^002", "004")
    rs = data["poss"].filter(pl.col("season") == 2015)
    logs = {"Playoffs": data["logs"][("2014-15", "T")].with_columns(to_po)}
    got = P.release_possessions(
        2015,
        lambda **kw: logs[kw["season_type_all_star"]],
        repo="o/r",
        read=lambda *a: pl.concat([rs, rs.with_columns(to_po)]).drop("game_date"),
        season_type="Playoffs",
    )
    assert got.select(rs.columns).equals(rs.with_columns(to_po))


def test_append_d38_keeps_every_published_column(tmp_path):
    """The backfill path: published bytes untouched, D38 columns appended from the rebuild."""
    pub = pl.DataFrame(
        {
            "player_id": [2, 1, 1],
            "season_type": ["Regular Season", "Regular Season", "Playoffs"],
            "rapm": [0.1, 0.2, 0.3],
        }
    )
    built = pl.DataFrame(
        {"player_id": [1, 1, 2], "season_type": ["Playoffs", "Regular Season", "Regular Season"]}
        | {c: [None, 1.0, 2.0] for c in P.D38_COLUMNS}
    )
    out = P.append_d38(pub, built)
    assert out.select(pub.columns).equals(pub)
    assert out.columns == [*pub.columns, *P.D38_COLUMNS]
    assert out["reml_rapm"].to_list() == [2.0, 1.0, None]
    assert P.append_d38(out, built).equals(out)  # a re-run replaces, never duplicates
    with pytest.raises(ValueError, match="players differ"):
        P.append_d38(pub, built.head(2))


BODY = ("height_rel", "position_c")


def test_the_height_free_models_are_read_only_with_the_switch(models, monkeypatch):
    """Unset or ``0`` reads the published models; ``1`` the ones fitted without height and position."""
    for off in (None, "0", ""):
        monkeypatch.delenv(P.HEIGHT_FREE_ENV, raising=False)
        if off is not None:
            monkeypatch.setenv(P.HEIGHT_FREE_ENV, off)
        assert not P.height_free()
        assert P.load_box_prior_models()[2015].feature_names == models[2015].feature_names
    monkeypatch.setenv(P.HEIGHT_FREE_ENV, "1")
    free = P.load_box_prior_models()
    assert sorted(free) == sorted(models)
    for s, m in free.items():
        assert m.feature_names == [n for n in models[s].feature_names if n not in BODY], s
        assert m.train_seasons == models[s].train_seasons, s  # the same walk-forward seasons
    assert P.load_box_prior_models(P.MODELS_PATH)[2015].feature_names == models[2015].feature_names
    with pytest.raises(ValueError, match="per-stat version has no models without height"):
        P.build_nba_current_impact([2015], "unused", stat_memory=True, **_fetches({}), compile_season=None)


def test_height_free_columns_do_not_move_with_a_listed_height(data, models, monkeypatch):
    """Six more listed inches for half the league move the published columns and not the height-free ones."""
    poss = data["poss"].filter(pl.col("season") == 2015)
    lg = nba_box_logs("2014-15", season_type="Regular Season", fetch=_fetches(data)["leaguegamelog"])
    bio = P.season_bio(P.nba_player_ages("2014-15", fetch=_fetches(data)["biostats"]), data["index"])
    taller = bio.with_columns(
        pl.when(pl.col("player_id") % 2 == 0).then(pl.col("height_in") + 6).otherwise(pl.col("height_in")).alias("height_in"),
        (5.0 - pl.col("position_num")).alias("position_num"),
    )
    monkeypatch.setenv(P.HEIGHT_FREE_ENV, "1")
    free = P.load_box_prior_models()[2015]

    def moved(model):
        a = P.box_prior_columns(poss, lg["player"], lg["team"], bio, model)
        b = P.box_prior_columns(poss, lg["player"], lg["team"], taller, model)
        return max(float((a[c] - b[c]).abs().max()) for c in P.D38_COLUMNS)

    assert moved(models[2015]) > 0.3  # observed: above 0.5 from the height alone
    assert moved(free) < 1e-9
