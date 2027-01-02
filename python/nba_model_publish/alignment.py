"""Validate the public regular-season RAPM contract before publishing a model card.

All hashes are of the original parquet bytes. Re-serializing a frame, even an
identical one, changes its provenance. Never mark an old card verified by default.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import subprocess
from pathlib import Path

import polars as pl
from sportsdataverse._common.factor_rapm import FACTORS, factor_rapm
from sportsdataverse.nba.nba_player_factor_rapm import nba_factor_rapm_rows
from sportsdataverse.nba.nba_rapm import RAPM_PENALTY, nba_rapm

from .builders import CARD_NAME
from .centering import SHIFTS_STEM, as_built, shifts_given
from .coverage import check_coverage, coverage
from .prior_informed import POSSESSIONS_TAG, release_bytes


def compare(rows: pl.DataFrame, impact: pl.DataFrame, shifts: pl.DataFrame | None = None) -> dict:
    """Fit at the frozen penalty. Keep diagnostics even when identity fails.

    The fit is compared with the ratings as built: a centered ``impact`` needs its ``shifts`` file.
    """
    fitted = nba_rapm(rows)
    published = as_built(impact, shifts_given(shifts)).filter(
        pl.col("season_type") == "Regular Season"
    )
    if fitted.is_empty() or published.is_empty():
        raise ValueError("missing regular-season rows")
    if fitted.schema["player_id"] != published.schema["player_id"]:
        raise ValueError("RAPM player_id types differ")
    both = fitted.join(published, on="player_id", suffix="_pub", validate="1:1")
    if published["player_id"].null_count() or fitted["player_id"].null_count():
        raise ValueError("null RAPM player ID")
    only_fit = sorted(set(fitted["player_id"]) - set(both["player_id"]))
    only_pub = sorted(set(published["player_id"]) - set(both["player_id"]))
    counts = ["off_poss", "def_poss"]
    delta = [fitted[c].sum() - published[c].sum() for c in counts]
    mismatched = both.filter(pl.any_horizontal(pl.col(c) != pl.col(c + "_pub") for c in counts))
    if any(published[c].null_count() for c in [*counts, "o_rapm", "d_rapm"]):
        raise ValueError("null RAPM values")
    gaps, correlations = [], []
    for c in ("o_rapm", "d_rapm"):
        if not both[c].is_finite().all() or not both[c + "_pub"].is_finite().all():
            raise ValueError("non-finite RAPM values")
        gap = (both[c] - both[c + "_pub"]).abs().max()
        corr = both.select(pl.corr(c, c + "_pub")).item()
        gaps.append(gap)
        correlations.append(corr if corr is not None and math.isfinite(corr) else None)
    passes = (
        not only_fit
        and not only_pub
        and not any(delta)
        and all(c is not None and c >= 0.9999 for c in correlations)
        and all(g is not None and g <= 0.1 for g in gaps)
    )
    return dict(
        passes=passes,
        players=both.height,
        delta=delta,
        only_fit=only_fit,
        only_impact=only_pub,
        differing_counts=mismatched.height,
        max_gap=gaps,
        correlation=correlations,
    )


def check_split(rows: pl.DataFrame) -> None:
    """Require both factor decompositions to reproduce the fixed-penalty totals."""
    split = factor_rapm(rows, player_dtype=pl.Int64(), min_poss=0, league_id="00")
    if split["ridge_alpha"].unique().to_list() != [RAPM_PENALTY["00"]]:
        raise ValueError("unexpected NBA ridge penalty")
    for side in ("o", "d"):
        names = [f"{side}_{f}_rapm" for f in FACTORS]
        if side == "d":
            names[names.index("d_orb_rapm")] = "d_drb_rapm"
        error = split.select(
            (pl.sum_horizontal(names, ignore_nulls=False) - pl.col(f"{side}_rapm")).abs()
        ).to_series()
        if error.null_count() or not error.is_finite().all() or error.max() >= 1e-9:
            raise ValueError(f"{side} factor components do not sum to RAPM")


def manifest(
    year: int,
    possessions: bytes,
    schedule: bytes,
    impact: bytes,
    *,
    revision: str,
    lineup_source: str,
    shifts: bytes | None = None,
) -> dict:
    """Refuse incompatible inputs before the first asset upload.

    ``shifts`` is the season's shifts file, which a centered ``impact`` cannot be checked without.
    """
    p, s, i = (pl.read_parquet(io.BytesIO(raw)) for raw in (possessions, schedule, impact))
    moved = None if shifts is None else pl.read_parquet(io.BytesIO(shifts))
    for frame in (p, s, i, *([] if moved is None else [moved])):
        if frame["season"].unique().to_list() != [year]:
            raise ValueError(f"wrong end year for {year}")
    rows = nba_factor_rapm_rows(p, s, "regular-season")
    games = coverage(p, s)
    check_coverage(games)
    parity = compare(rows, i, moved)
    if not parity["passes"]:
        raise ValueError(f"season {year}: release RAPM mismatch: {parity}")
    check_split(rows)
    return {
        "version": 1,
        "scope": "regular-season",
        "sha256": {
            f"nba_{stem}_{year}.parquet": hashlib.sha256(raw).hexdigest()
            for stem, raw in (
                ("possessions", possessions),
                ("schedule", schedule),
                ("player_impact", impact),
                *([] if shifts is None else [("player_impact_shifts", shifts)]),
            )
        },
        **games,
        "lineup_source": lineup_source,
        "producer_revision": revision,
        "penalty": RAPM_PENALTY["00"],
        "parity": parity,
    }


def capture_reader(captured: dict[str, str]):
    """Record the exact release input used for each fit, including playoff reads."""

    def read(repo: str, tag: str, name: str) -> pl.DataFrame:
        raw = release_bytes(repo, tag, name)
        digest = hashlib.sha256(raw).hexdigest()
        if captured.setdefault(name, digest) != digest:
            raise ValueError(f"{name} changed during fitting")
        return pl.read_parquet(io.BytesIO(raw))

    return read


def stamp(
    out: Path,
    years: list[int],
    repo: str,
    lineup_source: str,
    captured: dict[str, str] | None,
) -> None:
    """Bind the per-season card entries to the exact three assets checked."""
    path = out / CARD_NAME
    card = json.loads(path.read_text(encoding="utf-8"))
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=Path(__file__).parent, text=True
    ).strip()
    for year in years:
        (entry,) = [row for row in card["seasons"] if row["season"] == year]
        name = f"nba_possessions_{year}"
        raw = release_bytes(repo, POSSESSIONS_TAG, name)
        if captured is not None and captured.get(name) != hashlib.sha256(raw).hexdigest():
            raise ValueError(f"{name} changed before publication")
        entry["alignment"] = manifest(
            year,
            raw,
            release_bytes(repo, "nba_stats_schedules", f"nba_schedule_{year}"),
            (out / f"nba_player_impact_{year}.parquet").read_bytes(),
            revision=revision,
            lineup_source=lineup_source,
            shifts=moved.read_bytes()
            if (moved := out / f"{SHIFTS_STEM}_{year}.parquet").is_file()
            else None,
        )
        if captured is not None and entry["alignment"]["parity"]["differing_counts"]:
            raise ValueError(f"season {year}: per-player possession counts differ from fit input")
        entry["alignment"]["fit_source"] = "release" if captured is not None else "raw-compile"
    path.write_text(json.dumps(card, indent=2, allow_nan=False), encoding="utf-8")
