"""When the published ratings are due a refit, on the release's real hashes of 2026-12-23."""

import copy
import datetime as dt
import json
import subprocess
from pathlib import Path

import pytest
from nba_model_publish import refit_check as R

HERE = Path(__file__).parent
SEASON = HERE / "fixtures/team_strength"
WORKFLOW = HERE.parent / ".github/workflows/nba_models.yml"
NOW = dt.datetime(2026, 12, 23, 20, tzinfo=dt.timezone.utc)
REFUSED = {
    "1997": ["0029600070", "0029600332", "0029600370"],
    "2004": ["0020300778"],
    "2013": ["0021201214"],
}


def _assets(raw):
    return {n: R.Asset(i, sha, dt.datetime.fromisoformat(at)) for n, (i, sha, at) in raw.items()}


@pytest.fixture
def state():
    """``decide`` arguments: every season fit on today's possessions, except the refused three."""
    raw = json.loads((HERE / "fixtures/refit_check/release_20261223.json").read_text())
    possessions, schedules = _assets(raw["possessions"]), _assets(raw["schedules"])
    blocked = {
        y: {
            "possessions": possessions[f"nba_possessions_{y}.parquet"].sha256,
            "schedule": schedules[f"nba_schedule_{y}.parquet"].sha256,
            "why": "partial regular-season coverage",
        }
        for y in REFUSED
    }
    seasons = []
    for y in range(1997, 2028):
        name = f"nba_possessions_{y}.parquet"
        seasons.append(
            {"season": y}
            if str(y) in REFUSED
            else {"season": y, "alignment": {"sha256": {name: possessions[name].sha256}}}
        )
    return {
        "card": {"seasons": seasons},
        "possessions": possessions,
        "schedules": schedules,
        "blocked": blocked,
        "now": NOW,
        "before": raw["card_before"],
    }


def _decide(state, **change):
    return R.decide(**({k: v for k, v in state.items() if k != "before"} | change))


def _repost(assets, name, at="2026-12-23T10:00:00+00:00"):
    out = copy.copy(assets)
    out[name] = out[name]._replace(sha256="0" * 64, updated_at=dt.datetime.fromisoformat(at))
    return out


def test_card_of_that_morning_was_due(state):
    d = _decide(state, card=state["before"])
    assert d.refit
    assert "27 finished seasons: [1998," in d.reason
    assert "[1997, 2004, 2013]" in d.reason
    assert "2027" not in d.reason


def test_nothing_to_do_when_every_other_season_matches(state):
    d = _decide(state)
    assert not d.refit
    assert "match the possessions of 27 finished seasons" in d.reason


def test_one_reposted_season_is_due(state):
    d = _decide(state, possessions=_repost(state["possessions"], "nba_possessions_2011.parquet"))
    assert d.refit
    assert "[2011]" in d.reason


def test_season_in_progress_never_counts(state):
    changed = _repost(state["possessions"], "nba_possessions_2027.parquet")
    assert not _decide(state, possessions=changed).refit
    july = {"possessions": changed, "now": dt.datetime(2027, 7, 12, 20, tzinfo=dt.timezone.utc)}
    assert not _decide(state, **july).refit
    july["now"] += dt.timedelta(days=1)
    assert _decide(state, **july).refit


@pytest.mark.parametrize(
    "files, name",
    [("possessions", "nba_possessions_1997.parquet"), ("schedules", "nba_schedule_1997.parquet")],
)
def test_refused_season_is_tried_again_when_either_file_changes(state, files, name):
    d = _decide(state, **{files: _repost(state[files], name)})
    assert d.refit
    assert "[1997]" in d.reason


def test_a_repost_still_uploading_is_left_alone(state):
    name = "nba_possessions_2011.parquet"
    for at, due in (("2026-12-23T19:01:00+00:00", False), ("2026-12-23T19:00:00+00:00", True)):
        assert _decide(state, possessions=_repost(state["possessions"], name, at)).refit is due


def test_missing_file_or_hash_raises(state):
    name = "nba_possessions_2011.parquet"
    without = {n: a for n, a in state["possessions"].items() if n != name}
    unhashed = state["possessions"] | {name: state["possessions"][name]._replace(sha256="")}
    for possessions in (without, unhashed):
        with pytest.raises(ValueError, match="2011"):
            _decide(state, possessions=possessions)


def test_ranges_skip_refused_seasons():
    kept = [y for y in range(1997, 2027) if str(y) not in REFUSED]
    assert R.ranges(kept) == ["1998:2003", "2005:2012", "2014:2026"]
    assert R.ranges([]) == []


def test_plan_applies_the_publish_guards_own_rule():
    """Season 2025's first 120 games, whole and with one game's possessions swapped for a one-short file."""
    import io

    import polars as pl

    p = (SEASON / "possessions/parquet/nba_possessions_2025.parquet").read_bytes()
    s = (SEASON / "schedules/parquet/nba_schedule_2025.parquet").read_bytes()
    frame = pl.read_parquet(io.BytesIO(p))
    game = frame["game_id"][0]
    short = io.BytesIO()
    frame.filter(pl.col("game_id") != game).write_parquet(short)

    def read(repo, tag, name):
        if tag == R.SCHEDULES_TAG:
            return s
        return short.getvalue() if name.endswith("2003") else p

    todo, refused = R.plan(range(2001, 2006), "offline", read)
    assert todo == ["2001:2002", "2004:2005"]
    assert list(refused) == ["2003"]
    assert game in refused["2003"]["why"]
    assert refused["2003"]["possessions"] == R.hashlib.sha256(short.getvalue()).hexdigest()
    assert refused["2003"]["schedule"] == R.hashlib.sha256(s).hexdigest()


def _gh(state, card):
    listing = {
        R.IMPACT_TAG: {R.CARD_NAME: R.Asset(7, "c" * 64, NOW)},
        R.POSSESSIONS_TAG: state["possessions"],
        R.SCHEDULES_TAG: state["schedules"],
    }

    def run(args):
        if args[-1].endswith("/assets/7"):
            return json.dumps(card)
        assets = listing[args[-1].rsplit("/", 1)[1]]
        return json.dumps(
            {
                "assets": [
                    {
                        "name": n,
                        "id": a.id,
                        "digest": f"sha256:{a.sha256}",
                        "updated_at": a.updated_at.isoformat(),
                    }
                    for n, a in assets.items()
                ]
            }
        )

    return run


@pytest.fixture
def outputs(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    monkeypatch.setattr(R, "BLOCKED", tmp_path / "blocked.json")
    return lambda: (tmp_path / "out").read_text().splitlines()[-1]


def test_the_check_reports_to_the_workflow(state, outputs):
    R.BLOCKED.write_text(json.dumps(state["blocked"]))
    assert R.main([], _gh(state, state["card"]), NOW) == 0
    assert outputs() == "refit=false"
    R.main([], _gh(state, state["before"]), NOW)
    assert outputs() == "refit=true"


def test_plan_publishes_nothing_when_only_refused_seasons_changed(state, outputs, monkeypatch):
    monkeypatch.setattr(
        R, "plan", lambda *a: (["1998:2003", "2005:2012", "2014:2026"], state["blocked"])
    )
    run = _gh(state, state["card"])
    assert R.main([], run, NOW) == 0  # no record yet: the three are unexplained
    assert outputs() == "refit=true"
    R.main(["--plan"], run, NOW)
    assert outputs() == "seasons="
    assert json.loads(R.BLOCKED.read_text()) == state["blocked"]
    R.main([], run, NOW)
    assert outputs() == "refit=false"
    R.main(["--plan"], _gh(state, state["before"]), NOW)
    assert outputs() == "seasons=1998:2003 2005:2012 2014:2026"


def test_committed_record_names_the_disputed_games():
    record = json.loads(R.BLOCKED.read_text())
    for y, r in record.items():
        assert len(r["possessions"]) == len(r["schedule"]) == 64
        assert all(g in r["why"] for g in REFUSED.get(y, []))


def test_the_check_runs_without_the_environment(tmp_path):
    """The workflow runs it before ``uv sync``: standard library only, by path."""
    done = subprocess.run(
        ["python3", "-I", "-S", str(Path(R.__file__)), "--help"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr


def _step(name):
    import yaml

    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    return next(
        s for job in steps.values() for s in job["steps"] if s.get("name", "").startswith(name)
    )


@pytest.mark.parametrize("dry, uploads", [("false", True), ("true", False)])
def test_the_build_step_publishes_each_range_in_order(tmp_path, dry, uploads):
    """The step's own script, with ``uv`` replaced by a stand-in that fails on the last range."""
    (tmp_path / "bin").mkdir()
    uv = tmp_path / "bin/uv"
    uv.write_text(
        '#!/bin/bash\necho "$@" >> "$LOG"\n'
        "while [ $# -gt 0 ]; do case $1 in --seasons) S=$2;; --out) O=$2;; esac; shift; done\n"
        '[ "$S" = 2014:2026 ] && exit 1\nmkdir -p "$O"; echo "$S" > "$O/nba_player_impact_${S%%:*}.parquet"; echo "$S" > "$O/nba_player_impact_card.json"\n'
    )
    uv.chmod(0o755)
    work = tmp_path / "repo/python"
    work.mkdir(parents=True)
    env = {
        "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin",
        "LOG": str(tmp_path / "log"),
        "SEASONS": "1998:2003 2005:2012 2014:2026",
        "DRY_RUN": dry,
        "NBA_RAW_STORE": "raw",
        "PUBLISH_REPO": "o/r",
    }
    script = _step("Build + publish")["run"]
    done = subprocess.run(
        ["bash", "-e", "-c", script], cwd=work, env=env, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 1
    calls = (tmp_path / "log").read_text().splitlines()
    assert [c.split("--seasons ")[1].split()[0] for c in calls] == [
        "1998:2003",
        "2005:2012",
        "2014:2026",
    ]
    assert all(c.endswith(" --publish" if uploads else " --dry-run") for c in calls)
    tree = tmp_path / "repo/nba_stats/player_impact"
    if uploads:
        assert sorted(f.name for f in (tree / "parquet").iterdir()) == [
            "nba_player_impact_1998.parquet",
            "nba_player_impact_2005.parquet",
        ]
        assert (tree / "nba_player_impact_card.json").read_text() == "2005:2012\n"
    else:
        assert not tree.exists()
