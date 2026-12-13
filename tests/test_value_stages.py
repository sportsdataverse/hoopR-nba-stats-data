"""Stages 10-13 (nba_model_publish/value_stages.py): offline builds, guards, opt-in publish.

Real trimmed 2024-25 inputs live in tests/fixtures/value_stages/ (see its README); play context
reuses game 0022500175 from tests/fixtures/raw/. No test touches the network: the live
stats.nba.com wrappers are patched to raise, and the uploader is a fake.
"""

from __future__ import annotations

import datetime as dt
import importlib
import json
import shutil
from pathlib import Path

import polars as pl
import pytest
from nba_model_publish import builders, cli
from nba_model_publish import value_stages as V
from sportsdataverse.errors import RawStoreMissError

FIX = Path(__file__).parent / "fixtures" / "value_stages"
RAW = FIX / "raw" / "nba_stats" / "json"
PC_RAW = Path(__file__).parent / "fixtures" / "raw" / "nba_stats" / "json"
RAW27 = FIX / "raw_2027_early" / "nba_stats" / "json"  # 2027 captures as of 2026-11-01 (88 games)
PC_GAME = "0022500175"
BEFORE_DUE = dt.date(2024, 10, 1)  # before 2025's due date (2024-11-15) and 2026's


@pytest.fixture(autouse=True)
def _no_live(monkeypatch):
    """Any stats.nba.com wrapper these stages could reach raises instead of calling out."""

    def boom(*a, **k):
        raise AssertionError("live call")

    # import_module, not `import a.b as c`: the package re-exports same-named functions over the modules
    pos = importlib.import_module("sportsdataverse.nba.nba_player_positions")
    stats = importlib.import_module("sportsdataverse.nba.nba_stats")
    tv = importlib.import_module("sportsdataverse.nba.nba_tracking_value")
    monkeypatch.setattr(tv, "nba_stats_leaguedashptstats", boom)
    monkeypatch.setattr(pos, "nba_stats_playerindex", boom)
    monkeypatch.setattr(stats, "nba_stats_playbyplayv3", boom)
    monkeypatch.setattr(builders, "published_model_card", boom)
    monkeypatch.delenv("SDV_PY_NBA_RAW_JSON_DIR", raising=False)


@pytest.fixture
def uploads(monkeypatch):
    calls: list[dict] = []

    def fake(artifacts_dir, tag, repo, **kw):
        from nba_data_build.publish import plan_uploads

        sel = {k: kw[k] for k in ("seasons", "pattern", "exts") if k in kw}
        files = plan_uploads(artifacts_dir, **sel)
        calls.append({"tag": tag, "files": [f.name for f in files], "dry_run": kw.get("dry_run")})
        return {
            "uploaded": 0 if kw.get("dry_run") else len(files),
            "failed": [],
            "skipped": [],
            "files": files,
        }

    monkeypatch.setattr(V, "upload_artifacts", fake)
    monkeypatch.setattr(builders, "published_model_card", lambda repo, tag, name: None)
    return calls


@pytest.fixture
def pt_band(monkeypatch):
    # the trimmed Synergy fixture keeps 3 player rows per team: its points are far under the box
    # score; the 12-player shots fixture covers only part of the 1,230-game log, and its xfg
    # gap (+0.046) is a 12-player sample, not a league mean
    monkeypatch.setattr(V, "PLAYTYPE_PTS_RATIO_BAND", (0.0, 1.0))
    monkeypatch.setattr(V, "MIN_SHOT_GAME_COVERAGE", 0.0)
    monkeypatch.setattr(V, "MAX_XFG_GAP_FROM_2019", 0.10)


def _set_floors(monkeypatch, stage, value):
    monkeypatch.setitem(
        V.STAGES[stage], "floors", {k: ("count", value) for k in V.STAGES[stage]["floors"]}
    )


# --------------------------------------------------------------------------- shot value


def test_shot_value_grain_columns_and_recentering():
    tables, meta = V.shot_value_tables(2025, FIX / "shots")
    value, xfg = tables["nba_shot_value_2025"], tables["nba_shot_xfg_2025"]
    assert value["player_id"].is_unique().all() and value.height == 12
    for c in (
        "season",
        "player_id",
        "player_name",
        "team_id",
        "n_att",
        "talent_pct",
        "selection_quality",
    ):
        assert c in value.columns
    assert value["n_att"].min() >= 50
    assert xfg.columns == [
        "game_id", "season", "season_type_id", "period", "clock", "team_id", "person_id", "shot_value",
        "shot_distance", "x_legacy", "y_legacy", "action_type", "sub_type", "shot_result", "xfg_booster",
        "xfg", "xpoints",
    ]  # fmt: skip
    assert xfg["game_id"].dtype == pl.Utf8 and xfg[
        "game_id"
    ].str.len_chars().unique().to_list() == [10]
    assert xfg["xfg"].is_between(0, 1).all()
    assert set(xfg["season_type_id"].unique()) > {
        "2"
    }  # per-shot keeps playoffs; talent reads "2" only
    rs = xfg.filter(pl.col("season_type_id") == "2")
    assert rs["xfg"].mean() == pytest.approx((rs["shot_result"] == "Made").mean(), abs=1e-6)
    assert meta["xfg_gap_before_recenter"] == pytest.approx(
        rs["xfg_booster"].mean() - (rs["shot_result"] == "Made").mean(), abs=1e-4
    )
    assert value["exp_makes"].sum() == pytest.approx(value["actual_makes"].sum(), rel=0.02)
    assert len(meta["inputs"]["shots_parquet_sha256"]) == 64
    assert V.shot_value_tables(2025, FIX / "nope") is None


def test_shot_value_gap_gate_by_era_and_due_date(tmp_path, monkeypatch):
    _set_floors(monkeypatch, "shot-value", 1)
    assert V._max_xfg_gap(2019) == 0.03 and V._max_xfg_gap(2018) == 0.10
    monkeypatch.setattr(V, "MAX_XFG_GAP_FROM_2019", 0.0)
    monkeypatch.setattr(V, "MIN_SHOT_GAME_COVERAGE", 0.0)  # 12 players' shots
    build = lambda out, raw=None, **kw: V.build_stage(  # noqa: E731
        "shot-value",
        [2025],
        tmp_path / out,
        lambda s: V.shot_value_tables(s, FIX / "shots", raw),
        **kw,
    )
    with pytest.raises(ValueError, match="off the make rate"):
        build("a", str(RAW))
    # a log of the shots' own games (< 1230): --allow-partial makes it partial
    shots = pl.read_parquet(FIX / "shots" / "shots_2025.parquet")
    rs = shots.filter(pl.col("season_type_id").cast(pl.Utf8) == "2")["game_id"].unique()
    log = _glog(*[(g, "2024-10-30") for g in rs.cast(pl.Utf8).to_list()])
    monkeypatch.setattr(V, "_game_log", lambda raw, s: log)
    monkeypatch.setattr(V, "_git_sha", lambda path: "x")
    monkeypatch.setattr(V, "_today", lambda: dt.date(2024, 11, 1))  # before 2025's due date: waived
    assert build("b", allow_partial=True)[0]["partial"] is True
    monkeypatch.setattr(V, "_today", lambda: dt.date(2024, 12, 1))  # past it: applies
    with pytest.raises(ValueError, match="off the make rate"):
        build("c", allow_partial=True)


def _shot_meta(games, cov):
    return lambda s: (
        {
            f"nba_shot_value_{s}": pl.DataFrame({"a": [1]}),
            f"nba_shot_xfg_{s}": pl.DataFrame({"a": [1]}),
        },
        {"games": games, "game_coverage": cov, "xfg_gap_before_recenter": 0.0},
    )


def test_shot_value_game_coverage_gate(tmp_path, monkeypatch):
    # full 1,230-game log vs 12 players' shots: under the coverage floor, --allow-partial or not,
    # because a full game log makes the season complete
    for i, kw in enumerate(({}, {"allow_partial": True})):
        with pytest.raises(ValueError, match="cover"):
            V.build_stage(
                "shot-value", [2025], tmp_path / str(i),
                lambda s: V.shot_value_tables(s, FIX / "shots", str(RAW)), **kw,
            )  # fmt: skip
    # no exemption for a partial season, before its due date or after (one night's lag is already
    # out of the coverage: expected_games)
    _set_floors(monkeypatch, "shot-value", 1)
    for i, today in enumerate((dt.date(2026, 11, 1), dt.date(2026, 12, 13))):
        monkeypatch.setattr(V, "_today", lambda: today)
        with pytest.raises(ValueError, match="cover 0.5"):
            V.build_stage(
                "shot-value", [2027], tmp_path / f"p{i}", _shot_meta(600, 0.5), allow_partial=True
            )
    assert V.build_stage(
        "shot-value", [2027], tmp_path / "q", _shot_meta(600, 1.0), allow_partial=True
    )[0]["partial"]


def test_shot_value_needs_the_game_log_partial_or_not(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="no game log"):
        V.build_stage("shot-value", [2027], tmp_path, _shot_meta(1230, None))
    _set_floors(monkeypatch, "shot-value", 1)
    monkeypatch.setattr(V, "_today", lambda: dt.date(2026, 11, 1))  # before 2027's due date
    with pytest.raises(ValueError, match="no game log"):
        V.build_stage("shot-value", [2027], tmp_path, _shot_meta(600, None), allow_partial=True)


def test_full_games_per_season():
    assert [V._full_games(s) for s in (1998, 1999, 2005, 2012, 2020, 2021, 2026)] == [
        1189, 725, 1230, 990, 1059, 1080, 1230,
    ]  # fmt: skip


def test_shot_value_needs_the_raw_store(tmp_path, capsys):
    args = [
        "shot-value",
        "--seasons",
        "2025",
        "--out",
        str(tmp_path),
        "--shots-dir",
        str(FIX / "shots"),
    ]
    with pytest.raises(SystemExit):
        cli.main(args)
    assert "--raw-store-dir" in capsys.readouterr().err


@pytest.mark.parametrize("dtype", [pl.Utf8, pl.Int64])
def test_shot_value_coverage_counts_matching_game_ids(monkeypatch, dtype):
    shots = pl.read_parquet(FIX / "shots" / "shots_2025.parquet")
    ids = shots.filter(pl.col("season_type_id").cast(pl.Utf8) == "2")["game_id"].unique().sort()
    # the log replaces one shot game with another id, dated before the newest night: same count,
    # one logged game unmatched (expected), one shot game the log lacks
    rest = [(g, "2025-04-13") for g in ids.cast(pl.Utf8).to_list()[1:]]
    log = _glog(*rest, ("0022599999", "2025-04-01")).with_columns(pl.col("game_id").cast(dtype))
    monkeypatch.setattr(V, "_game_log", lambda raw, s: log)
    monkeypatch.setattr(V, "_git_sha", lambda path: "x")
    meta = V.shot_value_tables(2025, FIX / "shots", "unused")[1]
    n = ids.len()
    assert meta["games"] == n
    assert meta["game_coverage"] == round((n - 1) / n, 5)
    assert meta["built_games"] == n + 1  # n expected + the shot game the log lacks


# --------------------------------------------------------------------------- tracking


def test_tracking_value_grain_and_columns():
    tables, meta = V.tracking_value_table(2025, str(RAW))
    out = tables["nba_tracking_value_2025"]
    assert out.height == 60
    assert out.select("season", "player_id", "team_id").is_unique().all()
    assert out["player_id"].dtype == pl.Int64 and out["team_id"].dtype == pl.Int64
    for c in (
        "reb_oe",
        "ast_oe",
        "drive_pts_oe",
        "shot_diet_delta",
        "pts_per_touch_oe",
        "rim_protect_pts_saved",
    ):
        assert c in out.columns and out[c].null_count() < out.height, c
    assert "touch_pts" in out.columns and "pts" not in out.columns
    assert out["position_bucket"].null_count() == 0
    assert meta["games"] == 1230
    # over-expected columns are centered: each baseline is the population rate, so they sum to ~0
    for c in ("reb_oe", "ast_oe", "drive_pts_oe"):
        col = out[c].drop_nulls()
        assert abs(col.sum()) < 0.02 * col.abs().sum(), c


def test_tracking_family_fanout_raises(monkeypatch):
    tv = importlib.import_module("sportsdataverse.nba.nba_tracking_value")
    orig = tv.nba_tracking_touch_value
    monkeypatch.setattr(
        tv, "nba_tracking_touch_value", lambda *a, **k: pl.concat([orig(*a, **k)] * 2)
    )
    with pytest.raises(ValueError, match="repeats"):
        V.tracking_value_table(2025, str(RAW))


def test_tracking_store_miss_raises_without_live_call(tmp_path):
    store = tmp_path / "json"
    shutil.copytree(RAW, store)
    (store / "leaguedashptstats/2025/regular-season_passing_totals.json").unlink()
    with pytest.raises(RawStoreMissError):
        V.tracking_value_table(2025, str(store))
    (store / "playerindex/2025.json").unlink()
    with pytest.raises(RawStoreMissError):
        V.tracking_value_table(2025, str(store))
    assert V.tracking_value_table(2026, str(store)) is None  # season not captured yet


def test_url_store_root_refused():
    with pytest.raises(ValueError, match="local raw store only"):
        V.store_json("https://example.invalid/nba_stats/json", "playerindex/2025.json")


# --------------------------------------------------------------------------- playtype


def test_playtype_grain_and_columns(pt_band):
    tables, meta = V.playtype_table(2025, str(RAW))
    out = tables["nba_playtype_2025"]
    assert out.height == 30 and out["team_id"].is_unique().all()
    for c in (
        "season",
        "team_id",
        "team_abbreviation",
        "adj_off",
        "adj_def",
        "adj_net",
        "adj_off_ppp_Transition",
    ):
        assert c in out.columns
    assert out["adj_net"].std() > 0 and out["team_abbreviation"].null_count() == 0
    assert meta["games"] == 1230 and meta["synergy_pts_ratio_max"] <= 1.0
    assert meta["missing_play_type_cells"] == 0 and meta["synergy_pts_out_of_band_teams"] == []
    # no defensive Synergy capture exists for Cut: sdv-py's filled value is nulled
    assert (
        out["adj_def_ppp_Cut"].null_count() == 30 and out["adj_def_ppp_Isolation"].null_count() == 0
    )


def test_playtype_points_band_raises(tmp_path):
    with pytest.raises(ValueError, match="Synergy points / box points"):
        V.build_stage("playtype", [2025], tmp_path, lambda s: V.playtype_table(s, str(RAW)))


def test_playtype_team_missing_from_synergy_is_out_of_band(tmp_path, monkeypatch, pt_band):
    orig = V._synergy_team_totals
    gone = 1610612737
    monkeypatch.setattr(
        V, "_synergy_team_totals",
        lambda raw, s, g: orig(raw, s, g).filter(pl.col("team_id") != gone) if g == "offensive" else orig(raw, s, g),
    )  # fmt: skip
    meta = V.playtype_table(2025, str(RAW))[1]
    assert meta["synergy_pts_out_of_band_teams"] == [gone]  # null ratio, not dropped
    with pytest.raises(ValueError, match="Synergy points / box points"):
        V.build_stage("playtype", [2025], tmp_path, lambda s: V.playtype_table(s, str(RAW)))


@pytest.mark.parametrize(
    "col,value,msg",
    [
        ("adj_off_ppp_Transition", float("nan"), "NaN adjusted"),
        ("adj_off_ppp_Transition", None, "null adj_off_ppp_Transition for a team with input"),
        ("adj_net", None, "null team adjusted"),
    ],
)
def test_playtype_bad_adjusted_ratings_raise(monkeypatch, pt_band, col, value, msg):
    pt = importlib.import_module("sportsdataverse.nba.nba_playtype")
    orig = pt.nba_playtype_ratings

    def broken(*a, **k):
        r = orig(*a, **k)
        first = pl.int_range(pl.len()) == 0
        return r.with_columns(
            pl.when(first).then(pl.lit(value, pl.Float64)).otherwise(pl.col(col)).alias(col)
        )

    monkeypatch.setattr(pt, "nba_playtype_ratings", broken)
    with pytest.raises(ValueError, match=msg):
        V.playtype_table(2025, str(RAW))


def test_playtype_early_season_capture(tmp_path, monkeypatch):
    """The 2027 captures as of 2026-11-01: 88 games, most teams far under the band."""
    tables, meta = V.playtype_table(2027, str(RAW27))
    assert meta["games"] == 88 and tables["nba_playtype_2027"].height == 30
    assert (
        len(meta["synergy_pts_out_of_band_teams"]) == 25 and meta["missing_play_type_cells"] == 197
    )
    build = lambda out, **kw: V.build_stage(  # noqa: E731
        "playtype", [2027], tmp_path / out, lambda s: V.playtype_table(s, str(RAW27)), **kw
    )
    monkeypatch.setattr(V, "_today", lambda: dt.date(2026, 11, 1))  # before the due date: no band
    assert build("a", allow_partial=True)[0]["partial"] is True
    with pytest.raises(ValueError, match="Synergy points / box points"):  # complete-season rules
        build("b")
    monkeypatch.setattr(V, "_today", lambda: dt.date(2026, 11, 20))  # past it: league-wide
    with pytest.raises(ValueError, match="league-wide"):
        build("c", allow_partial=True)
    monkeypatch.setattr(V, "PLAYTYPE_PTS_RATIO_BAND", (0.5, 1.05))
    assert build("d", allow_partial=True)[0]["synergy_pts_ratio_league"] >= 0.5
    # a complete season with null per-play-type cells raises even inside the band
    monkeypatch.setattr(V, "PLAYTYPE_PTS_RATIO_BAND", (0.0, 2.0))
    with pytest.raises(ValueError, match="null per-play-type"):
        build("e")


def _scale_pts(monkeypatch, factor, team=None):
    orig = V._synergy_team_totals

    def scaled(raw, s, g):
        f = orig(raw, s, g)
        if g != "offensive":
            return f
        hit = pl.lit(True) if team is None else pl.col("team_id") == team
        return f.with_columns(
            pts=pl.when(hit).then(pl.col("pts") * factor).otherwise(pl.col("pts"))
        )

    monkeypatch.setattr(V, "_synergy_team_totals", scaled)


def test_playtype_doubled_feed_caught_before_the_due_date(tmp_path, monkeypatch):
    _scale_pts(monkeypatch, 2)  # league 0.6403 -> 1.28
    monkeypatch.setattr(V, "_today", lambda: dt.date(2026, 11, 1))
    with pytest.raises(ValueError, match="league-wide"):
        V.build_stage(
            "playtype",
            [2027],
            tmp_path,
            lambda s: V.playtype_table(s, str(RAW27)),
            allow_partial=True,
        )


def test_playtype_team_ceiling_past_the_due_date(tmp_path, monkeypatch):
    _scale_pts(monkeypatch, 2, team=1610612737)  # one team ~1.6, the league stays under 1.05
    monkeypatch.setattr(V, "PLAYTYPE_PTS_RATIO_BAND", (0.5, 1.05))
    build = lambda out: V.build_stage(  # noqa: E731
        "playtype",
        [2027],
        tmp_path / out,
        lambda s: V.playtype_table(s, str(RAW27)),
        allow_partial=True,
    )
    monkeypatch.setattr(V, "_today", lambda: dt.date(2026, 11, 1))  # before: per team not checked
    build("a")
    monkeypatch.setattr(V, "_today", lambda: dt.date(2026, 11, 20))
    with pytest.raises(ValueError, match="over the ceiling"):
        build("b")


@pytest.mark.parametrize(
    "grouping,play_type,absent",
    [
        ("defensive", "Isolation", False),
        ("offensive", "Transition", True),
    ],  # Transition: no column at all
)
def test_playtype_play_type_missing_on_one_side(
    tmp_path, monkeypatch, pt_band, grouping, play_type, absent
):
    orig = V._synergy_team_totals

    def dropped(raw, s, g):
        f = orig(raw, s, g)
        return f.filter(pl.col("play_type") != play_type) if g == grouping else f

    monkeypatch.setattr(V, "_synergy_team_totals", dropped)
    meta = V.playtype_table(2025, str(RAW))[1]
    assert bool(meta["absent_play_type_columns"]) is absent
    assert meta["missing_play_type_cells"] >= 30  # a whole play type for every team
    with pytest.raises(ValueError, match="null per-play-type"):
        V.build_stage("playtype", [2025], tmp_path, lambda s: V.playtype_table(s, str(RAW)))


def test_playtype_schedule_is_applied(pt_band, monkeypatch):
    base = V.playtype_table(2025, str(RAW))[0]["nba_playtype_2025"].sort("team_id")
    orig = V._schedule
    # every team plays only the first team: a different strength of schedule
    monkeypatch.setattr(
        V, "_schedule", lambda log: orig(log).with_columns(opp_team_id=pl.lit(1610612737, pl.Int64))
    )
    moved = V.playtype_table(2025, str(RAW))[0]["nba_playtype_2025"].sort("team_id")
    assert (base["adj_net"] - moved["adj_net"]).abs().max() > 0.1


def test_playtype_empty_synergy_is_no_input(tmp_path):
    store = tmp_path / "json"
    shutil.copytree(RAW, store)
    for f in (store / "synergyplaytypes/2025").iterdir():
        d = json.loads(f.read_text(encoding="utf-8"))
        for rs in d["resultSets"] if isinstance(d["resultSets"], list) else [d["resultSets"]]:
            rs["rowSet"] = []
        f.write_text(json.dumps(d), encoding="utf-8")
    assert V.playtype_table(2025, str(store)) is None


def test_playtype_store_miss_raises(tmp_path):
    store = tmp_path / "json"
    shutil.copytree(RAW, store)
    (store / "synergyplaytypes/2025/regular-season_cut_defensive_totals.json").unlink()
    with pytest.raises(RawStoreMissError):
        V.playtype_table(2025, str(store))


# --------------------------------------------------------------------------- play context


def _pc_poss():
    from sportsdataverse.nba.nba_possessions import nba_possessions

    return nba_possessions(
        PC_GAME, lineup_source="auto", raw_store_dir=str(PC_RAW), raw_store_readonly=True
    )


def _pc_fetch(root):
    from sportsdataverse.nba.nba_possessions import _fetch_pbp

    return lambda gid: _fetch_pbp(gid, "00", raw_store_dir=str(root), raw_store_readonly=True)


def _pc(poss, root=PC_RAW, **kw):
    return V.play_context_tables(
        2026, compile_season=lambda s: poss, fetch_pbp=_pc_fetch(root), **kw
    )


def test_shot_value_in_progress_per_game_floor_counts_logged_games(tmp_path, monkeypatch, pt_band):
    """Partial, past the due date, shots in 1/4 of the logged games (coverage gate off): the
    per-game floor counts the older missing games and raises."""
    monkeypatch.setattr(V, "_git_sha", lambda path: "x")
    shots = pl.read_parquet(FIX / "shots" / "shots_2025.parquet")
    ids = shots.filter(pl.col("season_type_id").cast(pl.Utf8) == "2")["game_id"].unique()
    n = ids.len()
    fake = [(f"00225{90000 + i:05d}", "2024-11-01") for i in range(3 * n)]  # 4n < 1230: in progress
    log = _glog(*[(g, "2024-11-30") for g in ids.cast(pl.Utf8).to_list()], *fake)
    monkeypatch.setattr(V, "_game_log", lambda raw, s: log)
    tables, _ = V.shot_value_tables(2025, FIX / "shots", "x")
    xfg = tables["nba_shot_xfg_2025"].height
    # a per-game floor the shot games meet (xfg / 2n per game) but the logged games do not
    monkeypatch.setitem(V.STAGES["shot-value"]["floors"], "nba_shot_xfg", ("per_game", xfg / n / 2))
    monkeypatch.setitem(V.STAGES["shot-value"]["floors"], "nba_shot_value", ("count", 1))
    monkeypatch.setattr(V, "_today", lambda: dt.date(2024, 12, 1))  # past 2025's due date
    with pytest.raises(ValueError, match="nba_shot_xfg"):
        V.build_stage(
            "shot-value", [2025], tmp_path, lambda s: V.shot_value_tables(s, FIX / "shots", "x"),
            allow_partial=True,
        )  # fmt: skip


def test_shot_value_tolerates_only_the_newest_night(tmp_path, monkeypatch):
    """Before the due date, real coverage gate: a game missing on the log's newest night passes
    (built_games = the n shot games); one missing on an older night raises (coverage n / (n + 1))."""
    monkeypatch.setattr(V, "_git_sha", lambda path: "x")
    monkeypatch.setattr(V, "_today", lambda: dt.date(2024, 11, 1))  # before 2025's due date
    shots = pl.read_parquet(FIX / "shots" / "shots_2025.parquet")
    ids = shots.filter(pl.col("season_type_id").cast(pl.Utf8) == "2")["game_id"].unique()
    games = [(g, "2024-10-30") for g in ids.cast(pl.Utf8).to_list()]
    monkeypatch.setattr(V, "_game_log", lambda raw, s: _glog(*games))
    n, xfg = ids.len(), V.shot_value_tables(2025, FIX / "shots", "x")[0]["nba_shot_xfg_2025"].height
    # met by n games, not by n + 1 (a tolerated game counted would fail it)
    monkeypatch.setitem(
        V.STAGES["shot-value"]["floors"], "nba_shot_xfg", ("per_game", xfg / (n + 0.5))
    )

    def build(out, missing_date):
        log = _glog(*games, ("0022599999", missing_date))
        monkeypatch.setattr(V, "_game_log", lambda raw, s: log)
        return V.build_stage(
            "shot-value", [2025], tmp_path / out,
            lambda s: V.shot_value_tables(s, FIX / "shots", "x"), allow_partial=True,
        )  # fmt: skip

    row = build("a", "2024-10-31")[0]  # last night, the day before today
    assert (row["games"], row["built_games"], row["game_coverage"]) == (n + 1, n, 1.0)
    with pytest.raises(ValueError, match=f"cover {round(n / (n + 1), 5)}"):
        build("b", "2024-10-29")


def test_expected_games_rule(monkeypatch):
    monkeypatch.setattr(V, "_today", lambda: dt.date(2025, 1, 3))
    log = _glog(("1", "2025-01-01"), ("2", "2025-01-01"), ("3", "2025-01-02"), ("4", "2025-01-02"))
    assert V.expected_games(log, {1, 3}) == {1, 2, 3}  # 4: newest night, missing; 2: older
    assert V.expected_games(log, {1, 2, 3, 4}) == {1, 2, 3, 4}
    # a logged game with no result on either row was never played (2013's canceled BOS-IND)
    wl = log.with_columns(wl=pl.when(pl.col("game_id") == "2").then(None).otherwise(pl.lit("W")))
    assert V.expected_games(wl, {1, 3}) == {1, 3}
    # one row with a result keeps the game expected
    one = log.with_row_index().with_columns(
        wl=pl.when(pl.col("index") == 2).then(None).otherwise(pl.lit("W"))
    )  # rows 2-3 are game "2"
    assert V.expected_games(one.drop("index"), {1, 3}) == {1, 2, 3}
    with pytest.raises(ValueError, match="game_date"):
        V.expected_games(log.drop("game_date"), {1})
    # the newest night is tolerated only within 2 days of today
    monkeypatch.setattr(V, "_today", lambda: dt.date(2025, 1, 5))
    assert V.expected_games(log, {1, 3}) == {1, 2, 3, 4}
    # rows but no expected game: not measurable, never coverage 1.0
    nowl = log.with_columns(wl=pl.lit(None, pl.Utf8))
    with pytest.raises(ValueError, match="expects no games but 2 were built"):
        V._coverage_meta(nowl, {1, 3})


@pytest.mark.parametrize("stage", ["shot-value", "play-context"])
def test_complete_season_final_night_is_expected_once_past(monkeypatch, stage):
    """1,230 logged games, the build missing the final night's 15: tolerated the morning after
    (coverage 1215 / 1215), expected weeks later (coverage 1215 / 1230 = 0.9878)."""
    log = _glog(
        *[(f"{i:010d}", "2026-04-11") for i in range(1215)],
        *[(f"{i:010d}", "2026-04-12") for i in range(1215, 1230)],
    )
    built = set(range(1215))
    monkeypatch.setattr(V, "_today", lambda: dt.date(2026, 4, 13))
    meta = {**V._coverage_meta(log, built), "xfg_gap_before_recenter": 0.0}
    assert (meta["games"], meta["built_games"], meta["game_coverage"]) == (1230, 1215, 1.0)
    V._gate(stage, 2026, meta, partial=False, early=False)
    monkeypatch.setattr(V, "_today", lambda: dt.date(2026, 6, 1))
    meta = {**V._coverage_meta(log, built), "xfg_gap_before_recenter": 0.0}
    assert (meta["built_games"], meta["game_coverage"]) == (1230, round(1215 / 1230, 5))
    with pytest.raises(ValueError, match="0.9878"):
        V._gate(stage, 2026, meta, partial=False, early=False)


def test_play_context_tables():
    tables, meta = _pc(_pc_poss(), lineup_min_poss=5)
    team, player = tables["nba_play_context_team_2026"], tables["nba_play_context_player_2026"]
    lineup, shots = tables["nba_play_context_lineup_2026"], tables["nba_play_context_shots_2026"]
    assert team.height == 2 and team["offense_team_id"].is_unique().all()
    assert player.select("player_id", "offense_team_id").is_unique().all() and player.height >= 10
    assert lineup["lineup_id"].is_unique().all() and lineup["poss"].min() >= 5
    assert {"game_id", "possession_number", "shot_value", "shot_made", "shot_context"} <= set(
        shots.columns
    )
    assert all(f["season"].unique().to_list() == [2026] for f in tables.values())
    assert meta["games"] == 1 and meta["lineup_coverage"] >= V.MIN_LINEUP_COVERAGE
    # one shared baseline: team and lineup Pts+/Poss are computed against the same league value
    assert meta["league_non_transition_ppp"] > 0
    assert meta["lineup_min_poss"] == 5 and meta["game_coverage"] is None  # no log given
    assert _pc(None) is None


def _glog(*games):
    """A game log frame (two team rows per game) from ``(game_id, game_date)`` pairs."""
    return pl.DataFrame(
        {"game_id": [g for g, _ in games for _ in (0, 1)], "game_date": [d for _, d in games for _ in (0, 1)]}
    )  # fmt: skip


def test_play_context_per_game_floor_tolerates_only_the_newest_night(tmp_path, monkeypatch):
    """REAL floors, before the due date: 1 of 2 logged games compiled."""
    poss = _pc_poss()
    monkeypatch.setattr(V, "_today", lambda: dt.date(2025, 11, 1))  # before 2026's due date

    def build(out, *games):
        return V.build_stage(
            "play-context", [2026], tmp_path / out,
            lambda s: _pc(poss, lineup_min_poss=5, game_log=_glog(*games)), allow_partial=True,
        )  # fmt: skip

    # the missing game is on the log's newest night (its pbp may land tomorrow): the floor counts 1
    built = build("a", (PC_GAME, "2025-11-01"), ("0022500999", "2025-11-02"))
    row = built[0]
    assert (row["games"], row["built_games"], row["game_coverage"]) == (2, 1, 1.0)
    # an older missing game is expected: coverage 1 / 2, before the due date too
    with pytest.raises(ValueError, match="compiled 0.5"):
        build("b", ("0022500999", "2025-10-31"), (PC_GAME, "2025-11-01"))


def test_play_context_game_coverage_against_the_log(tmp_path, monkeypatch):
    poss = _pc_poss()
    gid = poss["game_id"].unique().to_list()
    two = _glog(*[(g, "2025-11-01") for g in gid], ("0022500999", "2025-10-31"))
    meta = _pc(poss, lineup_min_poss=5, game_log=two)[1]
    assert meta["games"] == 2 and meta["game_coverage"] == 0.5  # the compiler skipped a game
    one = _glog(*[(g, "2025-11-01") for g in gid])
    assert _pc(poss, lineup_min_poss=5, game_log=one)[1]["game_coverage"] == 1.0
    _set_floors(monkeypatch, "play-context", 1)
    build = lambda out, **kw: V.build_stage(  # noqa: E731
        "play-context", [2027], tmp_path / out, lambda s: (_pc(poss, lineup_min_poss=1, game_log=two)[0], meta), **kw
    )  # fmt: skip
    with pytest.raises(ValueError, match="compiled 0.5"):
        build("a")
    for i, today in enumerate((dt.date(2026, 11, 1), dt.date(2026, 12, 1))):  # either side of due
        monkeypatch.setattr(V, "_today", lambda: today)
        with pytest.raises(ValueError, match="compiled 0.5"):
            build(f"b{i}", allow_partial=True)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.with_columns(pl.col("offense_team_id").reverse()),
        # a shift of 2 keeps the alternating offense; the order index still catches it
        lambda p: p.with_columns(pl.col("start_order_index").shift(2).fill_null(-1)),
        lambda p: p.with_columns(pl.col("points") + 1),
    ],
)
def test_play_context_drift_raises(mutate):
    with pytest.raises(ValueError, match="disagree"):
        _pc(mutate(_pc_poss()))


def test_play_context_join_contract():
    poss = _pc_poss()
    with pytest.raises(ValueError, match="repeat"):
        _pc(pl.concat([poss, poss.head(1)]))
    with pytest.raises(TypeError, match="possession_number dtype"):
        _pc(poss.with_columns(pl.col("possession_number").cast(pl.Float64)))
    with pytest.raises(ValueError, match="lineup coverage"):
        _pc(poss.with_columns(pl.lit(None, pl.Int64).alias("off_player_1")))


def test_play_context_pbp_miss_raises(tmp_path):
    with pytest.raises(RawStoreMissError):
        _pc(_pc_poss(), root=tmp_path)


# --------------------------------------------------------------------------- guards


def _tables(n, games=1230):
    return lambda s: (
        {f"nba_playtype_{s}": pl.DataFrame({"season": [s] * n, "team_id": list(range(n))})},
        {
            "games": games,
            "synergy_pts_out_of_band_teams": [],
            "missing_play_type_cells": 0,
            "absent_play_type_columns": [],
            "synergy_pts_ratio_league": 0.9,
        },
    )


def test_build_stage_floors_and_missing_seasons(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "_today", lambda: dt.date(2026, 1, 15))
    with pytest.raises(ValueError, match="row floor"):
        V.build_stage("playtype", [2025], tmp_path / "a", _tables(29))
    assert not list((tmp_path / "a").glob("*.parquet"))  # nothing written under the floor
    with pytest.raises(ValueError, match="row floor"):  # teams are exact, partial or not
        V.build_stage("playtype", [2026], tmp_path / "a2", _tables(29), allow_partial=True)
    # an older season under the floor raises even with allow_partial
    with pytest.raises(ValueError, match="row floor"):
        V.build_stage(
            "playtype", [2025, 2026], tmp_path / "c",
            lambda s: _tables(29 if s < 2026 else 30)(s), allow_partial=True,
        )  # fmt: skip
    # newest with no input: raises past its due date, skipped before it; an earlier one: raises
    with pytest.raises(ValueError, match="past its due date"):
        V.build_stage(
            "playtype", [2025, 2026], tmp_path / "d", lambda s: _tables(30)(s) if s < 2026 else None
        )
    monkeypatch.setattr(V, "_today", lambda: dt.date(2025, 11, 1))
    built = V.build_stage(
        "playtype", [2025, 2026], tmp_path / "e", lambda s: _tables(30)(s) if s < 2026 else None
    )
    assert [b["season"] for b in built] == [2025]
    with pytest.raises(ValueError, match="no input"):
        V.build_stage(
            "playtype", [2024, 2025], tmp_path / "f", lambda s: None if s < 2025 else _tables(30)(s)
        )
    files = sorted(p.name for p in (tmp_path / "e").iterdir())
    assert files == [f"nba_playtype_2025.{e}" for e in ("csv", "parquet", "rds")]
    row = built[0]
    assert (
        row["partial"] is False
        and row["games"] == 1230
        and row["sdv_py_version"]
        and row["generated_at"]
    )


def test_per_game_floor_not_waived_before_due(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "_today", lambda: dt.date(2026, 11, 1))  # before 2027's due date
    small = lambda n_xfg: lambda s: (  # noqa: E731
        {f"nba_shot_value_{s}": pl.DataFrame({"a": [1]}), f"nba_shot_xfg_{s}": pl.DataFrame({"a": range(n_xfg)})},
        {"games": 10, "game_coverage": 1.0, "xfg_gap_before_recenter": 0.0},
    )  # fmt: skip
    # the count floor (300 players) is waived; 1,500 xfg rows over 10 games meet 140 / game
    assert V.build_stage("shot-value", [2027], tmp_path / "a", small(1500), allow_partial=True)
    with pytest.raises(ValueError, match="row floor"):  # 1,000 < 140 x 10: never waived
        V.build_stage("shot-value", [2027], tmp_path / "b", small(1000), allow_partial=True)


def test_an_input_scoring_to_zero_rows_meets_the_floor_not_the_no_input_skip(tmp_path, monkeypatch):
    def pc(team=30, lineup=50, every=None):
        def build(s):
            n = {"team": team, "player": 500, "lineup": lineup, "shots": 2000}
            return (
                {f"nba_play_context_{t}_{s}": pl.DataFrame({"x": range(every if every is not None else k)}) for t, k in n.items()},
                {"games": 10, "game_coverage": 1.0},
            )  # fmt: skip

        return build

    monkeypatch.setattr(V, "_today", lambda: dt.date(2026, 11, 1))  # before 2027's due date
    with pytest.raises(ValueError, match="row floor"):  # complete: 0 rows meet the floor
        V.build_stage("play-context", [2027], tmp_path / "a", pc(every=0))
    # early, the per-game shots floor still raises on an empty input with games played
    with pytest.raises(ValueError, match="row floor"):
        V.build_stage("play-context", [2027], tmp_path / "a2", pc(every=0), allow_partial=True)

    # the nightly waives a count floor, but a season of empty tables is never written
    def empty(s):
        return {f"nba_tracking_value_{s}": pl.DataFrame(schema={"player_id": pl.Int64})}, {
            "games": 10
        }

    with pytest.raises(ValueError, match="row floor"):  # complete
        V.build_stage("tracking-value", [2027], tmp_path / "t", empty)
    assert V.build_stage("tracking-value", [2027], tmp_path / "b", empty, allow_partial=True) == []
    assert not list((tmp_path / "b").iterdir())
    # nor one with an empty team table; an empty lineup table (no lineup at min_poss yet) is
    assert (
        V.build_stage("play-context", [2027], tmp_path / "c", pc(team=0), allow_partial=True) == []
    )
    built = V.build_stage("play-context", [2027], tmp_path / "d", pc(lineup=0), allow_partial=True)
    assert built[0]["rows"]["nba_play_context_lineup"] == 0
    assert (tmp_path / "d" / "nba_play_context_lineup_2027.parquet").is_file()
    # a builder that returns no tables is "no input", not a KeyError
    assert V.build_stage("play-context", [2027], tmp_path / "e", lambda s: ({}, {})) == []


def test_partial_floors_waived_only_before_due_then_scaled(tmp_path, monkeypatch):
    def lineups(n, games):
        return lambda s: (
            {
                f"nba_play_context_team_{s}": pl.DataFrame({"t": range(30)}),
                f"nba_play_context_player_{s}": pl.DataFrame({"p": range(500)}),
                f"nba_play_context_lineup_{s}": pl.DataFrame({"l": range(n)}),
                f"nba_play_context_shots_{s}": pl.DataFrame({"x": range(200 * games)}),
            },
            {"games": games, "game_coverage": 1.0},
        )

    monkeypatch.setattr(V, "_today", lambda: dt.date(2026, 11, 1))  # before 2027's due date
    built = V.build_stage(
        "play-context", [2027], tmp_path / "a", lineups(5, 80), allow_partial=True
    )
    assert built[0]["partial"] is True
    monkeypatch.setattr(
        V, "_today", lambda: dt.date(2026, 12, 13)
    )  # past it: floors scale with games
    V.build_stage("play-context", [2027], tmp_path / "b", lineups(182, 355), allow_partial=True)
    # 2026 had 79 lineups at 200 games: linear floor ceil(400 x 200/1230) = 66
    V.build_stage("play-context", [2027], tmp_path / "b2", lineups(79, 200), allow_partial=True)
    with pytest.raises(ValueError, match="row floor"):  # 400 x 355/1230 = 116 > 100
        V.build_stage("play-context", [2027], tmp_path / "c", lineups(100, 355), allow_partial=True)
    with pytest.raises(ValueError, match="row floor"):  # without --allow-partial: the full floor
        V.build_stage("play-context", [2027], tmp_path / "d", lineups(182, 355))


def _cli(stage, out, *extra):
    if stage == "shot-value":
        src = ["--seasons", "2025", "--shots-dir", str(FIX / "shots"), "--raw-store-dir", str(RAW)]
    elif stage == "play-context":
        src = ["--seasons", "2026", "--raw-store-dir", str(PC_RAW), "--lineup-min-poss", "5"]
    else:
        src = ["--seasons", "2025", "--raw-store-dir", str(RAW)]
    return cli.main([stage, "--out", str(out), *src, *extra])


STAGE_IDS = ["shot-value", "tracking-value", "playtype", "play-context"]


def _pc_log(monkeypatch, *extra, root=PC_RAW, date="2025-11-02"):
    """PC_RAW holds no 2026 game log: serve the fixture game's, plus *extra* game ids on *date*
    (default the next, newest, night), for *root*."""
    orig = V._game_log
    log = _glog((PC_GAME, "2025-11-01"), *[(g, date) for g in extra])
    monkeypatch.setattr(V, "_game_log", lambda raw, s: log if Path(raw) == root else orig(raw, s))


@pytest.fixture
def stub_compile(monkeypatch):
    """play-context's season compile returns the fixture game's possessions; its log has that game."""
    import sportsdataverse.nba as sdv_nba

    poss = _pc_poss()
    monkeypatch.setattr(sdv_nba, "compile_nba_season", lambda s, **k: poss)
    _pc_log(monkeypatch)
    return poss


def test_cli_play_context_game_coverage(tmp_path, monkeypatch, uploads, stub_compile):
    """The log has an older game the compiler did not return: 0.5 coverage, always raises."""
    _set_floors(monkeypatch, "play-context", 1)
    _pc_log(monkeypatch, "0022500999", date="2025-10-31")
    monkeypatch.setattr(V, "_today", lambda: dt.date(2025, 12, 1))  # past 2026's due date
    with pytest.raises(ValueError, match="compiled 0.5"):
        _cli("play-context", tmp_path / "a", "--allow-partial")
    with pytest.raises(ValueError, match="compiled 0.5"):  # complete season
        _cli("play-context", tmp_path / "b")
    monkeypatch.setattr(V, "_today", lambda: dt.date(2025, 11, 1))  # before it
    with pytest.raises(ValueError, match="compiled 0.5"):
        _cli("play-context", tmp_path / "c", "--allow-partial")
    assert uploads == []


def test_cli_play_context_complete_season_needs_the_game_log(
    tmp_path, monkeypatch, uploads, stub_compile
):
    _set_floors(monkeypatch, "play-context", 1)
    monkeypatch.setattr(V, "_game_log", lambda raw, s: None)
    with pytest.raises(ValueError, match="no game log"):
        _cli("play-context", tmp_path)
    monkeypatch.setattr(V, "_today", lambda: dt.date(2025, 11, 1))  # partial, before the due date
    with pytest.raises(ValueError, match="no game log"):
        _cli("play-context", tmp_path / "p", "--allow-partial")


def test_play_context_cache_scoped_to_sdv_commit_and_raw_rewrites(tmp_path, monkeypatch, uploads):
    import subprocess
    from importlib.metadata import distribution

    import sportsdataverse.nba as sdv_nba

    seen = {}
    poss = _pc_poss()
    monkeypatch.setattr(sdv_nba, "compile_nba_season", lambda s, **k: seen.update(k) or poss)
    _pc_log(monkeypatch)
    _set_floors(monkeypatch, "play-context", 1)
    vcs = json.loads(distribution("sportsdataverse").read_text("direct_url.json") or "{}")
    sdv = (vcs.get("vcs_info") or {}).get("commit_id", "")[:12] or V._pkg_version("sportsdataverse")
    assert _cli("play-context", tmp_path / "o", "--cache-dir", str(tmp_path / "c")) == 0
    scope = Path(seen["cache_dir"]).name
    shallow = subprocess.run(
        ["git", "-C", str(PC_RAW), "rev-parse", "--is-shallow-repository"],
        capture_output=True, text=True,
    ).stdout.strip()  # fmt: skip
    assert Path(seen["cache_dir"]).parent == tmp_path / "c"
    assert seen["resume"] is (shallow == "false")
    # a full (non-shallow) clone resumes, whatever CI's checkout depth
    repo = tmp_path / "full"
    shutil.copytree(PC_RAW, repo)
    for k in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{k}_NAME", "t")
        monkeypatch.setenv(f"GIT_{k}_EMAIL", "t@example.com")
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "m"]):
        subprocess.run(["git", "-C", str(repo), *cmd], check=True, capture_output=True)
    _pc_log(monkeypatch, root=repo)
    assert _cli("play-context", tmp_path / "o3", "--raw-store-dir", str(repo)) == 0
    assert seen["resume"] is True and Path(seen["cache_dir"]).name.endswith("-raw_none")
    assert scope.startswith(f"play_context-sdv_{sdv}-raw_")
    # no --cache-dir: stage 01's root, still scoped (never its unscoped per-game files)
    monkeypatch.setenv("SDV_PY_NBA_CACHE_DIR", str(tmp_path / "env"))
    assert _cli("play-context", tmp_path / "o2") == 0
    assert Path(seen["cache_dir"]) == tmp_path / "env" / scope
    # a store outside git: unknown rewrites, so never resume
    d, resume = V._pc_cache_dir(str(tmp_path / "c"), str(tmp_path))
    assert d.name.endswith("-raw_nogit") and resume is False
    card = (tmp_path / "o" / "nba_play_context_card.json").read_text(encoding="utf-8")
    meta = json.loads(card)["seasons"][0]
    assert meta["lineup_min_poss"] == 5


def test_pc_cache_scope_moves_on_a_rewrite_not_on_an_add(tmp_path, monkeypatch):
    import subprocess

    for k in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{k}_NAME", "t")
        monkeypatch.setenv(f"GIT_{k}_EMAIL", "t@example.com")
    repo = tmp_path / "raw"
    (repo / "playbyplayv3").mkdir(parents=True)
    (repo / "boxscoretraditionalv3").mkdir()

    def commit(rel, body=None):
        f = repo / rel
        f.unlink() if body is None else f.write_text(body)
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
        subprocess.run(
            ["git", "-C", str(repo), "commit", "-qm", "m"], check=True, capture_output=True
        )
        return V._pc_cache_dir(str(tmp_path / "c"), str(repo))

    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    first, resume = commit("playbyplayv3/a.json", "{1}")
    assert resume is True and first.name.endswith("-raw_none")
    assert commit("playbyplayv3/b.json", "{2}")[0] == first  # the nightly add
    assert commit("boxscoretraditionalv3/x.json", "{3}")[0] == first  # not a scoped path
    rewritten = commit("playbyplayv3/a.json", "{1b}")[0]
    assert rewritten != first and len(rewritten.name.rsplit("-raw_", 1)[1]) == 40  # full sha
    assert commit("playbyplayv3/b.json")[0] not in (first, rewritten)  # a delete
    # a shallow clone cannot show a rewrite: never resume
    shallow = tmp_path / "shallow"
    subprocess.run(
        ["git", "clone", "-q", "--depth", "1", repo.as_uri(), str(shallow)],
        check=True, capture_output=True,
    )  # fmt: skip
    d, resume = V._pc_cache_dir(str(tmp_path / "c"), str(shallow))
    assert d.name.endswith("-raw_nogit") and resume is False


@pytest.mark.parametrize(
    "used, rotation_on_disk, already_gone, kept",
    [
        ("pbp", False, False, False),
        ("quarter_box", False, False, False),
        ("pbp", True, False, False),  # rotation rejected: a later quarter box would change it
        ("quarter_box", True, False, False),
        ("rotation", True, False, True),
        ("pbp", True, True, False),  # another build evicted it first: no error
    ],
)
def test_play_context_evicts_a_fallback_lineup_game(
    tmp_path, monkeypatch, uploads, used, rotation_on_disk, already_gone, kept
):
    """Any game whose lineups did not come from its rotation is evicted after the compile."""
    import sportsdataverse.nba as sdv_nba
    from sportsdataverse.nba.nba_season_compile import _game_cache_key

    raw = tmp_path / "raw"
    shutil.copytree(PC_RAW, raw)
    if not rotation_on_disk:
        (raw / "gamerotation" / "2026" / f"{PC_GAME}.json").unlink()

    poss = _pc_poss().with_columns(pl.lit(used).alias("lineup_source"))

    def compile_season(s, **k):  # the compiler caches every game it builds
        f = Path(k["cache_dir"]) / _game_cache_key(PC_GAME, "auto")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
        if already_gone:
            f.unlink()
        return poss

    monkeypatch.setattr(sdv_nba, "compile_nba_season", compile_season)
    _pc_log(monkeypatch, root=raw)
    _set_floors(monkeypatch, "play-context", 1)
    extra = ["--cache-dir", str(tmp_path / "c"), "--raw-store-dir", str(raw)]  # last one wins
    assert _cli("play-context", tmp_path / "o", *extra) == 0
    cached = list((tmp_path / "c").rglob(_game_cache_key(PC_GAME, "auto")))
    assert bool(cached) is kept


def test_cli_play_context_per_game_floor_counts_compiled_games(
    tmp_path, monkeypatch, uploads, stub_compile
):
    """REAL floors: the log has 2 games, the compiler returned 1 (a pbp not yet captured)."""
    _pc_log(monkeypatch, "0022500999")
    monkeypatch.setattr(V, "_today", lambda: dt.date(2025, 11, 1))  # before 2026's due date
    assert _cli("play-context", tmp_path, "--allow-partial") == 0
    row = json.loads((tmp_path / "nba_play_context_card.json").read_text(encoding="utf-8"))[
        "seasons"
    ][0]
    assert row["games"] == 2 and row["built_games"] == 1
    assert row["rows"]["nba_play_context_shots"] >= V.MIN_PLAY_CONTEXT_SHOTS_PER_GAME


def test_a_builder_omitting_a_floor_table_scores_it_zero_rows(tmp_path):
    def build(s):
        tables = {f"nba_play_context_{t}_{s}": pl.DataFrame({"x": range(n)}) for t, n in (("team", 30), ("player", 500), ("shots", 2000))}  # fmt: skip
        return tables, {"games": 10, "game_coverage": 1.0}

    with pytest.raises(ValueError, match=r"'nba_play_context_lineup': \(0, "):
        V.build_stage("play-context", [2027], tmp_path, build)


@pytest.mark.parametrize("stage", STAGE_IDS)
def test_cli_no_publish_flag_uploads_nothing(
    stage, tmp_path, uploads, monkeypatch, capsys, pt_band, stub_compile
):
    _set_floors(monkeypatch, stage, 1)
    assert _cli(stage, tmp_path) == 0
    assert uploads == [] and "publish: skipped" in capsys.readouterr().out
    card = json.loads(
        (tmp_path / f"{V.STAGES[stage]['tag']}_card.json").read_text(encoding="utf-8")
    )
    row = card["seasons"][0]
    assert (
        row["sdv_py_version"]
        and row["generated_at"]
        and row["partial"] is False
        and card["caveats"]
    )
    assert "inputs" in row


@pytest.mark.parametrize("stage", STAGE_IDS)
def test_cli_publish_and_dry_run(stage, tmp_path, uploads, monkeypatch, pt_band, stub_compile):
    _set_floors(monkeypatch, stage, 1)
    tag = V.STAGES[stage]["tag"]
    assert _cli(stage, tmp_path / "d", "--dry-run") == 0
    assert all(c["dry_run"] for c in uploads)
    assert _cli(stage, tmp_path / "p", "--publish") == 0
    published = [f for c in uploads if not c["dry_run"] for f in c["files"]]
    assert f"{tag}_card.json" in published
    assert {Path(f).suffix for f in published} == {".parquet", ".rds", ".csv", ".json"}
    assert {c["tag"] for c in uploads} == {tag}


def test_cli_custom_tag_names_and_merges_its_card(tmp_path, uploads, monkeypatch, pt_band):
    seen = []
    monkeypatch.setattr(
        builders, "published_model_card",
        lambda repo, tag, name: seen.append((tag, name)) or {"seasons": [{"season": 2024, "rows": {}}]},
    )  # fmt: skip
    assert _cli("playtype", tmp_path, "--publish", "--tag", "x_test") == 0
    assert seen == [("x_test", "x_test_card.json")]
    card = json.loads((tmp_path / "x_test_card.json").read_text(encoding="utf-8"))
    assert [r["season"] for r in card["seasons"]] == [2024, 2025]


def test_cli_card_not_uploaded_after_a_failed_data_upload(tmp_path, monkeypatch, pt_band):
    calls = []

    def fake(artifacts_dir, tag, repo, **kw):
        calls.append(kw.get("pattern", "data"))
        return {"uploaded": 0, "failed": ["x.parquet"], "skipped": [], "files": []}

    monkeypatch.setattr(V, "upload_artifacts", fake)
    monkeypatch.setattr(builders, "published_model_card", lambda repo, tag, name: None)
    assert _cli("playtype", tmp_path, "--publish") == 1
    assert calls == ["data"]


@pytest.mark.parametrize("stage", STAGE_IDS)
def test_cli_floor_raises_and_uploads_nothing(
    stage, tmp_path, uploads, monkeypatch, pt_band, stub_compile
):
    _set_floors(monkeypatch, stage, 10**9)
    with pytest.raises(ValueError, match="row floor"):
        _cli(stage, tmp_path, "--publish")
    assert uploads == []


@pytest.mark.parametrize("stage", STAGE_IDS)
def test_cli_nothing_built(stage, tmp_path, uploads, capsys, monkeypatch):
    import sportsdataverse.nba as sdv_nba

    monkeypatch.setattr(sdv_nba, "compile_nba_season", lambda s, **k: None)
    empty = tmp_path / "empty"
    empty.mkdir()
    shots = ["--shots-dir", str(empty)] if stage == "shot-value" else []
    args = [stage, "--seasons", "2025", "--out", str(tmp_path / "o"), *shots]
    args += ["--raw-store-dir", str(empty), "--publish"]
    monkeypatch.setattr(V, "_today", lambda: BEFORE_DUE)
    assert cli.main(args) == 0 and uploads == [] and "no season built" in capsys.readouterr().out
    monkeypatch.setattr(V, "_today", lambda: dt.date(2025, 1, 1))  # past 2025's due date: a fault
    with pytest.raises(ValueError, match="past its due date"):
        cli.main(args)
    assert uploads == []


def test_cli_refuses_out_with_other_tables(tmp_path, uploads):
    (tmp_path / "nba_player_impact_2025.parquet").write_bytes(b"x")
    with pytest.raises(SystemExit, match="other tables' files"):
        _cli("playtype", tmp_path, "--publish")
    assert uploads == []


def test_cli_custom_tag_does_not_admit_other_tables(tmp_path, uploads):
    (tmp_path / "nba_tracking_value_2025.parquet").write_bytes(b"x")
    with pytest.raises(SystemExit, match="other tables"):
        _cli("shot-value", tmp_path, "--tag", "nba_tracking_value", "--dry-run")
    assert uploads == []


def test_cli_refuses_url_store(tmp_path):
    with pytest.raises(SystemExit, match="local checkout"):
        cli.main(
            [
                "playtype",
                "--seasons",
                "2025",
                "--out",
                str(tmp_path),
                "--raw-store-dir",
                "https://x.invalid/j",
            ]
        )


def test_cli_rejects_pre_era_season(tmp_path):
    with pytest.raises(SystemExit, match="start at 2014"):
        cli.main(
            [
                "tracking-value",
                "--seasons",
                "2010",
                "--out",
                str(tmp_path),
                "--raw-store-dir",
                str(RAW),
            ]
        )


def test_merge_card_keeps_published_seasons(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"seasons": [{"season": 2025, "rows": {"a": 2}}]}), encoding="utf-8")
    V.merge_card(
        p, {"seasons": [{"season": 2024, "rows": {"a": 1}}, {"season": 2025, "rows": {"a": 9}}]}
    )
    assert json.loads(p.read_text(encoding="utf-8"))["seasons"] == [
        {"season": 2024, "rows": {"a": 1}},
        {"season": 2025, "rows": {"a": 2}},
    ]


def test_runner_script_parses():
    import subprocess

    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("no bash")
    script = Path(__file__).resolve().parents[1] / "scripts" / "run_value_stages.sh"
    assert subprocess.run([bash, "-n", str(script)], capture_output=True).returncode == 0
