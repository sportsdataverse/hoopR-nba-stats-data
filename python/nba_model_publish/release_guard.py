"""Optimistic checks for a season update to the shared impact release."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import requests
from nba_data_build.publish import _gh_runner, _release_digests, _sha256

from .builders import CARD_NAME, SPM_SIDECAR_NAME
from .centering import SHIFTS_STEM

SIDECARS = (CARD_NAME, SPM_SIDECAR_NAME)


class ReleaseGuard:
    """Read the base once, then check for changes before each upload phase."""

    def __init__(self, repo: str, tag: str) -> None:
        self.repo, self.tag = repo, tag
        self.initial = self._digests()

    def _digests(self) -> dict[str, str]:
        return _release_digests(self.tag, self.repo, _gh_runner) or {}

    def read(self, name: str) -> dict | None:
        if name not in self.initial:
            return None
        url = f"https://github.com/{self.repo}/releases/download/{self.tag}/{name}"
        response = requests.get(url, timeout=60)
        response.raise_for_status()
        if self.initial[name] != "sha256:" + hashlib.sha256(response.content).hexdigest():
            raise ValueError(f"stale {name} response. Retry from a fresh release snapshot")
        return response.json()

    def check(self, out: Path, years: list[int], *, phase: str) -> None:
        """Verify sidecar freshness and exact parquet bytes, including upstream inputs."""
        remote = self._digests()
        for name in SIDECARS:
            expected = _sha256(out / name) if phase == "finished" else self.initial.get(name)
            if remote.get(name) != expected:
                raise ValueError(f"{phase}: {name} changed or failed to upload. Rebuild and retry")
        manifest = json.loads((out / CARD_NAME).read_text(encoding="utf-8"))
        rows = {row["season"]: row for row in manifest["seasons"]}
        upstream = {
            stem: _release_digests(tag, self.repo, _gh_runner) or {}
            for stem, tag in (
                ("possessions", "nba_stats_possessions"),
                ("schedule", "nba_stats_schedules"),
            )
        }
        for year in years:
            hashes = rows[year]["alignment"]["sha256"]
            for stem, assets in upstream.items():
                name = f"nba_{stem}_{year}.parquet"
                if assets.get(name) != "sha256:" + hashes[name]:
                    raise ValueError(f"{phase}: {name} changed. Rebuild and retry")
            # The season file and, for a centered season, the shifts file it cannot be read without.
            for name in (f"nba_player_impact_{year}.parquet", f"{SHIFTS_STEM}_{year}.parquet"):
                if name not in hashes and name.startswith(SHIFTS_STEM):
                    continue
                expected = self.initial.get(name) if phase == "data" else "sha256:" + hashes[name]
                if remote.get(name) != expected:
                    raise ValueError(
                        f"{phase}: {name} changed or failed to upload. Rebuild and retry"
                    )
