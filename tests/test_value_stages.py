"""Stages 10-13 (nba_model_publish/value_stages.py): offline builds, guards, opt-in publish.

Real trimmed 2024-25 inputs live in tests/fixtures/value_stages/ (see its README); play context
reuses game 0022500175 from tests/fixtures/raw/. No test touches the network: the live
stats.nba.com wrappers are patched to raise, and the uploader is a fake.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import polars as pl
import pytest
from nba_model_publish import cli
from nba_model_publish import value_stages as V
from sportsdataverse.errors import RawStoreMissError

FIX = Path(__file__).parent / "fixtures" / "value_stages"
RAW = FIX / "raw" / "nba_stats" / "json"
PC_RAW = Path(__file__).parent / "fixtures" / "raw" / "nba_stats" / "json"
PC_GAME = "0022500175"


@pytest.fixture(autouse=True)
def _no_live(monkeypatch):
    """Any stats.nba.com wrapper these stages could reach raises instead of calling out."""
    import importlib

    # import_module, not `import a.b as c`: the package re-exports same-named functions over the modules
    pos = importlib.import_module("sportsdataverse.nba.nba_player_positions")
    stats = importlib.import_module("sportsdataverse.nba.nba_stats")
    tv = importlib.import_module("sportsdataverse.nba.nba_tracking_value")

    def boom(*a, **k):
        raise AssertionError("live stats.nba.com call")

    monkeypatch.setattr(tv, "nba_stats_leaguedashptstats", boom)
    monkeypatch.setattr(pos, "nba_stats_playerindex", boom)
    monkeypatch.setattr(stats, "nba_stats_playbyplayv3", boom)
    monkeypatch.setattr(V, "published_card", boom)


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
    monkeypatch.setattr(V, "published_card", lambda repo, tag: None)
    return calls


def _low_floors(monkeypatch, stage):
    monkeypatch.setitem(V.STAGES[stage], "floors", {k: 1 for k in V.STAGES[stage]["floors"]})


# --------------------------------------------------------------------------- builders


def test_shot_value_grain_and_columns():
    out = V.shot_value_tables(2025, FIX / "shots")
    value, xfg = out["nba_shot_value_2025"], out["nba_shot_xfg_2025"]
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
        "shot_distance", "x_legacy", "y_legacy", "action_type", "sub_type", "shot_result", "xfg", "xpoints",
    ]  # fmt: skip
    assert xfg["game_id"].dtype == pl.Utf8 and xfg[
        "game_id"
    ].str.len_chars().unique().to_list() == [10]
    assert xfg["xfg"].is_between(0, 1).all()
    assert set(xfg["season_type_id"].unique()) > {
        "2"
    }  # per-shot keeps playoffs; talent reads "2" only
    assert V.shot_value_tables(2025, FIX / "nope") is None


def test_tracking_value_grain_and_columns():
    out = V.tracking_value_table(2025, str(RAW))["nba_tracking_value_2025"]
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


def test_playtype_grain_and_columns():
    out = V.playtype_table(2025, str(RAW))["nba_playtype_2025"]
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
    assert out["adj_net"].std() > 0


def test_playtype_store_miss_raises(tmp_path):
    store = tmp_path / "json"
    shutil.copytree(RAW, store)
    (store / "synergyplaytypes/2025/regular-season_cut_defensive_totals.json").unlink()
    with pytest.raises(RawStoreMissError):
        V.playtype_table(2025, str(store))


def _pc_poss():
    from sportsdataverse.nba.nba_possessions import nba_possessions

    return nba_possessions(
        PC_GAME, lineup_source="auto", raw_store_dir=str(PC_RAW), raw_store_readonly=True
    )


def _pc_fetch(root):
    from sportsdataverse.nba.nba_possessions import _fetch_pbp

    return lambda gid: _fetch_pbp(gid, "00", raw_store_dir=str(root), raw_store_readonly=True)


def test_play_context_tables():
    poss = _pc_poss()
    out = V.play_context_tables(
        2026, compile_season=lambda s: poss, fetch_pbp=_pc_fetch(PC_RAW), lineup_min_poss=5
    )
    team, player = out["nba_play_context_team_2026"], out["nba_play_context_player_2026"]
    lineup, shots = out["nba_play_context_lineup_2026"], out["nba_play_context_shots_2026"]
    assert team.height == 2 and team["offense_team_id"].is_unique().all()
    assert player.select("player_id", "offense_team_id").is_unique().all() and player.height >= 10
    assert lineup["lineup_id"].is_unique().all() and lineup["poss"].min() >= 5
    assert {"game_id", "possession_number", "shot_value", "shot_made", "shot_context"} <= set(
        shots.columns
    )
    assert all(f["season"].unique().to_list() == [2026] for f in out.values())
    assert (
        V.play_context_tables(2026, compile_season=lambda s: None, fetch_pbp=_pc_fetch(PC_RAW))
        is None
    )


def test_play_context_offense_drift_raises():
    poss = _pc_poss().with_columns(pl.col("offense_team_id").reverse())
    with pytest.raises(ValueError, match="changed offense"):
        V.play_context_tables(2026, compile_season=lambda s: poss, fetch_pbp=_pc_fetch(PC_RAW))


def test_play_context_pbp_miss_raises(tmp_path):
    poss = _pc_poss()
    with pytest.raises(RawStoreMissError):
        V.play_context_tables(2026, compile_season=lambda s: poss, fetch_pbp=_pc_fetch(tmp_path))


# --------------------------------------------------------------------------- guards


def _tables(n):
    return lambda s: {
        f"nba_playtype_{s}": pl.DataFrame({"season": [s] * n, "team_id": list(range(n))})
    }


def test_build_stage_floor_and_missing_seasons(tmp_path):
    with pytest.raises(ValueError, match="row floor"):
        V.build_stage("playtype", [2025], tmp_path / "a", _tables(20))
    assert not list((tmp_path / "a").glob("*.parquet"))  # nothing written under the floor
    # the newest season is exempt only with allow_partial
    built = V.build_stage("playtype", [2024, 2025], tmp_path / "b", lambda s: _tables(30 if s < 2025 else 20)(s),
                          allow_partial=True)  # fmt: skip
    assert [b["season"] for b in built] == [2024, 2025]
    with pytest.raises(
        ValueError, match="row floor"
    ):  # an older season under the floor still raises
        V.build_stage("playtype", [2024, 2025], tmp_path / "c", lambda s: _tables(20 if s < 2025 else 30)(s),
                      allow_partial=True)  # fmt: skip
    # newest with no input: skipped; an earlier one: raises
    built = V.build_stage(
        "playtype", [2024, 2025], tmp_path / "d", lambda s: _tables(30)(s) if s < 2025 else None
    )
    assert [b["season"] for b in built] == [2024]
    with pytest.raises(ValueError, match="no input"):
        V.build_stage(
            "playtype", [2024, 2025], tmp_path / "e", lambda s: None if s < 2025 else _tables(30)(s)
        )
    files = sorted(p.name for p in (tmp_path / "b").iterdir())
    assert files == [
        f"nba_playtype_{s}.{e}" for s in (2024, 2025) for e in ("csv", "parquet", "rds")
    ]


def _cli(stage, out, *extra):
    src = (
        ["--shots-dir", str(FIX / "shots")]
        if stage == "shot-value"
        else ["--raw-store-dir", str(RAW)]
    )
    return cli.main([stage, "--seasons", "2025", "--out", str(out), *src, *extra])


@pytest.mark.parametrize("stage", ["shot-value", "tracking-value", "playtype"])
def test_cli_no_publish_flag_uploads_nothing(stage, tmp_path, uploads, monkeypatch, capsys):
    _low_floors(monkeypatch, stage)
    assert _cli(stage, tmp_path) == 0
    assert uploads == [] and "publish: skipped" in capsys.readouterr().out
    card = json.loads(
        (tmp_path / f"{V.STAGES[stage]['tag']}_card.json").read_text(encoding="utf-8")
    )
    assert card["seasons"][0]["season"] == 2025 and card["caveats"] and card["sdv_py_version"]


@pytest.mark.parametrize("stage", ["shot-value", "tracking-value", "playtype"])
def test_cli_publish_and_dry_run(stage, tmp_path, uploads, monkeypatch):
    _low_floors(monkeypatch, stage)
    tag = V.STAGES[stage]["tag"]
    assert _cli(stage, tmp_path / "d", "--dry-run") == 0
    assert all(c["dry_run"] for c in uploads)
    assert _cli(stage, tmp_path / "p", "--publish") == 0
    published = [f for c in uploads if not c["dry_run"] for f in c["files"]]
    assert f"{tag}_card.json" in published
    assert {Path(f).suffix for f in published} == {".parquet", ".rds", ".csv", ".json"}
    assert all(f.endswith("_2025" + Path(f).suffix) or f.endswith("_card.json") for f in published)
    assert {c["tag"] for c in uploads} == {tag}


@pytest.mark.parametrize("stage", ["shot-value", "tracking-value", "playtype"])
def test_cli_floor_raises_and_uploads_nothing(stage, tmp_path, uploads, monkeypatch):
    # trimmed fixtures sit under the real floors except playtype (30 teams): lift every floor past them
    monkeypatch.setitem(V.STAGES[stage], "floors", {k: 10**9 for k in V.STAGES[stage]["floors"]})
    with pytest.raises(ValueError, match="row floor"):
        _cli(stage, tmp_path, "--publish")
    assert uploads == []


@pytest.mark.parametrize("stage", ["shot-value", "tracking-value", "playtype"])
def test_cli_nothing_built_exits_zero(stage, tmp_path, uploads, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    flag = "--shots-dir" if stage == "shot-value" else "--raw-store-dir"
    rc = cli.main(
        [stage, "--seasons", "2025", "--out", str(tmp_path / "o"), flag, str(empty), "--publish"]
    )
    assert rc == 0 and uploads == [] and "no season built" in capsys.readouterr().out


def test_cli_refuses_out_with_other_tables(tmp_path, uploads):
    (tmp_path / "nba_player_impact_2025.parquet").write_bytes(b"x")
    with pytest.raises(SystemExit, match="other tables' files"):
        _cli("playtype", tmp_path, "--publish")
    assert uploads == []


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
