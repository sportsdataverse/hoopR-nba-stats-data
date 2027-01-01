"""The G League check and publish step, on the committed real game (2022400003)."""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest
from nba_data_build import nbagl_release as rel
from nba_data_build import v3_backfill as vb

from tests.test_v3_backfill import _GL_GAME, _gleague_store


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    tmp = tmp_path_factory.mktemp("gleague")
    root, staging = _gleague_store(tmp / "raw"), tmp / "staging"
    args = ["--league", "20", "-s", "2025", "-e", "2025", "--raw-root", str(root)]
    assert vb.main([*args, "--staging", str(staging), "--cache-dir", str(tmp / "cache")]) == 0
    return root, staging


def test_the_real_game_matches_its_box_score(built: tuple[Path, Path]) -> None:
    row = rel.check_season(*built, 2025).row(0, named=True)
    assert (row["game_id"], row["status"], row["periods"]) == (_GL_GAME, "checked", 4)
    assert row["score_ok"] and row["points_ok"] and row["lineups_ok"]
    assert row["floor_off_s"] < 1.0  # every player's seconds on the floor, against the box score
    assert rel.summarize(rel.check_season(*built, 2025))["passes"].to_list() == [True]


def _game(built: tuple[Path, Path]) -> tuple[dict, pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    root, staging = built
    paths = vb.season_paths(staging, 2025, "20")
    box = rel.box_of(root, _GL_GAME)
    assert box is not None
    return box, *(pl.read_parquet(paths[f]) for f in ("play_by_play", "possessions", "lineups"))  # type: ignore[return-value]


def test_each_comparison_notices_its_own_fault(built: tuple[Path, Path]) -> None:
    box, pbp, poss, lineups = _game(built)
    first = pl.int_range(pl.len()) == 0

    scored = poss.with_row_index().filter(pl.col("points") > 0)["index"][0]
    fewer = poss.with_columns(
        points=pl.col("points") - (pl.int_range(pl.len()) == scored).cast(pl.Int64)
    )
    assert not rel.check_game(box, pbp, fewer, lineups)["points_ok"]

    twice = poss.with_columns(
        off_player_1=pl.when(first).then(pl.col("off_player_2")).otherwise(pl.col("off_player_1"))
    )
    empty = poss.with_columns(def_player_5=pl.when(~first).then(pl.col("def_player_5")))
    for bad in (twice, empty):
        assert not rel.check_game(box, pbp, bad, lineups)["lineups_ok"]

    cut = pbp.sort("order_index").head(pbp.height // 2)
    assert not rel.check_game(box, cut, poss, lineups)["score_ok"]

    player = next(iter(box["seconds"]))
    longer = box | {"seconds": box["seconds"] | {player: box["seconds"][player] + 60.0}}
    assert rel.check_game(longer, pbp, poss, lineups)["floor_off_s"] > 59.0


def _blank(tmp_path: Path, *players: int, minutes: str = "") -> dict:
    """The real box score with the minutes of *players* left blank, as the league does in 2012-13 and 2014-15."""
    root = _gleague_store(tmp_path / "raw")
    path = rel.raw_path(root, "boxv3", _GL_GAME)
    payload = json.loads(path.read_text(encoding="utf-8"))
    for side in ("homeTeam", "awayTeam"):
        for player in payload["boxScoreTraditional"][side]["players"]:
            if player["personId"] in players:
                player["statistics"]["minutes"] = minutes
    path.write_text(json.dumps(payload), encoding="utf-8")
    box = rel.box_of(root, _GL_GAME)
    assert box is not None and not set(players) & set(box["seconds"])
    return box


def test_blank_minutes_are_read_from_the_teams_own(
    built: tuple[Path, Path], tmp_path: Path
) -> None:
    box, pbp, poss, lineups = _game(built)
    assert max(abs(s) for s in box["unassigned"].values()) < rel.BLANK_MINUTES_S
    assert rel.fill_blank_minutes(box, lineups) == box["seconds"]

    home = [c for c in rel._COURT if c.startswith("home")]
    one, two = sorted(set(lineups.select(home).to_numpy().ravel().tolist()))[:2]
    blank = _blank(tmp_path / "one", one)
    owed = rel.fill_blank_minutes(blank, lineups)[one]
    assert owed == pytest.approx(box["seconds"][one], abs=rel.FLOOR_TOLERANCE_S)
    assert rel.check_game(blank, pbp, poss, lineups)["floor_off_s"] <= rel.FLOOR_TOLERANCE_S

    # the filled player is still compared: a minute too few on the floor shows
    short = blank | {"unassigned": {t: s + 60.0 for t, s in blank["unassigned"].items()}}
    assert rel.check_game(short, pbp, poss, lineups)["floor_off_s"] > 55.0

    # 0:00 is not blank: he was on for a moment (2042300121)
    zero = _blank(tmp_path / "zero", one, minutes="0:00")
    assert one not in rel.fill_blank_minutes(zero, lineups)

    # two blank players can't be told apart, and one whose team has no minutes left never played
    both = _blank(tmp_path / "two", one, two)
    assert rel.fill_blank_minutes(both, lineups) == both["seconds"]
    assert rel.check_game(both, pbp, poss, lineups)["floor_off_s"] > rel.FLOOR_TOLERANCE_S
    extra = blank | {"unassigned": box["unassigned"]}
    assert rel.check_game(extra, pbp, poss, lineups)["floor_off_s"] > rel.FLOOR_TOLERANCE_S


def test_a_period_without_a_clock_is_checked_by_who_played_in_it(built: tuple[Path, Path]) -> None:
    box, pbp, poss, lineups = _game(built)
    assert rel.check_game(box, pbp, poss, lineups)["untimed_off"] is None
    blind = pbp.with_columns(
        seconds_remaining=pl.when(pl.col("period") < 4).then(pl.col("seconds_remaining"))
    )
    row = rel.check_game(box, blind, poss, lineups)
    assert row["floor_off_s"] is None and row["points_ok"]
    assert row["untimed_off"] == 0  # the real fourth quarter: everyone in it has minutes left

    fourth = pl.col("period") == 4
    seated = set(lineups.filter(fourth).select(rel._COURT).to_numpy().ravel().tolist())
    bench = next(p for p in box["seconds"] if p not in seated)
    starter = lineups.filter(fourth)["home_player_1"][0]
    wrong = lineups.with_columns(
        pl.when(fourth, pl.col(c) == starter).then(bench).otherwise(pl.col(c)).alias(c)
        for c in rel._COURT
    )
    assert rel.check_game(box, blind, poss, wrong)[
        "lineups_ok"
    ]  # ten different players all the same
    assert rel.check_game(box, blind, poss, wrong)["untimed_off"] == 2  # one on, one off

    # the same swap in the first quarter: he owes nothing later, but was on the floor too long
    first = lineups.filter(pl.col("period") == 1)["home_player_1"][0]
    early = lineups.with_columns(
        pl.when(pl.col("period") == 1, pl.col(c) == first).then(bench).otherwise(pl.col(c)).alias(c)
        for c in rel._COURT
    )
    assert rel.floor_seconds(blind, early)[bench] > box["seconds"][bench] + rel.FLOOR_TOLERANCE_S
    assert rel.check_game(box, blind, poss, early)["untimed_off"] > 0


def _fourth_quarter_blind(pbp: pl.DataFrame) -> pl.DataFrame:
    return pbp.with_columns(
        seconds_remaining=pl.when(pl.col("period") < 4).then(pl.col("seconds_remaining"))
    )


def test_a_moment_on_the_floor_needs_a_substitution(built: tuple[Path, Path]) -> None:
    """A player with no minutes left is right on the floor only if a substitution there names him."""
    box, pbp, poss, lineups = _game(built)
    blind = _fourth_quarter_blind(pbp)
    subs = blind.filter(pl.col("period") == 4, pl.col("event_type") == "substitution")
    timed = rel.floor_seconds(blind, lineups)
    came = rel.substituted(box, blind)
    assert set(subs["person_id"].to_list()) < came  # and those who only came on
    assert came <= rel.untimed_players(blind, lineups)

    def without_minutes_left(player: int) -> dict:
        return box | {"seconds": box["seconds"] | {player: timed.get(player, 0.0)}}

    named = subs["person_id"][0]
    assert rel.check_game(without_minutes_left(named), blind, poss, lineups)["untimed_off"] == 0
    whole = next(p for p in rel.untimed_players(blind, lineups) if p not in came)
    assert rel.check_game(without_minutes_left(whole), blind, poss, lineups)["untimed_off"] == 1


def test_a_box_score_without_the_untimed_part_leaves_the_game_unchecked(
    built: tuple[Path, Path],
) -> None:
    box, pbp, poss, lineups = _game(built)
    blind = _fourth_quarter_blind(pbp)
    short = box | {"seconds": rel.floor_seconds(blind, lineups)}
    row = rel.check_game(short, blind, poss, lineups)
    assert (row["untimed_off"], row["short_box"]) == (None, True)

    checks = rel.check_season(*built, 2025)
    assert checks["short_box"].to_list() == [False]
    unknown = checks.with_columns(floor_off_s=pl.lit(None, pl.Float64), short_box=pl.lit(True))
    for good, passes in ((99, True), (98, False)):  # it counts as unchecked, never as passed
        season = rel.summarize(pl.concat([*[checks] * good, unknown]))
        assert season["passes"].to_list() == [passes]


def test_wrong_players_in_periods_without_a_clock_hold_the_season_back(
    built: tuple[Path, Path],
) -> None:
    checks = rel.check_season(*built, 2025)
    clockless = checks.with_columns(
        floor_off_s=pl.lit(None, pl.Float64), untimed_off=pl.lit(0, pl.Int64)
    )
    wrong = clockless.with_columns(untimed_off=pl.lit(2, pl.Int64))
    for good, passes in ((19, True), (18, False)):  # 1 of 20 may be off, 1 of 19 may not
        season = rel.summarize(pl.concat([checks, *[clockless] * good, wrong]))
        assert season["passes"].to_list() == [passes]


@pytest.mark.parametrize("status", ["not built", "no box score"])
def test_games_that_could_not_be_checked_hold_the_season_back(
    built: tuple[Path, Path], status: str
) -> None:
    checks = rel.check_season(*built, 2025)
    blank = checks.select(
        pl.col("game_id", "season", "season_type"),
        pl.lit(status).alias("status"),
        *(pl.lit(None, checks.schema[c]).alias(c) for c in checks.columns[4:]),
    )
    for good, passes in ((99, True), (98, False)):  # 1 of 100 may go unchecked, 1 of 99 may not
        season = rel.summarize(pl.concat([*[checks] * good, blank]))
        assert season["passes"].to_list() == [passes]


def test_a_game_without_a_box_score_is_named(built: tuple[Path, Path], tmp_path: Path) -> None:
    _root, staging = built
    row = rel.check_season(tmp_path, staging, 2025).row(0, named=True)
    assert (row["status"], row["score_ok"]) == ("no box score", None)


def test_nothing_is_uploaded_without_execute(
    built: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, staging = built
    calls: list[tuple[str, list[int], bool]] = []

    def _upload(folder: Path, tag: str, repo: str, *, seasons, exts, notes, dry_run):  # noqa: ANN001
        calls.append((tag, list(seasons), dry_run))
        files = sorted(p.name for p in folder.iterdir())
        return {"uploaded": len(files), "failed": [], "files": files}

    monkeypatch.setattr(rel, "upload_artifacts", _upload)
    args = ["-s", "2025", "-e", "2025", "--raw-root", str(root), "--staging", str(staging)]
    assert rel.main(args) == 0 and calls == []
    assert "would publish: [2025]" in capsys.readouterr().out

    assert rel.main([*args, "--execute"]) == 0
    assert calls == [(tag, [2025], False) for tag in rel.TAGS.values()]
    for family, tag in rel.TAGS.items():
        names = {p.name for p in (staging / "_release_build" / tag).iterdir()}
        assert names == {f"nbagl_{family}_2025.{e}" for e in ("parquet", "rds", "csv.gz")}


def test_a_season_that_fails_is_never_uploaded(
    built: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, staging = built
    monkeypatch.setattr(rel, "publish", lambda *a, **k: pytest.fail("uploaded a failed season"))
    monkeypatch.setitem(rel.GATES, "score_ok", 1.1)
    args = ["-s", "2025", "-e", "2025", "--raw-root", str(root), "--staging", str(staging)]
    assert rel.main([*args, "--execute"]) == 1
