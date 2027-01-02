"""BOBAN's two sources: the history for finished seasons, the yearly pack for the one in progress."""

from __future__ import annotations

import subprocess

import polars as pl
import pytest
from nba_model_publish import boban

NOBODY = pl.DataFrame(schema={"player_id": pl.Int64, "o_box_prior": pl.Float64, "d_box_prior": pl.Float64})


def test_the_history_is_complete():
    past = boban.history()
    assert past.columns == ["player_id", "season", *boban.BOBAN_COLS]
    assert sorted(past["season"].unique()) == list(range(1998, past["season"].max() + 1))
    assert past.null_count().sum_horizontal().item() == 0
    assert not past.select("player_id", "season").is_duplicated().any()
    assert past.select(pl.col(boban.BOBAN_COLS).is_finite().all()).row(0) == (True, True, True)


def test_the_pack_of_the_season_after_the_history_is_there():
    assert (boban.FOLDER / f"pack_{boban.history()['season'].max() + 1}.zip").is_file()


def test_a_finished_season_is_read_and_not_rated(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("rated again"))
    past = boban.history()
    season = past["season"].max()
    got = boban.source("nowhere")(season, NOBODY)
    assert got.columns == ["player_id", *boban.BOBAN_COLS]
    assert got.equals(past.filter(pl.col("season") == season).drop("season"))


def test_a_season_without_its_pack_stops_the_build():
    season = boban.history()["season"].max() + 2
    with pytest.raises(FileNotFoundError, match=f"pack_{season}.zip"):
        boban.source("nowhere")(season, NOBODY)


def test_the_step_does_not_inherit_this_python(monkeypatch):
    for name in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME"):
        monkeypatch.setenv(name, "here")
    env = boban._own_environment()
    assert not {"VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME"} & set(env)
    assert env["POLARS_MAX_THREADS"] == "2" and "PATH" in env
