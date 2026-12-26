"""Stage 14 (``nba_model_publish game-stints``) on four real games, against the official box score."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest
import yaml
from nba_model_publish import cli, game_stints
from nba_model_publish.game_stints import ON_OFF, STINTS, TABLES, UNITS

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "game_stints"
SEASON = 2026
BOX = {
    "points": "points",
    "fgm": "field_goals_made",
    "fga": "field_goals_attempted",
    "fg3m": "three_pointers_made",
    "fg3a": "three_pointers_attempted",
    "ftm": "free_throws_made",
    "fta": "free_throws_attempted",
    "oreb": "rebounds_offensive",
    "dreb": "rebounds_defensive",
    "ast": "assists",
    "stl": "steals",
    "blk": "blocks",
    "tov": "turnovers",
    "pf": "fouls_personal",
    "plus_minus": "plus_minus_points",
}


def _inputs() -> tuple[pl.DataFrame, ...]:
    return tuple(
        pl.read_parquet(FIXTURE / f"{n}.parquet")
        for n in ("play_by_play", "lineups", "possessions", "schedule")
    )


@pytest.fixture(scope="module")
def built():
    inputs = _inputs()
    tables, unit_totals = game_stints.build_season(*inputs)
    return SimpleNamespace(
        tables=tables, unit_totals=unit_totals, pbp=inputs[0], schedule=inputs[3]
    )


def _check(built, **change):
    args = {**vars(built), **change}
    return game_stints.check_season(
        SEASON, args["tables"], args["unit_totals"], args["pbp"], args["schedule"]
    )


def _with(built, tag, frame):
    return {"tables": {**built.tables, tag: frame}}


def test_stints_add_up_to_the_official_box_score(built):
    box = pl.read_parquet(FIXTURE / "player_box.parquet").with_columns(
        pl.col("minutes").str.split(":").cast(pl.List(pl.Float64), strict=False)
    )
    box = box.filter(pl.col("minutes").list.len() == 2).select(
        "game_id",
        pl.col("person_id").cast(pl.Int64).alias("player_id"),
        *(pl.col(c).cast(pl.Int64).alias(f"box_{k}") for k, c in BOX.items()),
        box_seconds=pl.col("minutes").list.get(0) * 60 + pl.col("minutes").list.get(1),
    )
    ours = (
        built.tables[STINTS]
        .group_by("game_id", "player_id")
        .agg(pl.col(*BOX, "seconds").sum())
        .filter(pl.col("game_id").is_in(box["game_id"].unique().to_list()))
    )
    # the one player the play-by-play never names (2:34 played, no statistic), so he has no stint;
    # it is also why that game's lineups do not add up
    unnamed = box.join(ours, on=["game_id", "player_id"], how="anti")
    assert unnamed.select("game_id", "player_id", "box_seconds").rows() == [
        ("0022500576", 1642359, 154.0)
    ]
    both = ours.join(box, on=["game_id", "player_id"])
    assert both.height == ours.height == box.height - 1 == 60
    for col in BOX:
        off = both.filter(pl.col(col) != pl.col(f"box_{col}"))
        assert off.is_empty(), (col, off.select("game_id", "player_id", col, f"box_{col}"))
    assert (both["seconds"] - both["box_seconds"]).abs().max() <= 0.5


def test_real_games_pass_and_the_odd_one_is_on_the_card(built):
    row = _check(built)
    assert row["games"] == 4 and row["no_play_by_play"] == {} and row["no_final_score"] == []
    off = row["disagree_with_final_score"]
    assert off["unit_totals"] == {"n": 1, "of": 8, "games": ["0022500576"]}
    assert off["own_points"]["n"] == off["on_off"]["n"] == 0
    assert row["rows"] == {t: f.height for t, f in built.tables.items()}


def test_a_break_in_the_tables_fails(built):
    stints, units, on_off = (built.tables[t] for t in TABLES)
    game = pl.col("game_id") == "0022500400"
    with pytest.raises(ValueError, match="nba_game_stints has 1 duplicate"):
        _check(built, **_with(built, STINTS, pl.concat([stints, stints.head(1)])))
    with pytest.raises(ValueError, match=r"nba_game_stints has nulls: \['seconds'\]"):
        nulled = stints.with_columns(pl.when(~game).then("seconds").alias("seconds"))
        _check(built, **_with(built, STINTS, nulled))
    with pytest.raises(ValueError, match="nba_game_units misses 1 games .*0022500400"):
        _check(built, **_with(built, UNITS, units.filter(~game)))
    with pytest.raises(ValueError, match="nba_game_on_off holds seasons"):
        _check(built, **_with(built, ON_OFF, on_off.with_columns(season=pl.lit(2025))))


def test_a_break_against_the_final_score_fails(built):
    stints, on_off = built.tables[STINTS], built.tables[ON_OFF]
    with pytest.raises(ValueError, match="own_points: 8 of 8"):
        _check(built, **_with(built, STINTS, stints.with_columns(pl.col("points") * 2)))
    with pytest.raises(ValueError, match="floor_points: 8 of 8"):
        _check(built, **_with(built, STINTS, stints.with_columns(pl.col("pts") * 2)))
    with pytest.raises(ValueError, match="on_off: 4 of 4"):
        _check(built, **_with(built, ON_OFF, on_off.with_columns(pl.col("pts_on") + 1)))
    with pytest.raises(ValueError, match="unit_totals: 3 of 8"):
        _check(built, unit_totals=pl.concat([built.unit_totals] * 3))


def test_a_game_without_play_by_play_fails_once_it_is_late(built, monkeypatch):
    gone = "0022500400"  # played 2025-12-21
    keep = pl.col("game_id") != gone
    less = {
        "tables": {t: f.filter(keep) for t, f in built.tables.items()},
        "pbp": built.pbp.filter(keep),
    }
    with pytest.raises(ValueError, match=f"capture them again: .*{gone}"):
        _check(built, **less)
    monkeypatch.setattr(game_stints, "_today", lambda: dt.date(2025, 12, 23))
    assert _check(built, **less)["no_play_by_play"] == {"regular-season": [gone]}
    monkeypatch.undo()
    monkeypatch.setattr(game_stints, "KNOWN_NO_PBP", frozenset({gone}))
    assert _check(built, **less)["games"] == 3


def test_an_unfinished_game_fails_unless_it_is_all_star_weekend(built):
    game = pl.col("game_id") == "0022500400"
    unscored = built.schedule.with_columns(
        pl.when(~game).then(pl.col("home_pts", "away_pts")).name.keep()
    )
    with pytest.raises(ValueError, match="1 games that are not finished"):
        _check(built, schedule=unscored)
    all_star = unscored.with_columns(
        season_type=pl.when(game).then(pl.lit("all-star")).otherwise("season_type")
    )
    assert _check(built, schedule=all_star)["no_final_score"] == ["0022500400"]


def _run(monkeypatch, tmp_path, *flags):
    calls = []

    def upload(path, tag, repo, **kw):
        found = [
            p
            for e in kw.get("exts") or [None]
            for p in Path(path).glob(f"*.{e}" if e else kw["pattern"])
        ]
        calls.append((tag, sorted(p.name for p in found), kw["dry_run"]))
        return {"files": found, "failed": []}

    monkeypatch.setattr(game_stints, "load_inputs", lambda season: _inputs())
    monkeypatch.setattr(game_stints, "upload_artifacts", upload)
    monkeypatch.setattr("nba_model_publish.builders.published_model_card", lambda *a: None)
    out = tmp_path / "out"
    rc = cli.main(["game-stints", "--seasons", str(SEASON), "--out", str(out), *flags])
    return rc, calls, out


def test_nothing_is_uploaded_without_publish(monkeypatch, tmp_path):
    rc, calls, out = _run(monkeypatch, tmp_path)
    assert (rc, calls) == (0, [])
    for tag, keys in TABLES.items():
        frame = pl.read_parquet(out / tag / f"{tag}_{SEASON}.parquet")
        assert frame.equals(frame.sort(keys)) and frame.height
        card = json.loads((out / tag / f"{tag}_card.json").read_text())
        assert [s["season"] for s in card["seasons"]] == [SEASON]
    with pytest.raises(SystemExit, match="not empty"):
        _run(monkeypatch, tmp_path)


@pytest.mark.parametrize("flags", [("--dry-run",), ("--publish", "--dry-run")])
def test_dry_run_plans_every_file_and_wins_over_publish(monkeypatch, tmp_path, flags):
    rc, calls, _ = _run(monkeypatch, tmp_path, *flags)
    assert rc == 0 and all(dry for *_, dry in calls)
    data = {tag: names for tag, names, _ in calls if not names[0].endswith("_card.json")}
    assert data[UNITS] == [f"{UNITS}_{SEASON}.parquet", f"{UNITS}_{SEASON}.rds"]
    assert len(data[STINTS]) == len(data[ON_OFF]) == 3
    assert len(calls) == 6


def test_the_workflow_is_by_hand_and_dry_by_default():
    path = ROOT / ".github" / "workflows" / "nba_game_stints.yml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert list(doc[True]) == ["workflow_dispatch"]  # yaml reads the key `on` as True
    assert doc[True]["workflow_dispatch"]["inputs"]["dry_run"]["default"] is True
    build = doc["jobs"]["game_stints"]["steps"][-1]["run"]
    assert 'if [ "$DRY_RUN" = "false" ]; then MODE=--publish; else MODE=--dry-run; fi' in build


def test_a_game_without_a_clock_is_only_left_out_of_all_star_weekend(built):
    pbp = pl.read_parquet(FIXTURE / "no_clock_play_by_play.parquet")
    schedule = pl.read_parquet(FIXTURE / "no_clock_schedule.parquet")
    assert game_stints.untimed_games(pbp, schedule) == ["0032300004", "0032400004"]
    assert game_stints.untimed_games(built.pbp, built.schedule) == []
    with pytest.raises(ValueError, match="without a game clock: .*0032300004.* \\(2\\)"):
        game_stints.untimed_games(pbp, schedule.with_columns(season_type=pl.lit("regular-season")))


def test_stint_seconds_that_no_clock_allows_fail(built):
    stints = built.tables[STINTS]
    with pytest.raises(ValueError, match="stints with negative seconds"):
        _check(built, **_with(built, STINTS, stints.with_columns(-pl.col("seconds"))))
    with pytest.raises(ValueError, match="more seconds in a period than its clock.*0022500400"):
        _check(built, **_with(built, STINTS, stints.with_columns(pl.col("seconds") + 5)))
    # overtime is 5 minutes, however long the quarters are
    late = pl.when(pl.col("stint_number") == 1).then(5).otherwise("period")
    with pytest.raises(ValueError, match="more seconds in a period than its clock"):
        _check(built, **_with(built, STINTS, stints.with_columns(late.alias("period"))))


def test_a_period_nobody_played_is_dropped(built):
    pbp = pl.read_parquet(FIXTURE / "odd_periods_play_by_play.parquet")
    ghost = game_stints.unplayed_periods(pbp)
    assert ghost.rows() == [("0021500916", 5)]
    assert game_stints.unplayed_periods(built.pbp).is_empty()
    extra = built.pbp.filter(pl.col("game_id") == "0022500400").head(1)
    blank = extra.with_columns(
        period=pl.lit(5, extra["period"].dtype), person_id=0 * pl.col("person_id")
    )
    stints = built.tables[STINTS]
    row = stints.filter(pl.col("game_id") == "0022500400").head(1)
    row = row.with_columns(
        period=pl.lit(5, row["period"].dtype), stint_number=99 + 0 * pl.col("stint_number")
    )
    with pytest.raises(ValueError, match="stints in a period nobody played: .*0022500400"):
        _check(
            built,
            pbp=pl.concat([built.pbp, blank]),
            **_with(built, STINTS, pl.concat([stints, row])),
        )


def test_an_all_star_game_that_ends_on_a_target_score_is_left_out():
    pbp = pl.read_parquet(FIXTURE / "odd_periods_play_by_play.parquet")
    schedule = pl.read_parquet(FIXTURE / "odd_periods_schedule.parquet")
    assert game_stints.untimed_games(pbp, schedule) == ["0031900001"]
    with pytest.raises(ValueError, match="without a game clock: .*0031900001"):
        game_stints.untimed_games(pbp, schedule.with_columns(season_type=pl.lit("regular-season")))
