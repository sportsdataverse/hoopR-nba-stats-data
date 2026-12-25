"""``python -m nba_data_build.shooting_cli`` -- compile ``nba_stats_shooting``.

Who shoots from where, and who defends it: seven season-level endpoints that
``hoopR-nba-stats-raw`` has captured from the start and nothing compiled.

===========================  =================================  =========  =======
table                        endpoint                           row        seasons
===========================  =================================  =========  =======
``player_shot_locations``    ``leaguedashplayershotlocations``  player     1997-
``team_shot_locations``      ``leaguedashteamshotlocations``    team       1997-
``player_opp_shot_locations``  the same, measure ``Opponent``   player     1997-
``team_opp_shot_locations``    the same, measure ``Opponent``   team       1997-
``player_shots``             ``leaguedashplayerptshot``         player     2014-
``team_shots``               ``leaguedashteamptshot``           team       2014-
``opp_shots``                ``leaguedashoppptshot``            team       2014-
``player_shot_defense``      ``leaguedashptdefend``             player     2014-
``team_shot_defense``        ``leaguedashptteamdefend``         team       2014-
===========================  =================================  =========  =======

**One asset per table and season, slices stacked.** The sibling compiles write one
asset per raw file. Here that would be about 1,260 assets, and a GitHub release
holds 1,000. So ``season_type``, ``per_mode`` and (shot defense)
``defense_category`` are COLUMNS, and a reader must filter on them before summing.

Stacking could hide a slice that failed to download, which one-asset-per-file
cannot. So a season type is all or nothing: every slice has rows or none has.
Anything between raises :class:`IncompleteSeasonError` and that table is not written.

Three things about the source, all measured on the full store (2026-12-25):

* ``player_shot_defense`` has two rows for a player the source splits at a trade
  (Mikal Bridges 2023, one player each in 2014, 2015 and 2018). The rows carry the
  same last team and cover different games, so they add up.
* From 2018 to 2025 the player shot-defense attempts add up to 9 to 11% MORE than
  the team attempts (exactly equal 2014 to 2017). Do not build team numbers from it.
* ``*_shots`` counts tracked shots: over a full season 0.1 to 1.1% fewer than the zones
  hold, and up to 4% fewer for one team. The season in progress runs further behind.

Makes no network calls -- every payload is already in the raw store. Seasons are
END years (2016 = 2015-16): the raw-store dir and the asset year are the same.

Example::

    python -m nba_data_build.shooting_cli --seasons 2025 2026
    python -m nba_data_build.shooting_cli --seasons 2025 --publish
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import polars as pl

from .publish import upload_artifacts
from .raw_compile import REPO, clear_seasons, read_result_sets, write_asset
from .synergy_cli import raw_root

logger = logging.getLogger(__name__)

_TAG = "nba_stats_shooting"
_NOTES = (
    "NBA shooting and shot defense by season, from stats.nba.com: shot locations by zone for players and "
    "teams, own and opponent (1996-97 on), tracked shots (2013-14 on) and shots defended (2013-14 on). One "
    "parquet file per table and season END year. Each file stacks season_type, per_mode and, for shot "
    "defense, defense_category: filter on them before summing. Built by hoopR-nba-stats-data "
    "nba_data_build.shooting_cli."
)

#: END years with rows, measured 2026-12-25 on the raw store.
FIRST_SEASON = 1997
FIRST_TRACKED_SEASON = 2014
LAST_SEASON = 2027

_SEASON_TYPES = {"regular-season": "Regular Season", "playoffs": "Playoffs"}
_PER_MODES = {"pergame": "PerGame", "totals": "Totals"}

#: raw file slug -> (``DefenseCategory`` in the payload, that file's own names for
#: made, attempted, percentage and the shooters' usual percentage)
_DEFENSE = {
    "overall": ("Overall", ("d_fgm", "d_fga", "d_fg_pct", "normal_fg_pct")),
    "2-pointers": ("2 Pointers", ("fg2_m", "fg2_a", "fg2_pct", "ns_fg2_pct")),
    "3-pointers": ("3 Pointers", ("fg3_m", "fg3_a", "fg3_pct", "ns_fg3_pct")),
    "less-than-6ft": (
        "Less Than 6Ft",
        ("fgm_lt_06", "fga_lt_06", "lt_06_pct", "ns_lt_06_pct"),
    ),
    "less-than-10ft": (
        "Less Than 10Ft",
        ("fgm_lt_10", "fga_lt_10", "lt_10_pct", "ns_lt_10_pct"),
    ),
    "greater-than-15ft": (
        "Greater Than 15Ft",
        ("fgm_gt_15", "fga_gt_15", "gt_15_pct", "ns_gt_15_pct"),
    ),
}

_INT = {"player_id", "team_id", "player_last_team_id", "gp", "g", "season"}
_TEXT = {
    "player_name",
    "nickname",
    "team_name",
    "team_abbreviation",
    "player_last_team_abbreviation",
    "player_position",
    "season_type",
    "per_mode",
    "defense_category",
}


class IncompleteSeasonError(ValueError):
    """Some slices of a season type have rows and others have none."""


@dataclass(frozen=True)
class Table:
    """One published table: its endpoint, first season and the raw file's middle part."""

    endpoint: str
    first_season: int
    #: file-name middle -> ``defense_category`` ("" = no such axis in the file name)
    middles: tuple[str, ...] = ("",)

    def stems(self, season_type: str) -> list[tuple[str, str, str]]:
        """Every ``(file stem, middle, per mode)`` the season type should have."""
        return [
            ("_".join(p for p in (season_type, middle, per_mode) if p), middle, per_mode)
            for middle in self.middles
            for per_mode in _PER_MODES
        ]


TABLES: dict[str, Table] = {
    "player_shot_locations": Table("leaguedashplayershotlocations", FIRST_SEASON, ("base",)),
    "team_shot_locations": Table("leaguedashteamshotlocations", FIRST_SEASON, ("base",)),
    "player_opp_shot_locations": Table(
        "leaguedashplayershotlocations", FIRST_SEASON, ("opponent",)
    ),
    "team_opp_shot_locations": Table("leaguedashteamshotlocations", FIRST_SEASON, ("opponent",)),
    "player_shots": Table("leaguedashplayerptshot", FIRST_TRACKED_SEASON),
    "team_shots": Table("leaguedashteamptshot", FIRST_TRACKED_SEASON),
    "opp_shots": Table("leaguedashoppptshot", FIRST_TRACKED_SEASON),
    "player_shot_defense": Table("leaguedashptdefend", FIRST_TRACKED_SEASON, tuple(_DEFENSE)),
    "team_shot_defense": Table("leaguedashptteamdefend", FIRST_TRACKED_SEASON, tuple(_DEFENSE)),
}


def _check_labels(path: Path, season: int, season_type: str, middle: str, per_mode: str) -> None:
    """Raise when the payload was requested for another slice than its file name says.

    A mislabelled capture is well-formed and would be stacked under the wrong label.
    A parameter the payload leaves out (``leaguedashoppptshot`` has no ``Season``) is
    not checked.
    """
    params = json.loads(path.read_text(encoding="utf-8")).get("parameters") or {}
    expected = {
        # "2024-25" from the tracking endpoints, "2024" from the shot-location ones
        "Season": str(season - 1),
        "SeasonType": _SEASON_TYPES[season_type],
        "PerMode": _PER_MODES[per_mode],
    }
    if middle in _DEFENSE:
        expected["DefenseCategory"] = _DEFENSE[middle][0]
    elif middle:
        expected["MeasureType"] = middle.capitalize()
    for name, want in expected.items():
        got = params.get(name)
        if got is not None and (str(got)[:4] if name == "Season" else str(got)) != want:
            raise ValueError(f"{path}: payload says {name}={got!r}, the file name says {want!r}")


def _tidy(
    frame: pl.DataFrame, season: int, season_type: str, middle: str, per_mode: str
) -> pl.DataFrame:
    """One slice with the shared column names, the labels stamped and fixed types."""
    if middle in _DEFENSE:
        made, att, pct, normal = _DEFENSE[middle][1]
        frame = frame.rename(
            {
                made: "d_fgm",
                att: "d_fga",
                pct: "d_fg_pct",
                normal: "normal_fg_pct",
                **({"plusminus": "pct_plusminus"} if "plusminus" in frame.columns else {}),
            }
        )
    frame = frame.rename(
        {
            c: "player_id" if c == "close_def_person_id" else re.sub(r"[()]", "", c)
            for c in frame.columns
        }
    ).with_columns(
        season=pl.lit(season),
        season_type=pl.lit(season_type),
        per_mode=pl.lit(per_mode),
        **({"defense_category": pl.lit(middle)} if middle in _DEFENSE else {}),
    )
    # one schema for every season: an all-whole-number slice parses as Int64
    return frame.with_columns(
        pl.col(c).cast(pl.Int64 if c in _INT else pl.String if c in _TEXT else pl.Float64)
        for c in frame.columns
    )


def compile_table(raw: Path, name: str, season: int) -> pl.DataFrame:
    """Every slice of one table for one season, stacked; empty when it has no rows.

    Raises:
        IncompleteSeasonError: a season type has rows in some slices only.
        ValueError: a payload does not match its file name.
    """
    table = TABLES[name]
    season_dir = raw / table.endpoint / str(season)
    if season < table.first_season or not season_dir.is_dir():
        return pl.DataFrame()
    out: list[pl.DataFrame] = []
    for season_type in _SEASON_TYPES:
        slices, empty = [], []
        for stem, middle, per_mode in table.stems(season_type):
            path = season_dir / f"{stem}.json"
            frame = read_result_sets(path)
            if not frame.height:
                empty.append(stem)
                continue
            _check_labels(path, season, season_type, middle, per_mode)
            slices.append(_tidy(frame, season, season_type, middle, per_mode))
        if slices and empty:
            raise IncompleteSeasonError(f"{table.endpoint}/{season}: no rows in {empty}")
        out += slices
    return pl.concat(out) if out else pl.DataFrame()


def build(
    seasons: list[int], out: Path, *, raw: Optional[Path] = None
) -> tuple[dict[str, int], list[str]]:
    """Compile every table for ``seasons`` into ``out/nba_stats_shooting/``.

    Returns the rows written per table and the ``{table}_{season}`` names refused
    because their capture is incomplete or mislabelled. Assets are
    ``{table}_{season}.parquet``; a season with no rows writes none.
    """
    raw = raw or raw_root()
    clear_seasons(out, _TAG, seasons)
    written: dict[str, int] = {}
    refused: list[str] = []
    for name in TABLES:
        for season in seasons:
            asset = f"{name}_{season}"
            try:
                frame = compile_table(raw, name, season)
            except ValueError as exc:
                logger.error("raw_refused asset=%s error=%s", asset, exc)
                refused.append(asset)
                continue
            if not frame.height:
                logger.info("raw_empty table=%s season=%s", name, season)
                continue
            write_asset(out, _TAG, asset, frame)
            written[f"{_TAG}/{name}"] = written.get(f"{_TAG}/{name}", 0) + frame.height
            logger.info("raw_write asset=%s rows=%s", asset, frame.height)
    return written, refused


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="nba_data_build.shooting_cli")
    p.add_argument(
        "--seasons",
        type=int,
        nargs="+",
        default=list(range(FIRST_SEASON, LAST_SEASON + 1)),
        help=f"END years to compile (default {FIRST_SEASON}-{LAST_SEASON}, the ones with rows)",
    )
    p.add_argument("--out", default="out")
    p.add_argument("--raw-root", default=None)
    p.add_argument("--repo", default=REPO)
    p.add_argument("--publish", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    return p


def main(argv: Optional[list[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = _parser().parse_args(argv)
    out = Path(args.out)
    written, refused = build(args.seasons, out, raw=Path(args.raw_root) if args.raw_root else None)
    for key, rows in sorted(written.items()):
        print(f"{key}: {rows} rows")
    if refused:
        print(f"WARNING: {len(refused)} asset(s) not written, see raw_refused: {refused}")
    if not written:
        print("nothing built -- no season produced rows; not publishing")
        return 1 if refused else 0
    if args.publish or args.dry_run:
        result = upload_artifacts(
            out / _TAG,
            _TAG,
            args.repo,
            seasons=args.seasons,
            notes=_NOTES,
            dry_run=args.dry_run,
        )
        verb, n = (
            ("would upload", len(result["files"])) if args.dry_run else ("sent", result["uploaded"])
        )
        print(f"publish: {verb} {n} files ({len(result.get('skipped', []))} unchanged) -> {_TAG}")
        if result["failed"]:
            print(f"WARNING: {len(result['failed'])} file(s) failed to publish: {result['failed']}")
            return 1
    return 1 if refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
