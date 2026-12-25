"""``war`` counts each possession once (ACC-2026-0643). Real 2025-26 files, published before the repair."""

import functools
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import polars as pl
import pytest
from nba_data_build import publish as pb
from nba_model_publish import war_halving as wh
from nba_model_publish.builders import _team_season, calibrate_pts_per_win, player_war
from nba_model_publish.gates import scale_checks, war_per_game

FIXTURES = Path(__file__).parent / "fixtures" / "war_halving"
GAMES = 1230


@pytest.fixture
def published():
    return pl.read_parquet(FIXTURES / "impact_2026.parquet")


@pytest.fixture
def logs():
    return pl.read_parquet(FIXTURES / "team_logs_2026.parquet")


def test_the_builder_gives_the_league_fewer_wins_above_replacement_than_games(published, logs):
    regular = published.filter(pl.col("season_type") == "Regular Season")
    team_season = _team_season(logs.filter(pl.col("season_type") == "regular-season"))
    assert team_season["wins"].sum() == GAMES
    war = player_war(regular, replacement_level=-2.0, pts_per_win=calibrate_pts_per_win(team_season))
    assert regular["war"].sum() > GAMES, "the published file, before the repair"
    # 1,230 wins less 790 above replacement leave a team of replacement players 15 of its 82 games
    assert war["war"].sum() == pytest.approx(790, abs=1)


def test_the_publish_check_refuses_the_doubled_file(published):
    def status(frame):
        return {c["gate"]: c["status"] for c in scale_checks({2026: frame})}["war_per_game"]

    assert war_per_game(published) == pytest.approx(1.28, abs=0.005)
    assert status(published) == "FAIL"
    assert status(published.with_columns(pl.col("war") / 2)) == "PASS"
    # the band was drawn at the default replacement level and says nothing about another one
    other = scale_checks({2026: published}, replacement_level=-1.0)
    assert {c["gate"]: c["status"] for c in other}["war_per_game"] == "SKIPPED"


def test_factor_reads_two_then_one_and_nothing_else(published, logs):
    assert wh.factor(published, logs) == 2.0
    assert wh.factor(published.with_columns(pl.col("war") / 2), logs) == 1.0
    with pytest.raises(ValueError, match="neither"):
        wh.factor(published.with_columns(pl.col("war") * 1.001), logs)


def _release(root: Path, published: pl.DataFrame, logs: pl.DataFrame) -> Path:
    tag = root / wh.TAG
    tag.mkdir(parents=True)
    (root / wh.LOGS_TAG).mkdir()
    published.write_parquet(tag / "nba_player_impact_2026.parquet")
    logs.write_parquet(root / wh.LOGS_TAG / "team_game_logs_2026.parquet")
    pl.read_parquet(FIXTURES / "league_averages_2026.parquet").write_parquet(
        tag / "nba_player_impact_league_averages_2026.parquet"
    )
    digest = hashlib.sha256((tag / "nba_player_impact_2026.parquet").read_bytes()).hexdigest()
    row = {"season": 2026, "alignment": {"sha256": {"nba_player_impact_2026.parquet": digest}}}
    (tag / wh.CARD_NAME).write_text(json.dumps({"models": {"war": "old"}, "seasons": [row]}))
    return root


def test_repair_changes_war_and_nothing_else(published, logs, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    assert wh.repair([2026], _release(tmp_path / "rel", published, logs), out) == [2026]

    fixed = pl.read_parquet(out / "nba_player_impact_2026.parquet")
    assert fixed.drop("war").equals(published.drop("war"))
    assert (fixed["war"] * 2 - published["war"]).abs().max() < 1e-12

    old = pl.read_parquet(FIXTURES / "league_averages_2026.parquet")
    new = pl.read_parquet(out / "nba_player_impact_league_averages_2026.parquet")
    other = pl.col("metric") != "war"
    assert new.filter(other).equals(old.filter(other))
    regular = fixed.filter(pl.col("season_type") == "Regular Season")["war"]
    row = new.filter(~other, pl.col("category") == "player_impact_regular_season").row(0, named=True)
    assert (row["mean"], row["median"], row["sd"]) == pytest.approx(
        (regular.mean(), regular.median(), regular.std())
    )

    card = json.loads((out / wh.CARD_NAME).read_text())
    digest = hashlib.sha256((out / "nba_player_impact_2026.parquet").read_bytes()).hexdigest()
    assert card["seasons"][0]["alignment"]["sha256"]["nba_player_impact_2026.parquet"] == digest
    assert "counted once" in card["models"]["war"]
    assert {p.suffix for p in out.iterdir()} == {".parquet", ".csv", ".rds", ".json"}


IMPACT, AVERAGES = "nba_player_impact_2026.parquet", "nba_player_impact_league_averages_2026.parquet"


@pytest.mark.parametrize("arrived", [[], [IMPACT], [AVERAGES], [IMPACT, AVERAGES]])
def test_a_repair_that_was_cut_off_is_finished_by_the_next_one(published, logs, tmp_path, arrived):
    """The data files upload one by one and the card last, so any of them can be missing."""
    rel = _release(tmp_path / "rel", published, logs)
    data, first, second = rel / wh.TAG, tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    wh.repair([2026], rel, first)
    for name in arrived:
        shutil.copy(first / name, data)

    assert wh.repair([2026], rel, second) == ([] if len(arrived) == 2 else [2026])
    assert {p.name for p in second.glob("*.parquet")} == {IMPACT, AVERAGES} - set(arrived)
    for path in second.iterdir():
        shutil.copy(path, data)
    for name in (IMPACT, AVERAGES):
        assert pl.read_parquet(data / name).equals(pl.read_parquet(first / name))
    card = json.loads((data / wh.CARD_NAME).read_text())
    assert "counted once" in card["models"]["war"]
    digest = hashlib.sha256((data / IMPACT).read_bytes()).hexdigest()
    assert card["seasons"][0]["alignment"]["sha256"][IMPACT] == digest

    third = tmp_path / "third"
    third.mkdir()
    assert wh.repair([2026], rel, third) == [] and not list(third.iterdir())


def test_averages_that_are_not_the_seasons_stop_the_run(published, logs, tmp_path):
    rel = _release(tmp_path / "rel", published, logs)
    path = rel / wh.TAG / AVERAGES
    pl.read_parquet(path).with_columns(pl.col("mean") * 1.01).write_parquet(path)
    with pytest.raises(ValueError, match="averages"):
        wh.repair([2026], rel, tmp_path)


class FakeRelease:
    """The `gh` calls the repair makes, answered from a directory of real files."""

    def __init__(self, root: Path):
        self.root, self.uploaded, self.broken, self.on_upload = root, [], None, None

    def __call__(self, args: list[str]) -> str:
        if args[0] == "api":
            files = sorted((self.root / wh.TAG).iterdir())
            return "\n".join(f"{p.name}\t{pb._sha256(p)}" for p in files)
        verb, tag = args[1:3]
        if verb == "download":
            for flag, name in zip(args, args[1:]):
                if flag == "--pattern":
                    shutil.copy(self.root / tag / name, args[args.index("--dir") + 1])
            return ""
        assert verb == "upload"
        path = Path(args[3])
        if path.name == self.broken:
            raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 502")
        shutil.copy(path, self.root / tag)
        self.uploaded.append(path.name)
        if self.on_upload:
            self.on_upload(path.name)
        return ""


@pytest.fixture
def release(published, logs, tmp_path, monkeypatch):
    fake = FakeRelease(_release(tmp_path / "rel", published, logs))
    monkeypatch.setattr(wh, "fetch", functools.partial(wh.fetch, run=fake))
    monkeypatch.setattr(wh, "_gh_runner", fake)
    monkeypatch.setattr(pb, "_gh_runner", fake)
    return fake


def _run(out: Path, mode: str = "--publish") -> int:
    return wh.main(["--seasons", "2026", "--out", str(out), mode])


def test_a_dry_run_uploads_nothing(release, tmp_path):
    assert _run(tmp_path / "out", "--dry-run") == 0
    assert release.uploaded == []


@pytest.mark.parametrize("broken", [IMPACT, AVERAGES, wh.CARD_NAME])
def test_running_it_again_finishes_a_failed_upload(release, tmp_path, broken):
    release.broken = broken
    assert _run(tmp_path / "one") == 1
    release.broken = None
    assert _run(tmp_path / "two") == 0
    # the repository's copy gets every file the release holds, whichever run uploaded it
    for name in (IMPACT, AVERAGES, wh.CARD_NAME):
        assert (tmp_path / "two/tree" / name).read_bytes() == (release.root / wh.TAG / name).read_bytes()

    release.uploaded.clear()
    assert _run(tmp_path / "three") == 0
    assert release.uploaded == []


def test_a_directory_with_files_in_it_is_refused(release, tmp_path):
    (tmp_path / "out/published").mkdir(parents=True)
    with pytest.raises(SystemExit):
        _run(tmp_path / "out")
    assert release.uploaded == []


def test_a_card_another_publish_replaced_is_not_overwritten(release, tmp_path):
    card = release.root / wh.TAG / wh.CARD_NAME
    release.on_upload = lambda name: card.write_text("{}") if name == IMPACT else None
    with pytest.raises(SystemExit, match="another publish"):
        _run(tmp_path / "out")
    assert card.read_text() == "{}"


def test_a_file_the_card_does_not_describe_stops_the_run(published, logs, tmp_path):
    rel = _release(tmp_path / "rel", published, logs)
    published.head(5).write_parquet(rel / wh.TAG / "nba_player_impact_2026.parquet")
    with pytest.raises(ValueError, match="model card"):
        wh.repair([2026], rel, tmp_path)
