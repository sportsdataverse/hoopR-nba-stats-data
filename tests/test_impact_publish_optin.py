"""`nba_model_publish impact` must not publish unless asked, and the cron must ask.

`impact` used to call ``upload_artifacts`` unconditionally: publishing was the
default and ``--dry-run`` was the only way out, so any ad-hoc or exploratory
build rewrote a live release as a side effect.

The obvious fix -- make it build-only, like the league-dash backfill runner --
would have been worse here, because this publisher IS wired: a daily droplet
cron exists to publish `nba_player_impact` (scripts/P0_DROPLET_RUNBOOK.md §6).
Silently demoting it to a build would have turned a multi-hour job into a
no-op that still exits 0.

So the guard is two-sided, and both sides are pinned below:
  * the CLI default reaches no upload path at all, and
  * every wired invocation passes `--publish`.

Dropping either half re-opens one of the two failure modes.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import nba_model_publish.cli as cli
import polars as pl
import pytest
from nba_model_publish.builders import blank_boban_seasons
from nba_model_publish.cli import main

REPO = Path(__file__).resolve().parents[1]
RUNBOOK = REPO / "scripts" / "P0_DROPLET_RUNBOOK.md"
HANDOFF = REPO / "docs" / "WARM_HANDOFF.md"
LAUNCHER = REPO / "scripts" / "run_impact_backfill.sh"
WORKFLOW = REPO / ".github" / "workflows" / "nba_models.yml"


def _read(path: Path) -> str:
    """Read a pinned file, failing with the reason rather than a bare OSError.

    CI sparse-checkouts the repo, so a file this module asserts on can simply
    not be present -- which would surface as an inscrutable FileNotFoundError
    (it did, for `.github`, on the first run of this suite). Name the fix.
    """
    assert path.exists(), (
        f"{path.relative_to(REPO)} is missing -- if this is CI, add its top-level "
        "directory to the sparse-checkout in .github/workflows/tests.yml. "
        "Do not skip: an unread file is an unproven guard."
    )
    return path.read_text(encoding="utf-8")


@pytest.fixture
def impact_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., list[bool]]:
    """Run `impact` with the builder stubbed and every upload recorded, not performed.

    Returns a callable taking the extra CLI flags and returning the list of
    ``dry_run`` values ``upload_artifacts`` was called with -- empty list means
    the upload path was never reached.
    """
    built: dict[str, Any] = {}

    def _fake_build(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        built.update(kwargs)
        return [{"season": 2024, "rows": 3}]

    monkeypatch.setattr("nba_model_publish.builders.build_nba_player_impact", _fake_build)
    cli._build_kwargs_for_tests = built
    # The published earlier seasons are network, and the stubbed builder writes no file.
    monkeypatch.setattr(
        "nba_model_publish.builders.published_history", lambda before, **k: {before - 1: k}
    )
    monkeypatch.setattr("nba_model_publish.builders.blank_boban_seasons", lambda *a: [])
    monkeypatch.setattr(cli, "_resolve_proxy_provider", lambda *a, **k: None)

    calls: list[bool] = []
    order: list[str] = []

    def _fake_upload(*args: Any, dry_run: bool = False, **kwargs: Any) -> dict[str, Any]:
        calls.append(dry_run)
        order.append("upload")
        return {"uploaded": 0 if dry_run else 1, "files": ["x"], "failed": []}

    monkeypatch.setattr(cli, "upload_artifacts", _fake_upload)
    # The stubbed builder writes no card, and the release read is network: record
    # the card merge instead (its own teeth live in tests/test_impact_gates.py).
    from unittest.mock import Mock

    guard = Mock()
    guard.read.return_value = None
    monkeypatch.setattr("nba_model_publish.release_guard.ReleaseGuard", lambda *a: guard)
    cli._guard_for_tests = guard
    monkeypatch.setattr(
        "nba_model_publish.builders.merge_model_card", lambda *a, **k: order.append("card-merge")
    )
    monkeypatch.setattr(
        "nba_model_publish.builders.merge_spm_coefficients",
        lambda *a, **k: order.append("spm-merge"),
    )
    monkeypatch.setattr("nba_model_publish.alignment.stamp", lambda *a: order.append("align"))
    cli._order_for_tests = order

    # The publish floors run against the BUILT assets; this builder is stubbed
    # and writes none, so record the gate call instead of evaluating it. The
    # gate's own teeth live in tests/test_impact_gates.py; what matters here is
    # that it is reached, which `gate_calls` below pins.
    gate_calls: list[list[int]] = []
    monkeypatch.setattr(
        cli, "check_publish_floors", lambda out, seasons, **kw: gate_calls.append(list(seasons))
    )
    cli._gate_calls_for_tests = gate_calls

    def run(*extra: str) -> list[bool]:
        calls.clear()
        rc = main(["impact", "--seasons", "2024", "--out", str(tmp_path), *extra])
        assert rc == 0
        return list(calls)

    return run


# --- the default is non-publishing -------------------------------------------


def test_a_failed_upload_fails_the_run(
    impact_run: Callable[..., list[bool]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """2026-12-22: the 31-season run was green with 2008's parquet not uploaded."""
    monkeypatch.setattr(
        cli,
        "upload_artifacts",
        lambda *a, **k: {"uploaded": 1, "files": ["x", "y"], "failed": ["y"]},
    )
    assert main(["impact", "--seasons", "2024", "--out", str(tmp_path), "--publish"]) == 1
    assert main(["upload", "--dir", str(tmp_path), "--tag", "t"]) == 1


def test_default_never_reaches_the_upload_path(
    impact_run: Callable[..., list[bool]], capsys: pytest.CaptureFixture[str]
) -> None:
    """No flags: `upload_artifacts` is not called at all -- not even with dry_run=True."""
    assert impact_run() == []
    assert "publish: skipped" in capsys.readouterr().out


def test_default_is_not_merely_a_dry_run_upload(impact_run: Callable[..., list[bool]]) -> None:
    """Pinned separately: passing dry_run=True to the uploader would also 'not publish',
    but it still enumerates the release. The default must not touch it at all."""
    assert not impact_run(), "the default must reach zero upload calls, not a dry one"


# --- the publishing paths still publish --------------------------------------


def test_publish_flag_performs_the_upload(impact_run: Callable[..., list[bool]]) -> None:
    """The cron's flag: all three upload calls (shifts, seasons, model card) run for real."""
    assert impact_run("--publish") == [False, False, False]


def test_dry_run_plans_the_upload_without_performing_it(
    impact_run: Callable[..., list[bool]],
) -> None:
    assert impact_run("--dry-run") == [True, True, True]


def test_sidecar_merges_run_before_any_upload_and_never_on_a_plain_build(
    impact_run: Callable[..., list[bool]],
) -> None:
    """Both release sidecars are canonical: a publish (or its plan) merges onto them first."""
    impact_run()
    assert cli._order_for_tests == []
    for flag in ("--publish", "--dry-run"):
        cli._order_for_tests.clear()
        impact_run(flag)
        assert cli._order_for_tests == ["align", "spm-merge", "card-merge", *["upload"] * 3]


def test_dry_run_wins_over_publish(impact_run: Callable[..., list[bool]]) -> None:
    """Two flags, one rule: --dry-run is the stronger one, so a pasted-in
    --publish alongside it cannot upgrade the run into a real publish."""
    assert impact_run("--publish", "--dry-run") == [True, True, True]


# --- a one-season build starts from the published earlier seasons ---------------


def test_a_build_after_1997_is_seeded_from_the_release(
    impact_run: Callable[..., list[bool]],
) -> None:
    """Without the history adj-RAPM has no prior: 2026 and 2027 shipped that way."""
    impact_run()
    history = cli._build_kwargs_for_tests["history"]
    assert history == {2023: {"repo": cli._REPO_DEFAULT, "tag": "nba_player_impact"}}
    assert callable(cli._build_kwargs_for_tests["boban"])
    impact_run("--no-history")
    assert cli._build_kwargs_for_tests["history"] is None
    for flag in ("--publish", "--dry-run"):
        with pytest.raises(SystemExit, match="adj-RAPM has no prior in 2024"):
            impact_run("--no-history", flag)


def test_an_empty_boban_season_is_not_published(
    impact_run: Callable[..., list[bool]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("nba_model_publish.builders.blank_boban_seasons", lambda *a: [2024])
    assert impact_run() == []  # a build that uploads nothing is allowed
    for flag in ("--publish", "--dry-run"):
        with pytest.raises(SystemExit, match=r"BOBAN is empty for seasons \[2024\]"):
            impact_run(flag)


def test_blank_boban_seasons_reads_the_built_files(tmp_path: Path) -> None:
    for season, value in ((1997, None), (2025, 1.5), (2026, None)):
        pl.DataFrame(
            {"boban_filtered_skill": pl.Series([value, None], dtype=pl.Float64)}
        ).write_parquet(tmp_path / f"nba_player_impact_{season}.parquet")
    assert blank_boban_seasons(tmp_path, [2026, 1997, 2025]) == [2026]


def test_possessions_from_release_needs_the_game_logs(
    impact_run: Callable[..., list[bool]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SDV_PY_NBA_RAW_JSON_DIR", raising=False)
    with pytest.raises(SystemExit, match="needs --raw-store-dir"):
        impact_run("--possessions-from-release")
    with pytest.raises(SystemExit, match="'auto' lineups only"):
        impact_run("--possessions-from-release", "--raw-store-dir", "/s", "--lineup-source", "pbp")
    seen = []
    monkeypatch.setattr(
        "nba_model_publish.prior_informed.release_possessions",
        lambda season, log, **k: seen.append((season, k)),
    )
    impact_run("--possessions-from-release", "--raw-store-dir", "/store")
    cli._build_kwargs_for_tests["compile_season"](2024, "Playoffs")
    assert callable(seen[0][1].pop("read"))
    assert seen == [(2024, {"repo": cli._REPO_DEFAULT, "season_type": "Playoffs"})]
    impact_run()
    assert cli._build_kwargs_for_tests["compile_season"] is None


def test_workflow_reads_the_released_possessions() -> None:
    """A full rebuild fits on the runner only this way: compiling reads ~120k per-game files."""
    assert "--possessions-from-release" in _read(WORKFLOW)


# --- the wired invocations pass it -------------------------------------------


def _cron_lines(path: Path) -> list[str]:
    return [
        ln
        for ln in _read(path).splitlines()
        if "run_impact_backfill.sh" in ln and ln.lstrip().startswith("30 9 ")
    ]


@pytest.mark.parametrize("doc", [RUNBOOK, HANDOFF], ids=["runbook", "handoff"])
def test_documented_cron_still_publishes(doc: Path) -> None:
    """The whole point of the daily cron is publishing. A cron line without
    --publish runs for hours, logs EXIT=0, and writes nothing."""
    lines = _cron_lines(doc)
    assert lines, f"no impact cron line found in {doc.name} -- did it move?"
    for ln in lines:
        assert "--publish" in ln, f"{doc.name} cron line no longer publishes: {ln}"


def test_launcher_forwards_extra_flags_to_the_cli() -> None:
    """`--publish` only reaches the CLI because the launcher forwards "$@"."""
    body = _read(LAUNCHER)
    assert '"$@"' in body, "run_impact_backfill.sh stopped forwarding extra args"


def test_workflow_flags_follow_the_subcommand() -> None:
    """--repo/--dry-run/--publish belong to the `impact` subparser. They once
    preceded `impact`, which argparse rejects outright."""
    body = _read(WORKFLOW)
    run_block = body[body.index("uv run --no-sync python -m nba_model_08_impact") :]
    assert re.match(r"uv run --no-sync python -m nba_model_08_impact\b", run_block)
    for flag in ("--publish", "--dry-run"):
        assert flag in run_block, f"workflow lost {flag}"


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_launcher_is_syntactically_valid() -> None:
    assert subprocess.run([shutil.which("bash"), "-n", str(LAUNCHER)], timeout=60).returncode == 0


# --- the gate runs before anything is uploaded ---------------------------------


def test_the_publish_floors_run_on_every_invocation(impact_run: Callable[..., list[bool]]) -> None:
    """Including the non-publishing default: a build whose gates fail must be
    visible in the run that produced it, not first at upload time."""
    impact_run()
    assert cli._gate_calls_for_tests == [[2024]]
    impact_run("--publish")
    assert cli._gate_calls_for_tests[-1] == [2024]


def test_alignment_blocks_before_any_upload(impact_run, monkeypatch):
    def mismatch(*args):
        raise ValueError("release RAPM mismatch")

    monkeypatch.setattr("nba_model_publish.alignment.stamp", mismatch)
    for flag in ("--publish", "--dry-run"):
        with pytest.raises(ValueError, match="RAPM mismatch"):
            impact_run(flag)
    assert cli._order_for_tests == []


@pytest.mark.parametrize("fail_on", [1, 2, 3])
def test_partial_upload_fails_without_publishing_later_assets(
    impact_run, monkeypatch, tmp_path, fail_on
):
    """Three uploads in order: the shifts files, the season files, the json sidecars."""
    calls = []

    def upload(*args, **kwargs):
        calls.append(kwargs)
        failed = ["asset"] if len(calls) == fail_on else []
        return {"uploaded": int(not failed), "files": ["asset"], "failed": failed}

    monkeypatch.setattr(cli, "upload_artifacts", upload)
    assert main(["impact", "--seasons", "2024", "--out", str(tmp_path), "--publish"]) == 1
    assert len(calls) == fail_on
    # A centered season file is unreadable without its shifts file, so those land first
    # and a failure there leaves every season file on the release as it was.
    assert calls[0]["name_prefix"] == "nba_player_impact_shifts"
    assert calls[0]["seasons"] == [2024] and "pattern" not in calls[0]
    if fail_on >= 2:
        assert "pattern" not in calls[1] and "name_prefix" not in calls[1]
    if fail_on == 3:
        assert calls[2]["pattern"] == "*.json"


def test_no_alternate_route_around_impact_preflight(tmp_path):
    tag = ["--tag", "nba_player_impact"]
    with pytest.raises(SystemExit, match="Generic upload"):
        main(["upload", "--dir", str(tmp_path), *tag])
    with pytest.raises(SystemExit, match="d38-append"):
        main(
            [
                "d38-append",
                "--built",
                str(tmp_path),
                "--out",
                str(tmp_path),
                "--seasons",
                "2025",
                "--publish",
                *tag,
            ]
        )


def test_guards_cover_both_upload_phases(impact_run):
    impact_run("--publish")
    checks = cli._guard_for_tests.check.call_args_list
    assert [call.kwargs["phase"] for call in checks] == ["data", "sidecars", "finished"]


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
@pytest.mark.parametrize("args", [[], ["--lineup-source=pbp"], ["--lineup-source", "pbp"]])
def test_nightly_preserves_explicit_lineup_source(args, monkeypatch):
    monkeypatch.delenv("NBA_IMPACT_LINEUP_SOURCE", raising=False)
    script = _read(REPO / "scripts/nightly_nba_impact.sh")
    snippet = script[script.index('case " $* " in', script.index("Lineup source pinned")) :]
    snippet = snippet[: snippet.index("esac") + 4] + "\n" + 'printf "%s\\n" "$@"'
    actual = subprocess.check_output(
        [shutil.which("bash"), "-c", snippet, "nightly", *args], text=True, timeout=60
    )
    assert actual.splitlines() == (
        args or ["--lineup-source", "auto", "--possessions-from-release"]
    )
