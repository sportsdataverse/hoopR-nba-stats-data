"""BOBAN's one-time repair on the real 1996-97 to 1998-99 files, published before it (ACC-2026-0426)."""

import hashlib
import json
import shutil
from pathlib import Path

import polars as pl
import pytest
from nba_model_publish import boban_repair as br
from nba_model_publish.impact_ranks import MIN_N, RANK_COLS

FIXTURES = Path(__file__).parent / "fixtures" / "boban_repair"
SEASONS = [1997, 1998, 1999]


def ages_of(season):
    return pl.read_parquet(FIXTURES / "ages.parquet").filter(pl.col("season") == season).drop("season")


def possessions_of(season):
    return pl.read_parquet(FIXTURES / f"possessions_{season}.parquet")


@pytest.fixture
def published(tmp_path):
    folder = tmp_path / "published"
    folder.mkdir()
    rows = []
    for season in SEASONS:
        path = folder / f"{br.TAG}_{season}.parquet"
        shutil.copy(FIXTURES / f"impact_{season}.parquet", path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        rows.append({"season": season, "alignment": {"sha256": {path.name: digest}}})
        averages = FIXTURES / f"league_averages_{season}.parquet"
        if averages.is_file():
            shutil.copy(averages, folder / f"{br.TAG}_{averages.name}")
    (folder / br.CARD_NAME).write_text(json.dumps({"models": {"darko": "old"}, "seasons": rows}))
    return folder


def _out(tmp_path, name="out"):
    out = tmp_path / name
    out.mkdir()
    return out


def test_the_published_boban_was_the_seasons_own_rapm(published):
    impact = pl.read_parquet(published / f"{br.TAG}_1999.parquet")
    only_regular = impact.filter(pl.len().over("player_id") == 1).drop_nulls("boban_filtered_skill")
    gap = (only_regular["boban_filtered_skill"] - only_regular["rapm"]).abs()
    assert gap.quantile(0.9) < 0.01


def test_repair_changes_boban_and_the_ranks_and_nothing_else(published, tmp_path):
    out = _out(tmp_path)
    assert br.repair(SEASONS, published, out, ages_of, possessions_of) == [1998, 1999]
    for season in (1998, 1999):
        name = f"{br.TAG}_{season}.parquet"
        old, new = pl.read_parquet(published / name), pl.read_parquet(out / name)
        assert old.schema == new.schema
        rest = [c for c in old.columns if not c.startswith("boban_") and c not in RANK_COLS]
        assert new.select(rest).equals(old.select(rest))
        assert not new["boban_filtered_skill"].equals(old["boban_filtered_skill"])
        assert new["bpm_rank"].count() > old["bpm_rank"].count()
        games = possessions_of(season)
        played = {i for c in games.columns if "_player_" in c for i in games[c].drop_nulls()}
        blank = set(new.filter(pl.col("boban_filtered_skill").is_null())["player_id"])
        assert not blank & played
        averages = f"{br.TAG}_league_averages_{season}.parquet"
        a, b = pl.read_parquet(published / averages), pl.read_parquet(out / averages)
        others = ~(pl.col("metric").str.starts_with("boban_") | pl.col("metric").is_in(list(MIN_N)))
        assert br.same(a.filter(others), b.filter(others))
        assert not br.same(a, b)
        assert (out / name).with_suffix(".rds").is_file() and (out / name).with_suffix(".csv").is_file()


def test_a_repaired_file_is_left_alone(published, tmp_path):
    out = _out(tmp_path)
    br.repair(SEASONS, published, out, ages_of, possessions_of)
    for path in out.glob("*.parquet"):
        shutil.copy(path, published)
    again = _out(tmp_path, "again")
    assert br.repair(SEASONS, published, again, ages_of, possessions_of) == []
    assert not list(again.iterdir())


def test_ranks_left_on_the_old_samples_are_finished(published, tmp_path):
    """BOBAN published without the new ranks: a later run changes the ranks alone."""
    out = _out(tmp_path)
    br.repair(SEASONS, published, out, ages_of, possessions_of)
    path = published / f"{br.TAG}_1999.parquet"
    old, new = pl.read_parquet(path), pl.read_parquet(out / path.name)
    half = new.with_columns(old[c] for c in RANK_COLS)
    half.write_parquet(path)
    card = json.loads((published / br.CARD_NAME).read_text())
    card["seasons"][2]["alignment"]["sha256"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    (published / br.CARD_NAME).write_text(json.dumps(card))
    again = _out(tmp_path, "again")
    assert br.repair(SEASONS, published, again, ages_of, possessions_of) == [1998, 1999]
    assert pl.read_parquet(again / path.name).equals(new)


def test_averages_left_behind_by_a_cut_off_run_are_finished(published, tmp_path):
    out = _out(tmp_path)
    br.repair(SEASONS, published, out, ages_of, possessions_of)
    shutil.copy(out / f"{br.TAG}_1999.parquet", published)
    again = _out(tmp_path, "again")
    assert br.repair(SEASONS, published, again, ages_of, possessions_of) == [1998, 1999]
    assert not (again / f"{br.TAG}_1999.parquet").exists()
    assert (again / f"{br.TAG}_league_averages_1999.parquet").is_file()


def test_numbers_that_are_neither_stop_the_run(published, tmp_path):
    path = published / f"{br.TAG}_1999.parquet"
    pl.read_parquet(path).with_columns(pl.col("boban_filtered_skill") + 0.5).write_parquet(path)
    with pytest.raises(ValueError, match="neither"):
        br.repair(SEASONS, published, _out(tmp_path), ages_of, possessions_of)


def test_a_file_the_card_does_not_describe_stops_the_run(published, tmp_path):
    path = published / f"{br.TAG}_1998.parquet"
    pl.read_parquet(path).write_parquet(path, compression="uncompressed")
    with pytest.raises(ValueError, match="model card"):
        br.repair(SEASONS, published, _out(tmp_path), ages_of, possessions_of)
