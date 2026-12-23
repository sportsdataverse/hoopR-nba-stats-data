"""Do the published player ratings still match the published possessions of the finished seasons?

``nba_player_impact`` is fit on the ``nba_stats_possessions`` release. When finished seasons' possessions
are republished, the ratings must be fit again (owner, 2026-12-23: do it after every repost). The model card
records the sha256 of the possessions file each season was fit on, so the test is exact: that hash against the
one GitHub computes for the asset now. No timestamps, and a repost of identical bytes asks for nothing.

The season in progress never counts: its possessions change every morning and ``scripts/nightly_nba_impact.sh``
refits it.

The publish guard (``alignment.stamp``) refuses a season whose possessions do not add up to the schedule's final
scores, and one refused season stops its whole run. Such a season keeps its published ratings, so it stays out of
step until its possessions or its schedule are corrected. :data:`BLOCKED` records the two files each refused season
was judged on: while both are unchanged there is nothing to try, and when either changes the season is judged again.

``.github/workflows/nba_models.yml`` runs both halves::

    python3 nba_model_publish/refit_check.py                       # is a refit due? standard library and gh only
    uv run python -m nba_model_publish.refit_check --plan          # which ranges can publish? rewrites BLOCKED
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Callable, NamedTuple, Optional

POSSESSIONS_TAG = "nba_stats_possessions"
SCHEDULES_TAG = "nba_stats_schedules"
IMPACT_TAG = "nba_player_impact"
CARD_NAME = "nba_player_impact_card.json"
BLOCKED = (
    Path(__file__).resolve().parents[2] / "nba_stats" / "player_impact" / "blocked_seasons.json"
)
FIRST_SEASON = 1997
NIGHTLY_ENDS = (7, 12)  # the last (month, day) the nightly refits the season in progress
SETTLE = dt.timedelta(minutes=60)  # a full repost took 2 h (2026-12-23), a file every few minutes

Runner = Callable[[list[str]], str]
Reader = Callable[[str, str, str], bytes]


class Asset(NamedTuple):
    """One release asset: its id, GitHub's sha256 of its bytes and its upload time."""

    id: int
    sha256: str
    updated_at: dt.datetime


class Decision(NamedTuple):
    """Whether a refit is due now, and why."""

    refit: bool
    reason: str


def _gh(args: list[str]) -> str:
    return subprocess.run(
        ["gh", *args], check=True, stdout=subprocess.PIPE, text=True, timeout=300
    ).stdout


def last_finished_season(today: dt.date) -> int:
    """The newest END-year season the nightly no longer refits."""
    return today.year if (today.month, today.day) > NIGHTLY_ENDS else today.year - 1


def release_assets(repo: str, tag: str, run: Runner = _gh) -> dict[str, Asset]:
    """``{asset name: Asset}`` of a release, from one API call."""
    listed = json.loads(run(["api", f"repos/{repo}/releases/tags/{tag}"]))["assets"]
    return {
        a["name"]: Asset(
            a["id"],
            (a.get("digest") or "").removeprefix("sha256:"),
            dt.datetime.fromisoformat(a["updated_at"].replace("Z", "+00:00")),
        )
        for a in listed
    }


def published_card(repo: str, run: Runner = _gh) -> dict[str, Any]:
    """The published model card, read through the API: the download URL can serve a cached older copy."""
    asset = release_assets(repo, IMPACT_TAG, run)[CARD_NAME]
    return json.loads(
        run(
            [
                "api",
                "-H",
                "Accept: application/octet-stream",
                f"repos/{repo}/releases/assets/{asset.id}",
            ]
        )
    )


def finished_seasons(today: dt.date) -> range:
    """Every END-year season the nightly no longer refits."""
    return range(FIRST_SEASON, last_finished_season(today) + 1)


def decide(
    card: dict[str, Any],
    possessions: dict[str, Asset],
    schedules: dict[str, Asset],
    blocked: dict[str, dict[str, Any]],
    now: dt.datetime,
) -> Decision:
    """Compare the card's possession hashes with the release's.

    Args:
        card: The published ``nba_player_impact_card.json``.
        possessions: The assets of :data:`POSSESSIONS_TAG`.
        schedules: The assets of :data:`SCHEDULES_TAG`.
        blocked: The contents of :data:`BLOCKED`.
        now: The current time (UTC, aware).

    Returns:
        ``refit`` only when a finished season differs, is not one already refused on these same two files, and
        no finished season's file is newer than :data:`SETTLE`: a repost uploads season by season, and a fit
        part way through it would be stale at its end.

    Raises:
        ValueError: If a finished season lacks a possessions or schedule file, or GitHub reports no hash for it.
    """
    fit_on = {
        s["season"]: s.get("alignment", {})
        .get("sha256", {})
        .get(f"nba_possessions_{s['season']}.parquet")
        for s in card["seasons"]
    }
    seasons = finished_seasons(now.date())
    files = {
        y: (
            possessions.get(f"nba_possessions_{y}.parquet"),
            schedules.get(f"nba_schedule_{y}.parquet"),
        )
        for y in seasons
    }
    missing = [y for y, pair in files.items() if any(f is None or not f.sha256 for f in pair)]
    if missing:
        raise ValueError(f"no possessions or schedule file, or no hash for it, in {missing}")
    stale = [y for y, (p, _) in files.items() if fit_on.get(y) != p.sha256]
    refused = [
        y
        for y in stale
        if (blocked.get(str(y), {}).get("possessions"), blocked.get(str(y), {}).get("schedule"))
        == (files[y][0].sha256, files[y][1].sha256)
    ]
    due = [y for y in stale if y not in refused]
    kept = f"; still refused by the publish guard on unchanged files: {refused}" if refused else ""
    if not due:
        return Decision(
            False,
            f"ratings match the possessions of {len(files) - len(stale)} finished seasons{kept}",
        )
    what = f"possessions changed since the fit for {len(due)} finished seasons: {due}{kept}"
    newest = max(p.updated_at for p, _ in files.values())
    if now - newest < SETTLE:
        return Decision(
            False, f"{what}; the last upload was {newest:%H:%M} UTC, waiting for the repost to end"
        )
    return Decision(True, what)


def ranges(seasons: list[int]) -> list[str]:
    """Consecutive seasons as ``START:END``, in order: each range takes its prior from the one before it."""
    out: list[list[int]] = []
    for y in sorted(seasons):
        if out and y == out[-1][1] + 1:
            out[-1][1] = y
        else:
            out.append([y, y])
    return [f"{a}:{b}" for a, b in out]


def plan(
    seasons: range, repo: str, read: Optional[Reader] = None
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Judge every finished season by the publish guard's own coverage rule.

    Returns:
        The ranges that can publish, and the refused seasons as :data:`BLOCKED` stores them.
    """
    import io

    import polars as pl

    from nba_model_publish.coverage import check_coverage, coverage
    from nba_model_publish.prior_informed import release_bytes

    read = read or release_bytes
    good: list[int] = []
    blocked: dict[str, dict[str, Any]] = {}
    for y in seasons:
        p, s = (
            read(repo, POSSESSIONS_TAG, f"nba_possessions_{y}"),
            read(repo, SCHEDULES_TAG, f"nba_schedule_{y}"),
        )
        frames = pl.read_parquet(io.BytesIO(p)), pl.read_parquet(io.BytesIO(s))
        try:
            check_coverage(coverage(*frames))
        except ValueError as refusal:
            blocked[str(y)] = {
                "possessions": hashlib.sha256(p).hexdigest(),
                "schedule": hashlib.sha256(s).hexdigest(),
                "why": str(refusal),
            }
        else:
            good.append(y)
    return ranges(good), blocked


def _output(**values: str) -> None:
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.writelines(f"{k}={v}\n" for k, v in values.items())


def main(
    argv: Optional[list[str]] = None, run: Runner = _gh, now: Optional[dt.datetime] = None
) -> int:
    """Print the decision (or, with ``--plan``, the ranges) and write it to ``$GITHUB_OUTPUT``."""
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--repo", default="sportsdataverse/sportsdataverse-data")
    p.add_argument(
        "--plan",
        action="store_true",
        help="list the ranges that can publish and rewrite the blocked file",
    )
    args = p.parse_args(argv)
    now = now or dt.datetime.now(dt.timezone.utc)
    if args.plan:
        todo, refused = plan(finished_seasons(now.date()), args.repo)
        BLOCKED.parent.mkdir(parents=True, exist_ok=True)
        BLOCKED.write_text(json.dumps(refused, indent=2) + "\n", encoding="utf-8")
        for y, r in refused.items():
            print(f"{y} keeps its published ratings: {r['why']}")
    d = decide(
        published_card(args.repo, run),
        release_assets(args.repo, POSSESSIONS_TAG, run),
        release_assets(args.repo, SCHEDULES_TAG, run),
        json.loads(BLOCKED.read_text(encoding="utf-8")) if BLOCKED.exists() else {},
        now,
    )
    if args.plan:
        # Every changed season may just have been refused: then there is nothing to publish.
        seasons = " ".join(todo) if d.refit else ""
        print(f"seasons={seasons}: {d.reason}")
        _output(seasons=seasons)
        return 0
    print(f"refit={str(d.refit).lower()}: {d.reason}")
    _output(refit=str(d.refit).lower())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
