"""The schedule correction publisher, on real release rows of the 2013 schedule's disputed game.

``tests/fixtures/game_disputes/schedule.parquet`` holds rows of the published schedules, the canceled
Boston v Indiana game (0021201214, listed 0-0) among them.
"""

import shutil
import subprocess
from pathlib import Path

import polars as pl
import pytest
import yaml
from nba_data_build import schedule_republish as sr
from nba_data_build.publish import _sha256

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = ROOT / "tests" / "fixtures" / "game_disputes" / "schedule.parquet"
CANCELED = "0021201214"
NAME = "nba_schedule_2013.parquet"
TRIO = ["nba_schedule_2013.csv.gz", "nba_schedule_2013.rds", NAME]


class Release:
    """A folder standing in for the release behind the ``gh`` calls the module makes."""

    def __init__(self, folder: Path):
        self.folder, self.uploads, self.corrupt = folder, [], None

    def __call__(self, args):
        if args[0] == "api":
            return "\n".join(f"{p.name}\t{_sha256(p)}" for p in sorted(self.folder.iterdir()))
        assert args[:2] == ["release", "upload"], args
        src = Path(args[3])
        self.uploads.append(src.name)
        shutil.copy(src, self.folder / src.name)
        if src.name == self.corrupt:
            (self.folder / src.name).write_bytes(b"cut short")
        return ""


def _null_points(df: pl.DataFrame, *games: str) -> pl.DataFrame:
    hit = pl.col("game_id").is_in(games)
    return df.with_columns(
        pl.when(~hit).then(pl.col(c)).alias(c) for c in ("home_pts", "away_pts")
    )


@pytest.fixture
def setup(tmp_path, monkeypatch):
    live, committed = tmp_path / "live", tmp_path / "committed"
    live.mkdir(), committed.mkdir()
    shutil.copy(PUBLISHED, live / NAME)
    for name in TRIO[:2]:
        (live / name).write_bytes(b"published before the correction")
    _null_points(pl.read_parquet(PUBLISHED), CANCELED).write_parquet(committed / NAME)
    monkeypatch.setattr(sr, "_download", lambda repo, name: (live / name).read_bytes())
    return Release(live), committed


def test_plan_names_the_change_and_uploads_nothing(setup, capsys):
    release, committed = setup
    assert sr.republish(2013, [CANCELED], committed=committed, runner=release) == []
    assert release.uploads == []
    out = capsys.readouterr().out
    assert f"{CANCELED}: home_pts, away_pts" in out and "plan only" in out


def test_execute_publishes_the_committed_bytes_parquet_last(setup, capsys):
    release, committed = setup
    kw = dict(committed=committed, runner=release, execute=True)
    assert sr.republish(2013, [CANCELED], **kw) == TRIO == release.uploads
    assert (release.folder / NAME).read_bytes() == (committed / NAME).read_bytes()
    csv = pl.read_csv(release.folder / TRIO[0], infer_schema=False)
    assert csv.filter(pl.col("game_id") == CANCELED)["home_pts"].to_list() == [None]
    # Run again: the release already holds the correction.
    assert sr.republish(2013, [CANCELED], **kw) == [] and release.uploads == TRIO
    assert "nothing to do" in capsys.readouterr().out


def test_refuses_any_other_set_of_changed_games(setup):
    release, committed = setup
    for games in (["0029600070"], [CANCELED, "0029600070"]):
        with pytest.raises(ValueError, match="not the ones named"):
            sr.republish(2013, games, committed=committed, runner=release, execute=True)
    _null_points(pl.read_parquet(PUBLISHED), CANCELED, "0029600070").write_parquet(committed / NAME)
    with pytest.raises(ValueError, match="not the ones named"):
        sr.republish(2013, [CANCELED], committed=committed, runner=release, execute=True)
    assert release.uploads == []


@pytest.mark.parametrize(
    "edit, message",
    [
        (lambda d: d.filter(pl.col("game_id") != CANCELED), "games or their order"),
        (lambda d: d.reverse(), "games or their order"),
        (lambda d: d.drop("away_pts"), "columns or types"),
        (lambda d: d.with_columns(pl.col("home_pts").cast(pl.Float64)), "columns or types"),
    ],
)
def test_refuses_anything_but_changed_cells(edit, message):
    old = pl.read_parquet(PUBLISHED)
    with pytest.raises(ValueError, match=message):
        sr.changed_games(old, edit(old))


def test_a_season_that_was_never_published_is_refused(setup):
    release, committed = setup
    (release.folder / NAME).unlink()
    with pytest.raises(ValueError, match="only replaces a published file"):
        sr.republish(2013, [CANCELED], committed=committed, runner=release, execute=True)
    assert release.uploads == []


@pytest.mark.parametrize("dropped", [0, 1, 2])
def test_a_run_that_lost_a_file_midway_can_be_finished(setup, dropped):
    """``--clobber`` deletes the old asset first, so a dropped upload leaves none."""
    release, committed = setup
    kw = dict(committed=committed, execute=True)

    def drops(args):
        if args[:2] == ["release", "upload"] and Path(args[3]).name == TRIO[dropped]:
            (release.folder / TRIO[dropped]).unlink()
            return ""
        return release(args)

    with pytest.raises(RuntimeError, match="after the upload"):
        sr.republish(2013, [CANCELED], runner=drops, **kw)
    assert sr.republish(2013, [CANCELED], runner=release, **kw) == TRIO
    assert (release.folder / NAME).read_bytes() == (committed / NAME).read_bytes()


def test_an_upload_that_does_not_read_back_stops_before_the_parquet(setup):
    release, committed = setup
    release.corrupt = TRIO[1]
    with pytest.raises(RuntimeError, match="after the upload"):
        sr.republish(2013, [CANCELED], committed=committed, runner=release, execute=True)
    # The old parquet stays, so the next run does not mistake this for a finished one.
    assert release.uploads == TRIO[:2]


def test_a_stale_download_is_refused(setup, monkeypatch):
    release, committed = setup
    monkeypatch.setattr(sr, "_download", lambda repo, name: b"an older copy")
    with pytest.raises(RuntimeError, match="does not match the release digest"):
        sr.republish(2013, [CANCELED], committed=committed, runner=release, execute=True)
    assert release.uploads == []


def test_workflow_plans_by_default_and_publishes_from_main_only():
    wf = yaml.safe_load((ROOT / ".github/workflows/republish_schedule.yml").read_text())
    inputs = wf[True]["workflow_dispatch"]["inputs"]  # YAML 1.1 reads `on` as True
    assert set(wf[True]) == {"workflow_dispatch"} and inputs["dry_run"]["default"] is True
    steps = wf["jobs"]["republish"]["steps"]
    assert "refs/heads/main" in steps[0]["if"] and "exit 1" in steps[0]["run"]
    script = steps[-1]["run"]
    assert "${{" not in script
    for dry, flag in (("true", False), ("false", True)):
        ran = subprocess.run(
            ["bash", "-ec", "uv() { printf '%s\\n' \"$@\"; }\n" + script],
            env={"SEASON": "2013", "GAMES": f"{CANCELED} 0029600070", "DRY_RUN": dry, "PATH": "/usr/bin:/bin"},
            capture_output=True, text=True, check=True,
        ).stdout.split()
        args = ran[ran.index("nba_data_build.schedule_republish") + 1 :]
        assert args == ["--season", "2013", "--games", CANCELED, "0029600070"] + ["--execute"] * flag
