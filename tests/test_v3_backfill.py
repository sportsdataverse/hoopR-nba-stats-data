"""Offline unit tests for the Program V backfill: gamelog pivot + checkpoint/resume."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import polars as pl
import pytest
from nba_data_build import v3_backfill as vb
from nba_data_build.cache_guard import cache_key

# An explicit, pinned identity: these tests must not depend on the venv's sdv-py.
IDENT = {
    "sdv_version": "0.2.0",
    "sdv_source": "vcs",
    "sdv_commit": "a" * 40,
    "sdv_archive": None,
    "pipeline_version": 7,
}


def _write_gamelog(raw_root: Path, season_end: int, variant: str, rows: list[list]) -> None:
    headers = [
        "SEASON_ID",
        "TEAM_ID",
        "TEAM_ABBREVIATION",
        "TEAM_NAME",
        "GAME_ID",
        "GAME_DATE",
        "MATCHUP",
        "WL",
        "PTS",
    ]
    d = raw_root / "nba_stats" / "json" / "leaguegamelog" / str(season_end)
    d.mkdir(parents=True, exist_ok=True)
    payload = {"resultSets": [{"name": "LeagueGameLog", "headers": headers, "rowSet": rows}]}
    (d / f"{variant}.json").write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture()
def raw_root(tmp_path: Path) -> Path:
    root = tmp_path / "raw"
    _write_gamelog(
        root,
        2006,
        "regular-season",
        [
            ["22005", 1, "AAA", "Alphas", "0020500001", "2005-11-01", "AAA vs. BBB", "W", 101],
            ["22005", 2, "BBB", "Betas", "0020500001", "2005-11-01", "BBB @ AAA", "L", 99],
        ],
    )
    _write_gamelog(
        root,
        2006,
        "playoffs",
        [
            ["42005", 1, "AAA", "Alphas", "0040500001", "2006-04-20", "AAA vs. BBB", "L", 88],
            ["42005", 2, "BBB", "Betas", "0040500001", "2006-04-20", "BBB @ AAA", "W", 90],
        ],
    )
    return root


def test_schedule_from_gamelog_pivots_home_away(raw_root: Path) -> None:
    df = vb.schedule_from_gamelog(raw_root, 2006)
    assert df.height == 2
    assert df.schema["game_id"] == pl.Utf8
    reg = df.filter(pl.col("game_id") == "0020500001").row(0, named=True)
    assert reg["home_team_abbreviation"] == "AAA"
    assert reg["home_pts"] == 101 and reg["away_pts"] == 99
    assert reg["season"] == 2006 and reg["season_type"] == "regular-season"
    po = df.filter(pl.col("game_id") == "0040500001").row(0, named=True)
    assert po["season_type"] == "playoffs" and po["home_wl"] == "L"


#: Real neutral-site games (both leaguegamelog rows read ``TEAM @ OPP``), with the
#: official home side taken from the committed boxscoretraditionalv3 slices.
#: game_id -> (home_abbr, home_pts, away_abbr, away_pts)
_NEUTRAL_SITE = {
    "0022400147": ("WAS", 98, "MIA", 118),  # Mexico City Game 2024
    "0022401230": ("OKC", 111, "HOU", 96),  # NBA Cup final, Las Vegas
}

FIXTURE_RAW = Path(__file__).parent / "fixtures" / "raw"


def test_schedule_from_gamelog_neutral_site_keeps_both_sides() -> None:
    """Regression: ``@``-on-both-rows games used to null out the whole home side."""
    df = vb.schedule_from_gamelog(FIXTURE_RAW, 2025)
    assert df.filter(pl.col("home_pts").is_null() | pl.col("away_pts").is_null()).is_empty()
    for gid, (h_abbr, h_pts, a_abbr, a_pts) in _NEUTRAL_SITE.items():
        row = df.filter(pl.col("game_id") == gid).row(0, named=True)
        assert (row["home_team_abbreviation"], row["home_pts"]) == (h_abbr, h_pts)
        assert (row["away_team_abbreviation"], row["away_pts"]) == (a_abbr, a_pts)
    control = df.filter(pl.col("game_id") == "0022400001").row(0, named=True)
    assert control["home_team_abbreviation"] == "BOS"
    assert control["matchup"] == "BOS vs. ATL"


def test_schedule_from_gamelog_neutral_site_without_boxscore(tmp_path: Path) -> None:
    """No boxscore to disambiguate still beats dropping a team off the game."""
    src = FIXTURE_RAW / "nba_stats" / "json" / "leaguegamelog" / "2025"
    dst = tmp_path / "nba_stats" / "json" / "leaguegamelog" / "2025"
    dst.mkdir(parents=True)
    shutil.copy(src / "regular-season.json", dst / "regular-season.json")
    df = vb.schedule_from_gamelog(tmp_path, 2025)
    row = df.filter(pl.col("game_id") == "0022400147").row(0, named=True)
    assert row["home_team_abbreviation"] is not None
    assert {row["home_team_abbreviation"], row["away_team_abbreviation"]} == {
        "WAS",
        "MIA",
    }


def _write_league_schedule(raw_root: Path, season_end: int, games: list[dict]) -> None:
    d = raw_root / "nba_stats" / "json" / "scheduleleaguev2"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{season_end}.json").write_text(
        json.dumps({"leagueSchedule": {"gameDates": [{"games": games}]}}), encoding="utf-8"
    )


def _game(gid: str, status: int, h_score: int = 0, a_score: int = 0) -> dict:
    return {
        "gameId": gid,
        "gameStatus": status,
        "gameDateEst": "2005-10-08T00:00:00Z",
        "homeTeam": {
            "teamId": 1,
            "teamTricode": "AAA",
            "teamCity": "Alpha",
            "teamName": "Alphas",
            "score": h_score,
        },
        "awayTeam": {
            "teamId": 2,
            "teamTricode": "BBB",
            "teamCity": "Beta",
            "teamName": "Betas",
            "score": a_score,
        },
    }


def _game_without_scores(gid: str, status: int) -> dict:
    """A payload row that omits ``score`` entirely on both sides."""
    g = _game(gid, status)
    g["homeTeam"].pop("score")
    g["awayTeam"].pop("score")
    return g


def test_season_schedule_adds_non_gamelog_game_types(raw_root: Path) -> None:
    """Preseason / All-Star / play-in / NBA Cup reach the universe via scheduleleaguev2."""
    _write_league_schedule(
        raw_root,
        2006,
        [
            _game("0010500001", 3, 90, 88),  # preseason
            _game("0020500001", 3, 1, 2),  # already in the gamelog -- must NOT override
            _game("0030500001", 3, 120, 119),  # all-star
            _game("0050500001", 3, 100, 95),  # play-in
            _game("0060500001", 3, 111, 96),  # NBA Cup final
            _game("0010500002", 1),  # scheduled, never played
            _game("0010500003", 3),  # "Final" at 0-0 -- cancelled / unscored
            _game_without_scores("0010500004", 3),  # "Final" with no score key at all
            _game("0090500001", 0),  # arena hold, not a game -- must be dropped
        ],
    )
    df = vb.season_schedule(raw_root, 2006)
    assert df["game_id"].to_list() == sorted(df["game_id"].to_list())
    # strict superset of the gamelog-only universe
    assert set(vb.schedule_from_gamelog(raw_root, 2006)["game_id"]) <= set(df["game_id"])
    assert dict(zip(df["game_id"], df["season_type"])) == {
        "0010500001": "preseason",
        "0010500002": "preseason",
        "0010500003": "preseason",
        "0010500004": "preseason",
        "0020500001": "regular-season",
        "0030500001": "all-star",
        "0040500001": "playoffs",
        "0050500001": "play-in",
        "0060500001": "nba-cup",
    }
    # the gamelog row wins where both sources have the game
    assert df.filter(pl.col("game_id") == "0020500001").row(0, named=True)["home_pts"] == 101
    cup = df.filter(pl.col("game_id") == "0060500001").row(0, named=True)
    assert (cup["home_pts"], cup["home_wl"], cup["away_wl"]) == (111, "W", "L")
    assert cup["home_team_name"] == "Alpha Alphas" and cup["matchup"] == "AAA vs. BBB"
    assert cup["season"] == 2006 and cup["game_date"] == "2005-10-08"
    # a scheduled-but-unplayed game carries no fabricated 0-0
    unplayed = df.filter(pl.col("game_id") == "0010500002").row(0, named=True)
    assert unplayed["home_pts"] is None and unplayed["home_wl"] is None
    # a 0-0 "Final" (cancellation / unscored row) must not invent a loser
    tied = df.filter(pl.col("game_id") == "0010500003").row(0, named=True)
    assert tied["home_wl"] is None and tied["away_wl"] is None
    # an absent score stays null rather than becoming a fabricated 0
    unscored = df.filter(pl.col("game_id") == "0010500004").row(0, named=True)
    assert unscored["home_pts"] is None and unscored["away_pts"] is None


def test_season_schedule_falls_back_to_gamelog_when_uncaptured(raw_root: Path) -> None:
    """No scheduleleaguev2 payload -> unchanged pre-existing behavior."""
    df = vb.season_schedule(raw_root, 2006)
    assert df["game_id"].to_list() == ["0020500001", "0040500001"]


def test_schedule_from_gamelog_empty_when_uncaptured(tmp_path: Path) -> None:
    df = vb.schedule_from_gamelog(tmp_path, 2006)
    assert df.height == 0
    assert set(vb._SCHEDULE_SCHEMA) == set(df.columns)


def _summary(**over) -> dict:
    """A minimally valid persisted build summary."""
    base = {
        "season": 2006,
        "status": "built",
        "games_indexed": 2,
        "games_failed": 0,
        "games_uncaptured": 0,
        "games_no_pbp": 0,
        "games_processed": 2,
        "season_schema": vb.SEASON_SCHEMA,
    }
    base.update(over)
    return base


def test_season_done_checkpoint(tmp_path: Path) -> None:
    staging = tmp_path / "v3_staging"
    assert not vb.season_done(staging, 2006, cache_key(IDENT))
    staging.mkdir()
    paths = vb.season_paths(staging, 2006)
    assert paths["schedule"].name == "nba_schedule_2006.parquet"
    assert paths["play_by_play"].name == "nba_play_by_play_2006.parquet"
    for p in paths.values():
        p.touch()
    # Four parquets are not enough -- a valid build summary is part of the checkpoint.
    assert not vb.season_done(staging, 2006, cache_key(IDENT))
    vb.summary_path(staging, 2006).write_text("{}", encoding="utf-8")
    assert not vb.season_done(staging, 2006, cache_key(IDENT))  # present but empty is not valid
    vb.summary_path(staging, 2006).write_text(json.dumps(_summary(cache_key=cache_key(IDENT))), encoding="utf-8")
    assert vb.season_done(staging, 2006, cache_key(IDENT))


def test_build_season_skips_when_done(tmp_path: Path, raw_root: Path) -> None:
    staging = tmp_path / "v3_staging"
    staging.mkdir()
    for p in vb.season_paths(staging, 2006).values():
        p.touch()
    vb.summary_path(staging, 2006).write_text(
        json.dumps(_summary(games_failed=3, cache_key=cache_key(IDENT))), encoding="utf-8"
    )
    out = vb.build_season(raw_root, 2006, staging, tmp_path / "cache", identity=IDENT)
    assert out["status"] == "skipped"
    # The prior run's failures survive the skip -- they still set the exit code.
    assert out["games_failed"] == 3


def test_build_season_uncaptured_games_dont_fail(tmp_path: Path, raw_root: Path) -> None:
    # No per-game pbp captures exist in the fixture store: build still writes the
    # schedule + empty frames and reports the games as uncaptured.
    staging = tmp_path / "v3_staging"
    out = vb.build_season(raw_root, 2006, staging, tmp_path / "cache", identity=IDENT)
    assert out["status"] == "built"
    assert out["games_indexed"] == 2
    assert out["games_uncaptured"] == 2
    assert out["games_processed"] == 0
    assert out["rows"]["schedule"] == 2
    sched = pl.read_parquet(vb.season_paths(staging, 2006)["schedule"])
    assert sched["game_id"].to_list() == ["0020500001", "0040500001"]
    # Checkpoint now holds: a rerun skips.
    assert vb.build_season(raw_root, 2006, staging, tmp_path / "cache", identity=IDENT)["status"] == "skipped"


def _write_pbpv3(raw_root: Path, game_id: str, n_actions: int) -> None:
    """Legacy-layout pbpv3 capture (the only capture a no-pbp game has)."""
    d = raw_root / "nba_stats" / "json" / "pbpv3"
    d.mkdir(parents=True, exist_ok=True)
    actions = [{"actionNumber": i + 1, "period": 1} for i in range(n_actions)]
    payload = {"meta": {}, "game": {"gameId": game_id, "videoAvailable": 0, "actions": actions}}
    (d / f"{game_id}.json").write_text(json.dumps(payload), encoding="utf-8")


def test_build_season_counts_no_pbp_games_separately(tmp_path: Path, raw_root: Path) -> None:
    """A captured game with zero actions builds; it is neither failed nor processed.

    Regression for D26c: ~1,602 valid-but-empty captures were counted as
    ``games_failed`` (``FileNotFoundError: no boxv3_periods capture``) while
    ``games_uncaptured`` sat at 0 and read green.
    """
    _write_pbpv3(raw_root, "0020500001", 0)
    staging = tmp_path / "v3_staging"
    out = vb.build_season(raw_root, 2006, staging, tmp_path / "cache", identity=IDENT)

    assert out["games_failed"] == 0
    assert out["games_no_pbp"] == 1
    assert out["games_processed"] == 0
    assert out["games_uncaptured"] == 1  # the other fixture game has no capture
    assert out["games_indexed"] == 2

    # The no-pbp game still gets its schedule row, with real ids.
    sched = pl.read_parquet(vb.season_paths(staging, 2006)["schedule"])
    row = sched.filter(pl.col("game_id") == "0020500001").row(0, named=True)
    assert row["home_team_id"] == 1 and row["away_team_id"] == 2
    # ... and contributes no pbp/possession/lineup rows.
    assert out["rows"]["play_by_play"] == 0

    # Classification survives the per-game cache round trip (fresh staging, warm cache;
    # --rebuild would not read the cache at all).
    again = vb.build_season(raw_root, 2006, tmp_path / "staging2", tmp_path / "cache", identity=IDENT)
    assert again["cache_hits"] == 1
    assert (again["games_no_pbp"], again["games_failed"]) == (1, 0)


def test_build_season_persists_summary_for_the_gate(tmp_path: Path, raw_root: Path) -> None:
    staging = tmp_path / "v3_staging"
    out = vb.build_season(raw_root, 2006, staging, tmp_path / "cache", identity=IDENT)
    assert vb.read_summary(staging, 2006) == out
    assert vb.read_summary(staging, 2099) is None


def test_read_summary_rejects_partial_or_foreign_summaries(tmp_path: Path) -> None:
    """A summary missing counts would read every one of them as 0 -- reject it."""
    staging = tmp_path / "v3_staging"
    staging.mkdir()
    path = vb.summary_path(staging, 2006)
    for bad in ("[]", "{}", "not json", json.dumps({"season": 2006, "games_failed": 0})):
        path.write_text(bad, encoding="utf-8")
        assert vb.read_summary(staging, 2006) is None
    # Right shape, wrong season -- a stale/mislabelled file must not vouch for 2006.
    path.write_text(json.dumps(_summary(season=2005)), encoding="utf-8")
    assert vb.read_summary(staging, 2006) is None
    path.write_text(json.dumps(_summary()), encoding="utf-8")
    assert vb.read_summary(staging, 2006) == _summary()


def test_possessions_get_bb_d7_flags() -> None:
    """The staged possessions carry seconds_to_first_shot / is_transition / is_garbage_time, rows unchanged."""
    from sportsdataverse.nba import nba_possession_flags as flags

    assert flags.TRANSITION_SECONDS == 8.0  # the pin must be past sportsdataverse-py BB-D7 decision 2
    from nba_data_build.process.from_raw import process_game

    pg = process_game(str(FIXTURE_RAW), "0022300001")
    out = vb.with_possession_flags(pg.possessions, pg.enriched_pbp)
    assert out.columns == [*pg.possessions.columns, *flags.POSSESSION_FLAGS_SCHEMA, *flags.TWO_FOR_ONE_SCHEMA]
    assert out.select(pg.possessions.columns).equals(pg.possessions)
    assert out["is_transition"].sum() > 0
    assert out["two_for_one"].is_not_null().sum() > 0  # BB-D44: the pin must be past sdv-py #1346
    # a rebuilt season re-flags rather than failing on the existing columns
    assert vb.with_possession_flags(out, pg.enriched_pbp).equals(out)


def test_a_failed_rebuild_leaves_the_season_undone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """--rebuild drops the checkpoint before it rewrites anything, so a crash mid-build is retried."""
    staging = tmp_path / "v3_staging"
    staging.mkdir()
    for p in vb.season_paths(staging, 2006).values():
        pl.DataFrame({"game_id": ["0020500001"]}).write_parquet(p)
    vb.summary_path(staging, 2006).write_text(json.dumps(_summary(cache_key=cache_key(IDENT))), encoding="utf-8")
    assert vb.season_done(staging, 2006, cache_key(IDENT))

    def boom(*_a, **_k):
        raise RuntimeError("mid-build failure")

    monkeypatch.setattr(vb, "season_schedule", boom)
    with pytest.raises(RuntimeError):
        vb.build_season(tmp_path / "raw", 2006, staging, tmp_path / "cache", rebuild=True, identity=IDENT)
    assert not vb.season_done(staging, 2006, cache_key(IDENT))


def _main_kwargs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *flags: str) -> dict:
    """Run the CLI with build_season stubbed; return the kwargs it passed."""
    seen: dict = {}

    def fake_build_season(raw_root, season, staging, cache_root, **kw):  # noqa: ANN001, ANN202
        seen.update(kw)
        return {"season": season, "status": "built", "games_failed": 0}

    monkeypatch.setattr(vb, "build_season", fake_build_season)
    monkeypatch.setattr(vb, "_log_cache_identity", lambda *a, **k: None)
    (tmp_path / "raw" / "nba_stats" / "json").mkdir(parents=True)
    argv = ["-s", "2006", "-e", "2006", "--raw-root", str(tmp_path / "raw")]
    argv += ["--staging", str(tmp_path / "s"), "--cache-dir", str(tmp_path / "c"), *flags]
    assert vb.main(argv) == 0
    return seen


def test_main_exits_nonzero_when_a_real_capture_fails(tmp_path: Path) -> None:
    """Any failed game fails the run: a season that still builds must not exit 0.

    Real data: the captured 2024-25 leaguegamelog plus a real pbpv3 capture cut short,
    the shape a partial raw write leaves behind.
    """
    raw = tmp_path / "raw"
    gamelog = raw / "nba_stats" / "json" / "leaguegamelog" / "2025"
    gamelog.mkdir(parents=True)
    shutil.copy(
        FIXTURE_RAW / "nba_stats" / "json" / "leaguegamelog" / "2025" / "regular-season.json",
        gamelog / "regular-season.json",
    )
    pbp = raw / "nba_stats" / "json" / "pbpv3"
    pbp.mkdir(parents=True)
    whole = (FIXTURE_RAW / "nba_stats" / "json" / "pbpv3" / "0022300001.json").read_bytes()
    (pbp / "0022400001.json").write_bytes(whole[: len(whole) // 2])

    argv = ["-s", "2025", "-e", "2025", "--raw-root", str(raw), "--staging", str(tmp_path / "s")]
    argv += ["--cache-dir", str(tmp_path / "c"), "--allow-unpinned-cache"]
    assert vb.main(argv) == 1
    summary = vb.read_summary(tmp_path / "s", 2025)
    # The season itself built: only the game-level count can carry the failure.
    assert summary["status"] == "built"
    assert summary["games_failed"] == 1 and summary["failed_sample"] == ["0022400001"]


def test_main_exits_nonzero_when_an_earlier_season_failed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A clean final season must not hide failed games in an earlier one."""

    def fake_build_season(raw_root, season, staging, cache_root, **kw):  # noqa: ANN001, ANN202
        return {"season": season, "status": "built", "games_failed": 2 if season == 2006 else 0}

    monkeypatch.setattr(vb, "build_season", fake_build_season)
    monkeypatch.setattr(vb, "_log_cache_identity", lambda *a, **k: None)
    (tmp_path / "raw" / "nba_stats" / "json").mkdir(parents=True)
    argv = ["-s", "2006", "-e", "2007", "--raw-root", str(tmp_path / "raw")]
    argv += ["--staging", str(tmp_path / "s"), "--cache-dir", str(tmp_path / "c")]
    assert vb.main(argv) == 1


def test_main_passes_allow_unpinned_cache_through(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _main_kwargs(tmp_path / "a", monkeypatch)["allow_unpinned"] is False
    assert _main_kwargs(tmp_path / "b", monkeypatch, "--allow-unpinned-cache")["allow_unpinned"] is True


def test_build_season_publishes_the_canonical_columns(tmp_path: Path) -> None:
    """NM-0064: the staged pbp and possessions carry the NCAA release's names, typed, rows unchanged."""
    raw = tmp_path / "raw"
    shutil.copytree(FIXTURE_RAW, raw)
    _write_gamelog(
        raw,
        2024,
        "regular-season",
        [
            ["22023", 1610612754, "IND", "Pacers", "0022300001", "2023-10-24", "IND vs. CLE", "W", 121],
            ["22023", 1610612739, "CLE", "Cavaliers", "0022300001", "2023-10-24", "CLE @ IND", "L", 116],
        ],
    )
    out = vb.build_season(raw, 2024, tmp_path / "staging", tmp_path / "cache", identity=IDENT)
    assert (out["games_processed"], out["games_failed"]) == (1, 0)
    paths = vb.season_paths(tmp_path / "staging", 2024)
    pbp, poss = pl.read_parquet(paths["play_by_play"]), pl.read_parquet(paths["possessions"])

    pbp_cols = {
        "home_score": pl.Int64, "away_score": pl.Int64, "home_team_id": pl.Int64, "away_team_id": pl.Int64,
        "turnover_type": pl.String, "assist_player_id": pl.Int64, "is_paint": pl.Boolean,
        **{f"{r}_player_{n}_id": pl.Int64 for r in ("off", "def") for n in range(1, 6)},
        **{f"{s}_{n}_player_id": pl.Int64 for s in ("home", "away") for n in range(1, 6)},
    }  # fmt: skip
    poss_cols = {
        "home_team_id": pl.Int64, "away_team_id": pl.Int64, "is_home_offense": pl.Boolean,
        "start_score_off": pl.Int64, "start_score_def": pl.Int64, "duration_seconds": pl.Float64,
        "is_assisted": pl.Boolean, "first_shot_type": pl.String,
        **{f"{r}_player_{n}_id": pl.Int64 for r in ("off", "def") for n in range(1, 6)},
    }  # fmt: skip
    assert {c: pbp.schema.get(c) for c in pbp_cols} == pbp_cols
    assert {c: poss.schema.get(c) for c in poss_cols} == poss_cols
    assert out["rows"]["play_by_play"] == pbp.height and out["rows"]["possessions"] == poss.height
    # the box score's final (IND 121, CLE 116) is the running score's last value
    last = pbp.sort("order_index").select("home_score", "away_score").row(-1)
    assert last == (121, 116)
    assert pbp["home_team_id"].unique().to_list() == [1610612754]
    assert poss["is_home_offense"].null_count() == 0 and poss["first_shot_type"].is_not_null().sum() > 0
    # the canonical step fills missing flags with nulls; the real ones survive it
    assert poss["is_transition"].sum() > 0


def test_canonical_columns_on_a_many_chunk_concat() -> None:
    """The season concat is one chunk per game; the canonical builders panic on that without a rechunk."""
    from nba_data_build.process.from_raw import process_game

    games = [process_game(str(FIXTURE_RAW), g) for g in ("0022300001", "0022500175")]
    pbp = pl.concat([g.enriched_pbp for g in games], how="diagonal_relaxed")
    poss = pl.concat([g.possessions for g in games], how="diagonal_relaxed")
    assert pbp.n_chunks() > 1
    out = vb.with_canonical_possession_columns(poss, pbp)
    assert out.height == poss.height and out["is_home_offense"].null_count() == 0
    assert vb.with_canonical_pbp_columns(pbp).height == pbp.height


def test_canonical_columns_skip_the_empty_season_placeholder() -> None:
    empty = pl.DataFrame({"game_id": pl.Series([], dtype=pl.Utf8)})
    assert vb.with_canonical_pbp_columns(empty).equals(empty)
    assert vb.with_canonical_possession_columns(empty, empty).equals(empty)


def test_a_season_staged_under_another_schema_is_not_done(tmp_path: Path) -> None:
    """Same sdv-py pin, older producer output (before SEASON_SCHEMA): rebuilt, not skipped."""
    staging = tmp_path / "v3_staging"
    staging.mkdir()
    for p in vb.season_paths(staging, 2006).values():
        p.touch()
    old = _summary(cache_key=cache_key(IDENT))
    del old["season_schema"]
    vb.summary_path(staging, 2006).write_text(json.dumps(old), encoding="utf-8")
    assert not vb.season_done(staging, 2006, cache_key(IDENT))
    stale = _summary(cache_key=cache_key(IDENT), season_schema=vb.SEASON_SCHEMA - 1)
    vb.summary_path(staging, 2006).write_text(json.dumps(stale), encoding="utf-8")
    assert not vb.season_done(staging, 2006, cache_key(IDENT))
