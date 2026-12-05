"""Offline unit tests for the section-9.3 gate diff logic."""

from __future__ import annotations

import json

import polars as pl
import pytest
from nba_data_build import cache_guard
from nba_data_build import v3_backfill as vb
from nba_data_build import v3_cutover as vc
from nba_data_build import v3_gate as vg
from nba_data_build.cache_guard import cache_key

K = "sdv-0.2.0-git-" + "a" * 40 + "-pv7"
STALE = "installed sdv-py is sdv-0.2.0-git-bbbb-pv7 but uv.lock pins aaaa"


@pytest.fixture(autouse=True)
def _locked_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """Gate tests run as if the installed sdv-py were the uv.lock one; lock tests override."""
    monkeypatch.setattr(cache_guard, "lock_problem", lambda *a, **k: None)


def _sched(rows: list[tuple[str, int, int]]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "game_id": [r[0] for r in rows],
            "home_pts": [r[1] for r in rows],
            "away_pts": [r[2] for r in rows],
        }
    )


def _legacy_sched(rows: list[tuple[str, int, int]]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "game_id": [r[0] for r in rows],
            "home_team_score": [r[1] for r in rows],
            "away_team_score": [r[2] for r in rows],
        }
    )


def test_core_ids_excludes_noncore_types() -> None:
    ids = {"0020500001", "0040500001", "0010500001", "0030500001", "0050500001"}
    assert vg.core_ids(ids) == {"0020500001", "0040500001"}


def test_legacy_paths_are_end_year_named(tmp_path) -> None:
    """Legacy files are END-year named since 2026-09-30 (was the YYYY-YY span)."""
    assert vg.legacy_schedule_path(tmp_path, 2006).name == "schedule_2006.parquet"
    assert (
        vg.legacy_pbp_path(tmp_path, 2000)
        == tmp_path / "archive" / "nba_stats_pbp_v2" / "play_by_play_v2_2000.parquet"
    )


def test_gate_schedule_ok_with_explained_preseason() -> None:
    staged = _sched([("0020500001", 101, 99)])
    legacy = _legacy_sched([("0020500001", 101, 99), ("0010500001", 90, 80)])
    f = vg.gate_schedule(2006, staged, legacy, raw_game_count=None)
    assert f["verdict"] == "OK"
    assert "legacy_excluded_noncore=1" in f["detail"]


def test_gate_schedule_flags_missing_and_score_mismatch() -> None:
    staged = _sched([("0020500001", 101, 99)])
    legacy = _legacy_sched([("0020500001", 100, 99), ("0020500002", 90, 80)])
    f = vg.gate_schedule(2006, staged, legacy, raw_game_count=None)
    assert f["verdict"] == "DIFF"
    assert "missing_in_v3=1" in f["detail"]
    assert "score_mismatch=1" in f["detail"]


def test_gate_schedule_noncore_score_disagreement_is_not_a_diff() -> None:
    """v3 non-core scores come from a different source than legacy's -- never a DIFF."""
    staged = _sched([("0020500001", 101, 99), ("0010500001", 0, 0)])
    legacy = _legacy_sched([("0020500001", 101, 99), ("0010500001", 90, 80)])
    f = vg.gate_schedule(2006, staged, legacy, raw_game_count=None)
    assert f["verdict"] == "OK"
    assert "scores_compared=1" in f["detail"] and "score_mismatch=0" in f["detail"]


def test_gate_schedule_null_scores_are_not_mismatches() -> None:
    staged = _sched([("0020500001", 101, 99)])
    legacy = _legacy_sched([("0020500001", None, None)])  # type: ignore[list-item]
    f = vg.gate_schedule(2006, staged, legacy, raw_game_count=None)
    assert f["verdict"] == "OK"
    assert "scores_compared=0" in f["detail"]


def _pbp(games: dict[str, tuple[int, int, int]]) -> pl.DataFrame:
    rows = []
    for gid, (n_events, home, away) in games.items():
        for i in range(n_events):
            last = i == n_events - 1
            rows.append(
                {
                    "game_id": gid,
                    "score_home": home if last else 0,
                    "score_away": away if last else 0,
                }
            )
    return pl.DataFrame(rows)


def test_gate_pbp_legacy_ok() -> None:
    staged = _pbp({"0020500001": (10, 101, 99)})
    sched = _sched([("0020500001", 101, 99)])
    legacy = pl.DataFrame({"game_id": ["0020500001"]})
    f = vg.gate_pbp(2006, staged, sched, legacy, raw_ids=None)
    assert f["verdict"] == "OK"


def test_gate_pbp_score_vs_schedule_mismatch_is_diff() -> None:
    staged = _pbp({"0020500001": (10, 100, 99)})
    sched = _sched([("0020500001", 101, 99)])
    legacy = pl.DataFrame({"game_id": ["0020500001"]})
    f = vg.gate_pbp(2006, staged, sched, legacy, raw_ids=None)
    assert f["verdict"] == "DIFF"
    assert "score_mismatch=1" in f["detail"]


def test_gate_pbp_no_legacy_validates_against_raw_store() -> None:
    staged = _pbp({"0022300001": (10, 110, 105)})
    sched = _sched([("0022300001", 110, 105)])
    ok = vg.gate_pbp(2024, staged, sched, None, raw_ids={"0022300001"})
    assert ok["verdict"] == "NO_LEGACY_OK"
    short = vg.gate_pbp(2024, staged, sched, None, raw_ids={"0022300001", "0022300002"})
    assert short["verdict"] == "DIFF"
    assert "uncompiled=1" in short["detail"]


def test_gate_pbp_no_legacy_noncore_capture_without_pbp_is_not_a_diff() -> None:
    """The 2027 NBA Cup final placeholder 0062600001 is captured with actions: [] and
    never compiles; it failed the nightly gate for 8 days (2026-10-18..26)."""
    staged = _pbp({"0022600001": (10, 110, 105)})
    sched = _sched([("0022600001", 110, 105)])
    f = vg.gate_pbp(2027, staged, sched, None, raw_ids={"0022600001", "0062600001"})
    assert f["verdict"] == "NO_LEGACY_OK"
    assert "uncompiled=0 noncore_uncompiled=1" in f["detail"]


def test_gate_schedule_without_legacy_is_not_fatal(tmp_path) -> None:
    """The legacy schedule family was retired 2026-09-30: an absent legacy file
    reports NO_LEGACY against the raw store and never fails the gate."""
    assert not vg.legacy_schedule_path(tmp_path, 2024).exists()
    f = vg.gate_schedule(2024, _sched([("0022300001", 110, 105)]), None, raw_game_count=1)
    assert f["verdict"] == "NO_LEGACY"
    assert "raw_pbp_files=1" in f["detail"]


def test_gate_missing_staged_is_fatal() -> None:
    assert vg.gate_schedule(2006, None, None, None)["verdict"] == "MISSING_STAGED"
    assert vg.gate_pbp(2006, None, None, None, None)["verdict"] == "MISSING_STAGED"


def test_run_gate_exit_code(tmp_path) -> None:
    # Nothing staged for the requested season -> MISSING_STAGED -> exit 1.
    findings, code = vg.run_gate([2006], tmp_path, tmp_path, tmp_path)
    assert code == 1
    assert {f["verdict"] for f in findings} == {"MISSING_STAGED", "MISSING_SUMMARY"}


def _summary(**over) -> dict:
    base = {
        "season": 2006,
        "status": "built",
        "games_failed": 0,
        "games_indexed": 1300,
        "games_uncaptured": 0,
        "games_no_pbp": 113,
        "games_processed": 1187,
        "failed_sample": [],
        "cache_key": K,
        "sdv_pinned": True,
    }
    base.update(over)
    return base


def test_gate_build_fails_a_season_with_failed_games() -> None:
    """The D26c blind spot: games_uncaptured=0 must not carry a season on its own."""
    ok = vg.gate_build(2006, _summary(), key=K)
    assert ok["verdict"] == "OK"
    assert "games_no_pbp=113" in ok["detail"]

    bad = vg.gate_build(2006, _summary(games_failed=113, failed_sample=["0019600001"]), key=K)
    assert bad["verdict"] == "DIFF"
    assert "games_failed=113" in bad["detail"] and "0019600001" in bad["detail"]


def test_gate_build_fails_a_season_that_built_no_game() -> None:
    """0 games built passes every other check: the build finding must not read OK."""
    empty = vg.gate_build(2027, _summary(season=2027, games_processed=0, games_no_pbp=0), key=K)
    assert empty["verdict"] == "DIFF" and empty["family"] == "build_empty"
    assert "0 games built" in empty["detail"]
    assert "--allow-diff 2027:build_empty" in empty["detail"]
    # Missing key (an old summary) reads as zero too, never as fine.
    no_count = _summary()
    del no_count["games_processed"]
    old = vg.gate_build(2006, no_count, key=K)
    assert old["verdict"] == "DIFF" and old["family"] == "build_empty"
    assert "0 games built" in old["detail"]


@pytest.mark.parametrize(
    "over",
    [
        {"games_failed": 3, "games_processed": 0},  # failed games are never "empty"
        {"games_processed": 0, "cache_key": "stale"},
        {"games_processed": 0, "sdv_pinned": False},
    ],
)
def test_build_empty_never_carries_a_failed_or_stale_season(over) -> None:
    """A waiver for build_empty must not reach failed games or a stale/unpinned engine."""
    finding = vg.gate_build(2006, _summary(**over), key=K)
    assert finding["verdict"] == "DIFF" and finding["family"] == "build"


def test_build_empty_never_carries_an_unlocked_engine() -> None:
    """A zero-game season on a stale engine is a `build` DIFF, so SEASON:build_empty cannot waive it."""
    finding = vg.gate_build(2006, _summary(cache_key=K, games_processed=0), key=K, unlocked=STALE)
    assert finding["verdict"] == "DIFF" and finding["family"] == "build"
    assert STALE in finding["detail"]


def test_cutover_blocks_a_zero_game_season_unless_explained(tmp_path) -> None:
    _stage(tmp_path, _summary(cache_key=cache_key(), games_processed=0))
    ok, blocking, _ = vc.check_gate([2006], tmp_path, tmp_path, tmp_path, set())
    assert not ok and any(f["family"] == "build_empty" for f in blocking)
    # The old blanket key no longer explains it...
    ok, blocking, _ = vc.check_gate([2006], tmp_path, tmp_path, tmp_path, {"2006:build"})
    assert any(f["family"] == "build_empty" for f in blocking)
    # ...only the narrow one does.
    ok, blocking, allowed = vc.check_gate(
        [2006], tmp_path, tmp_path, tmp_path, {"2006:build_empty"}
    )
    assert not any(f["family"].startswith("build") for f in blocking)
    assert any(f["family"] == "build_empty" for f in allowed)


def test_build_empty_waiver_does_not_carry_failed_games(tmp_path) -> None:
    _stage(tmp_path, _summary(cache_key=cache_key(), games_failed=4, games_processed=0))
    ok, blocking, _ = vc.check_gate([2006], tmp_path, tmp_path, tmp_path, {"2006:build_empty"})
    assert not ok and any(f["family"] == "build" for f in blocking)


def test_build_waiver_does_not_carry_a_season_that_built_nothing(tmp_path) -> None:
    """Failed games AND 0 built: the build waiver explains the failures, not the empty season."""
    _stage(tmp_path, _summary(cache_key=cache_key(), games_failed=4, games_processed=0))
    ok, blocking, _ = vc.check_gate([2006], tmp_path, tmp_path, tmp_path, {"2006:build"})
    assert not ok and any(f["family"] == "build_empty" for f in blocking)
    ok, blocking, allowed = vc.check_gate(
        [2006], tmp_path, tmp_path, tmp_path, {"2006:build", "2006:build_empty"}
    )
    assert not any(f["family"].startswith("build") for f in blocking)
    assert {"build", "build_empty"} <= {f["family"] for f in allowed}


def test_a_season_that_built_games_gets_no_extra_build_empty_finding() -> None:
    assert vg.gate_build_empty_with_failures(2006, _summary(games_failed=3)) is None
    assert vg.gate_build_empty_with_failures(2006, _summary(games_processed=0)) is None
    assert vg.gate_build_empty_with_failures(2006, None) is None


def test_cutover_main_refuses_a_zero_game_season_and_uploads_nothing(tmp_path, monkeypatch) -> None:
    staging = tmp_path / "v3_staging"
    staging.mkdir()
    _stage(staging, _summary(cache_key=cache_key(), games_processed=0))
    calls: list = []

    def gh(args, **kw):
        calls.append(list(args))
        if args[:2] == ["release", "view"]:
            return json.dumps({"assets": []})
        raise AssertionError(f"the release was written: {args}")

    monkeypatch.setattr(vc, "_gh_runner", gh)
    rc = vc.main(
        [
            "-s",
            "2006",
            "-e",
            "2006",
            "--repo-root",
            str(tmp_path),
            "--staging",
            str(staging),
            "--raw-root",
            str(tmp_path),
            "--execute",
            # the toy schedule has no raw pbp behind it; explain that so build_empty is the only block
            "--allow-diff",
            "2006:play_by_play=toy fixture, no raw store",
        ]
    )
    assert rc == 1
    assert calls and all(c[:2] == ["release", "view"] for c in calls)


def test_gate_build_missing_summary_is_unverified_not_ok() -> None:
    finding = vg.gate_build(2006, None, key=K)
    assert finding["verdict"] == "MISSING_SUMMARY"


def _stage(tmp_path, summary: dict) -> None:
    for p in vb.season_paths(tmp_path, 2006).values():
        _sched([("0020500001", 101, 99)]).write_parquet(p)
    vb.summary_path(tmp_path, 2006).write_text(json.dumps(summary), encoding="utf-8")


def test_run_gate_surfaces_failed_games(tmp_path) -> None:
    _stage(tmp_path, _summary(games_failed=7, cache_key=cache_key()))
    findings, code = vg.run_gate([2006], tmp_path, tmp_path, tmp_path)
    build = next(f for f in findings if f["family"] == "build")
    assert build["verdict"] == "DIFF" and code == 1
    assert "games_failed=7" in build["detail"] and "staged by" not in build["detail"]


def test_gate_build_fails_a_season_staged_by_another_engine() -> None:
    """A season staged by an older sdv-py must not be cut over beside current-engine seasons."""
    other = vg.gate_build(2006, _summary(cache_key="sdv-0.1.0-git-" + "b" * 40 + "-pv3"), key=K)
    assert other["verdict"] == "DIFF"
    assert "rerun the backfill" in other["detail"] and K in other["detail"]
    # staged before summaries carried a key
    legacy = _summary()
    del legacy["cache_key"]
    assert vg.gate_build(2006, legacy, key=K)["verdict"] == "DIFF"


def test_gate_build_fails_a_season_staged_by_an_unpinned_engine() -> None:
    finding = vg.gate_build(2006, _summary(sdv_pinned=False), key=K)
    assert finding["verdict"] == "DIFF" and "unpinned" in finding["detail"]


def test_run_gate_compares_against_the_installed_key(tmp_path) -> None:
    _stage(tmp_path, _summary(cache_key=cache_key()))
    build = next(
        f for f in vg.run_gate([2006], tmp_path, tmp_path, tmp_path)[0] if f["family"] == "build"
    )
    assert build["verdict"] == "OK"
    _stage(tmp_path, _summary(cache_key=K))  # K is not the installed sdv-py
    findings, code = vg.run_gate([2006], tmp_path, tmp_path, tmp_path)
    build = next(f for f in findings if f["family"] == "build")
    assert build["verdict"] == "DIFF" and code == 1


def test_cutover_blocks_a_season_staged_by_another_engine(tmp_path) -> None:
    _stage(tmp_path, _summary(cache_key=K))
    ok, blocking, _ = vc.check_gate([2006], tmp_path, tmp_path, tmp_path, set())
    assert not ok
    assert any(f["family"] == "build" and "rerun the backfill" in f["detail"] for f in blocking)


def test_gate_build_fails_every_season_when_the_engine_is_not_the_locked_one() -> None:
    f = vg.gate_build(2006, _summary(cache_key=K), key=K, unlocked=STALE)
    assert f["verdict"] == "DIFF"
    assert STALE in f["detail"] and "--allow-unlocked-sdv" in f["detail"]


def test_run_gate_checks_the_installed_engine_against_uv_lock(tmp_path, monkeypatch) -> None:
    """A stale but pinned venv stages under its own key; its own gate must still refuse."""
    _stage(tmp_path, _summary(cache_key=cache_key()))
    monkeypatch.setattr(cache_guard, "lock_problem", lambda *a, **k: STALE)
    findings, code = vg.run_gate([2006], tmp_path, tmp_path, tmp_path)
    build = next(f for f in findings if f["family"] == "build")
    assert build["verdict"] == "DIFF" and code == 1 and STALE in build["detail"]
    findings, _ = vg.run_gate([2006], tmp_path, tmp_path, tmp_path, allow_unlocked=True)
    assert next(f for f in findings if f["family"] == "build")["verdict"] == "OK"


def test_cutover_blocks_when_the_engine_is_not_the_locked_one(tmp_path, monkeypatch) -> None:
    _stage(tmp_path, _summary(cache_key=cache_key()))
    monkeypatch.setattr(cache_guard, "lock_problem", lambda *a, **k: STALE)
    ok, blocking, _ = vc.check_gate([2006], tmp_path, tmp_path, tmp_path, set())
    assert not ok and any(STALE in f["detail"] for f in blocking)
    _, blocking, _ = vc.check_gate([2006], tmp_path, tmp_path, tmp_path, set(), allow_unlocked=True)
    assert not any(f["family"] == "build" for f in blocking)


def test_cutover_blocks_a_season_with_no_summary(tmp_path) -> None:
    """build_season deletes the summary first: a crash mid-rewrite leaves parquets, no summary."""
    _stage(tmp_path, _summary(cache_key=cache_key()))
    vb.summary_path(tmp_path, 2006).unlink()
    ok, blocking, _ = vc.check_gate([2006], tmp_path, tmp_path, tmp_path, set())
    assert not ok
    assert any(f["family"] == "build" and f["verdict"] == "MISSING_SUMMARY" for f in blocking)


def test_gate_cli_passes_allow_unlocked_sdv_through(tmp_path, monkeypatch) -> None:
    seen: dict = {}

    def fake_run_gate(seasons, staging, repo, raw, **kw):  # noqa: ANN001, ANN202
        seen.update(kw)
        return [], 0

    monkeypatch.setattr(vg, "run_gate", fake_run_gate)
    args = ["-s", "2006", "-e", "2006", "--repo-root", str(tmp_path)]
    assert vg.main(args) == 0 and seen == {"allow_unlocked": False}
    assert vg.main([*args, "--allow-unlocked-sdv"]) == 0 and seen == {"allow_unlocked": True}
