"""G League tables: check every staged game against its box score, then publish.

``v3_backfill --league 20`` stages ``nbagl_{schedule,play_by_play,possessions,lineups}_{season}.parquet``
and publishes nothing. This module reads those files and the raw store they came from:

* ``check`` (the default) compares every finished game with its own box score and writes one row per
  game to ``nbagl_checks.csv`` and one per season to ``nbagl_checks_seasons.csv``;
* ``--execute`` does the same, and uploads the seasons that pass, each table in parquet, rds and
  csv.gz, to the ``nbagl_stats_*`` tags of sportsdataverse-data.

What is compared, per game:

=================  ==============================================================================
``score_ok``       the last score of the plays is the final score
``points_ok``      the points of each team's possessions add up to the final score
``lineups_ok``     every counted possession has ten different players
``floor_off_s``    largest difference, over the players, between their seconds on the floor and
                   their box score minutes. Null where time can't be compared: nearly every overtime
                   since 2022-23, and the fourth quarter of 31 cup games that season, has no clock
                   (sportsdataverse-py #2286, #2292). One player of a team whose minutes the box score
                   leaves blank, or who is missing from it, is compared with what the other players
                   leave of the team's own minutes
``untimed_off``    in such a game, the number of players who are on the floor in the part without a clock
                   and shouldn't be, or the reverse. A player belongs there when his box score minutes
                   exceed his seconds on the floor in the timed part. One who came or went in a
                   substitution there may have none left: he was on for a moment, a free throw say.
                   One with more seconds in the timed part than minutes in the box score counts too.
                   Null in every other game, and where the box score has no minutes for that part,
                   which leaves the game unchecked
=================  ==============================================================================

A season passes on :data:`GATES`. The limits are shares of games, because the league's own files
contradict each other in a few; a game that fails is listed by id, never dropped or changed.

Seasons are END years (2010 = 2009-10).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Optional, Union

import polars as pl

from .publish import upload_artifacts
from .scrape.raw_store import raw_path
from .v3_backfill import FAMILIES, read_summary, season_paths
from .v3_formats import derive_formats

LEAGUE = "20"
REPO = "sportsdataverse/sportsdataverse-data"

#: Family -> release tag, named as the NBA's are.
TAGS = {
    "schedule": "nbagl_stats_schedules",
    "play_by_play": "nbagl_stats_pbp",
    "possessions": "nbagl_stats_possessions",
    "lineups": "nbagl_stats_lineups",
}

#: Seconds a player's floor time may differ from the box score, which has whole seconds.
FLOOR_TOLERANCE_S = 2.0

#: Seconds that must be left of a team's minutes before they count as a player's whose own are blank. The team's are
#: in whole minutes, so up to a minute can be left with every player accounted for (25 s in 2042300121).
BLANK_MINUTES_S = 60.0

#: Smallest share of a season's games that must pass each comparison.
GATES = {
    "score_ok": 0.99,
    "points_ok": 0.99,
    "lineups_ok": 0.99,
    "floor_ok": 0.95,
    "untimed_ok": 0.95,
}

#: Largest share of a season's finished games that may go unchecked: not built, no box score, or no minutes in
#: the box score for a part without a clock.
MAX_UNCHECKED = 0.01

_OFF = [f"off_player_{i}" for i in range(1, 6)]
_DEF = [f"def_player_{i}" for i in range(1, 6)]
_COURT = [f"{side}_player_{i}" for side in ("home", "away") for i in range(1, 6)]


def _seconds(minutes: Any) -> Optional[float]:
    """``"43:40"`` -> 2620.0; blank or unreadable -> None."""
    try:
        whole, seconds = str(minutes).split(":")
        return 60.0 * int(whole) + float(seconds)
    except ValueError:
        return None


def box_of(raw_root: Union[str, Path], game_id: str) -> Optional[dict[str, Any]]:
    """The game's final score and player seconds from its captured box score, None when it has none.

    ``unassigned`` holds, per team, the team's own minutes less its players': what a blank entry leaves.
    ``timed`` holds the players whose minutes can be read, ``0:00`` included.
    """
    try:
        payload = json.loads(raw_path(raw_root, "boxv3", game_id).read_text(encoding="utf-8"))
        box = payload["boxScoreTraditional"]
        points, seconds, names, unassigned = {}, {}, {}, {}
        timed = set()
        for side in ("homeTeam", "awayTeam"):
            team = box[side]
            points[int(team["teamId"])] = int(team["statistics"]["points"])
            left = _seconds(team["statistics"].get("minutes"))
            for player in team["players"]:
                played = _seconds(player["statistics"].get("minutes"))
                if played is not None:
                    timed.add(int(player["personId"]))
                if played:
                    seconds[int(player["personId"])] = played
                    names[int(player["personId"])] = (player.get("familyName") or "").lower()
                    left = None if left is None else left - played
            unassigned[int(team["teamId"])] = left or 0.0
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        return None
    home = int(box["homeTeam"]["teamId"])
    if len(points) != 2:
        return None
    return {
        "points": points,
        "seconds": seconds,
        "names": names,
        "home": home,
        "unassigned": unassigned,
        "timed": timed,
    }


def fill_blank_minutes(box: dict[str, Any], lineups: pl.DataFrame) -> dict[int, float]:
    """The box score's player seconds, with a team's one blank player given what is left of the team's minutes.

    The league leaves one player's minutes blank in 62 games of 2012-13 and 2014-15, and the team's total still
    counts them. Nothing is filled for a team with two such players, or whose minutes are all accounted for, so
    a player who is wrongly on the floor still shows.
    """
    seconds = dict(box["seconds"])
    for side in ("home", "away"):
        team = next(t for t in box["points"] if (t == box["home"]) == (side == "home"))
        seats = lineups.select(f"{side}_player_{i}" for i in range(1, 6))
        on = {p for column in seats.iter_columns() for p in column.drop_nulls().to_list()}
        blank = on - box["timed"]
        if len(blank) == 1 and box["unassigned"][team] > BLANK_MINUTES_S:
            seconds[blank.pop()] = box["unassigned"][team]
    return seconds


def floor_seconds(pbp: pl.DataFrame, lineups: pl.DataFrame) -> dict[int, float]:
    """Seconds each player was on the floor: the time from one play to the next goes to the later play's ten.

    A period without a clock adds nothing.
    """
    plays = (
        pbp.select("order_index", "period", "seconds_remaining")
        .join(lineups.select("order_index", *_COURT), on="order_index", how="inner")
        .sort("order_index")
        .with_columns(
            gone=pl.col("seconds_remaining").shift(1).over("period") - pl.col("seconds_remaining")
        )
    )
    long = (
        plays.select("gone", *_COURT)
        .unpivot(index="gone", on=_COURT, variable_name="slot", value_name="player")
        .drop_nulls(["gone", "player"])
        .group_by("player")
        .agg(pl.col("gone").sum())
    )
    return {int(p): float(s) for p, s in long.iter_rows()}


def untimed_players(pbp: pl.DataFrame, lineups: pl.DataFrame) -> set[int]:
    """The players on the floor in a period without a clock; none when every play has a time.

    The row of a substitution can hold the five before it or after it, so it is left out.
    """
    plays = pbp.filter(
        pl.col("seconds_remaining").is_null(), pl.col("event_type") != "substitution"
    ).select("order_index")
    seats = lineups.join(plays, on="order_index", how="semi").select(_COURT)
    return {p for column in seats.iter_columns() for p in column.drop_nulls().to_list()}


def substituted(box: dict[str, Any], pbp: pl.DataFrame) -> set[int]:
    """The players a substitution of a period without a clock takes off, or names as coming on."""
    subs = pbp.filter(pl.col("seconds_remaining").is_null(), pl.col("event_type") == "substitution")
    coming = {
        m.group(1).lower()
        for text in subs["description"].drop_nulls()
        if (m := re.match(r"SUB:\s*(?:\S\.\s+)?(.+?)\s+FOR\s", text))
    }
    named = {p for p, name in box["names"].items() if name in coming}
    return named | set(subs["person_id"].drop_nulls().to_list())


def check_game(
    box: dict[str, Any], pbp: pl.DataFrame, poss: pl.DataFrame, lineups: pl.DataFrame
) -> dict[str, Any]:
    """One game's comparisons (see the module docstring)."""
    home = box["home"]
    away = next(t for t in box["points"] if t != home)
    last = pbp.sort("order_index").select(
        pl.col("score_home").cast(pl.Int64, strict=False).drop_nulls().max().alias("home"),
        pl.col("score_away").cast(pl.Int64, strict=False).drop_nulls().max().alias("away"),
    )
    totals = dict(poss.group_by("offense_team_id").agg(pl.col("points").sum()).iter_rows())
    counted = poss.filter(pl.col("count_as_possession") == True)  # noqa: E712
    ten = counted.select(pl.concat_list(*_OFF, *_DEF).list.drop_nulls().list.n_unique())
    floor, off, untimed_off = floor_seconds(pbp, lineups), None, None
    seconds = fill_blank_minutes(box, lineups)
    left = {p: seconds.get(p, 0.0) - floor.get(p, 0.0) for p in set(floor) | set(seconds)}
    if box["seconds"] and pbp["seconds_remaining"].null_count():
        still_owed = {p for p, owed in left.items() if owed > FLOOR_TOLERANCE_S}
        too_long = {p for p, owed in left.items() if owed < -FLOOR_TOLERANCE_S}
        on = untimed_players(pbp, lineups)
        if still_owed:
            idle = on - still_owed - substituted(box, pbp)
            untimed_off = len((still_owed - on) | idle | too_long)
    elif box["seconds"]:
        off = max(abs(owed) for owed in left.values())
    return {
        "periods": pbp["period"].max(),
        "score_ok": (last["home"].item(), last["away"].item())
        == (box["points"][home], box["points"][away]),
        "points_ok": all(totals.get(t, 0) == p for t, p in box["points"].items()),
        "lineups_ok": counted.height > 0 and bool((ten.to_series() == 10).all()),
        "floor_off_s": off,
        "untimed_off": untimed_off,
        "short_box": bool(box["seconds"])
        and pbp["seconds_remaining"].null_count() > 0
        and untimed_off is None,
        "lineup_source": poss["lineup_source"].first(),
    }


_CHECK_SCHEMA: dict[str, Any] = {
    "game_id": pl.Utf8,
    "season": pl.Int64,
    "season_type": pl.Utf8,
    "status": pl.Utf8,
    "periods": pl.Int64,
    "score_ok": pl.Boolean,
    "points_ok": pl.Boolean,
    "lineups_ok": pl.Boolean,
    "floor_off_s": pl.Float64,
    "untimed_off": pl.Int64,
    "short_box": pl.Boolean,
    "lineup_source": pl.Utf8,
}


def check_season(
    raw_root: Union[str, Path], staging: Union[str, Path], season: int
) -> pl.DataFrame:
    """One row per finished game of the season: its comparisons, or why it has none."""
    paths = season_paths(staging, season, LEAGUE)
    schedule = pl.read_parquet(paths["schedule"]).filter(pl.col("home_pts").is_not_null())
    frames = {f: pl.read_parquet(paths[f]) for f in FAMILIES if f != "schedule"}
    games = {
        f: {k[0]: g for k, g in df.partition_by("game_id", as_dict=True).items()}
        for f, df in frames.items()
    }
    rows = []
    for game_id, season_type in schedule.select("game_id", "season_type").iter_rows():
        row: dict[str, Any] = {"game_id": game_id, "season": season, "season_type": season_type}
        parts = [games[f].get(game_id) for f in ("play_by_play", "possessions", "lineups")]
        box = box_of(raw_root, game_id)
        if any(p is None for p in parts):
            row["status"] = "not built"
        elif box is None:
            row["status"] = "no box score"
        else:
            row |= {"status": "checked", **check_game(box, *parts)}
        rows.append({c: row.get(c) for c in _CHECK_SCHEMA})
    return pl.DataFrame(rows, schema=_CHECK_SCHEMA)


def summarize(checks: pl.DataFrame) -> pl.DataFrame:
    """Shares per season, and ``passes``: every gate met, and nearly every finished game checked."""
    checked = pl.col("status") == "checked"
    timed = checked & pl.col("floor_off_s").is_not_null()
    untimed = checked & pl.col("untimed_off").is_not_null()
    out = checks.group_by("season").agg(
        games=pl.len(),
        checked=checked.sum(),
        not_built=(pl.col("status") == "not built").sum(),
        no_box=(pl.col("status") == "no box score").sum(),
        short_box=(pl.col("short_box") == True).sum(),  # noqa: E712
        overtime=(pl.col("periods") > 4).sum(),
        score_ok=pl.col("score_ok").filter(checked).mean(),
        points_ok=pl.col("points_ok").filter(checked).mean(),
        lineups_ok=pl.col("lineups_ok").filter(checked).mean(),
        floor_games=timed.sum(),
        floor_ok=(pl.col("floor_off_s") <= FLOOR_TOLERANCE_S).filter(timed).mean(),
        floor_worst_s=pl.col("floor_off_s").filter(timed).max(),
        untimed_games=untimed.sum(),
        untimed_ok=(pl.col("untimed_off") == 0).filter(untimed).mean(),
    )
    # most seasons have no game without a clock: nothing to fail
    met = [
        pl.col(c).fill_null(0.0) >= limit
        if c != "untimed_ok"
        else (pl.col("untimed_games") == 0) | (pl.col(c) >= limit)
        for c, limit in GATES.items()
    ]
    unchecked = pl.col("not_built") + pl.col("no_box") + pl.col("short_box")
    return out.with_columns(
        passes=pl.all_horizontal(*met) & (unchecked <= MAX_UNCHECKED * pl.col("games"))
    ).sort("season")


def publish(staging: Union[str, Path], seasons: list[int], *, dry_run: bool) -> int:
    """Upload the four tables of *seasons* in three formats; the number of files that failed."""
    out_dir = Path(staging) / "_release_build"
    failed = 0
    for family, tag in TAGS.items():
        folder = out_dir / tag
        folder.mkdir(parents=True, exist_ok=True)
        for season in seasons:
            source = season_paths(staging, season, LEAGUE)[family]
            copy = folder / source.name
            copy.write_bytes(source.read_bytes())
            derive_formats(copy, folder, dataset=f"NBA G League {family} from NBA.com", force=True)
        result = upload_artifacts(
            folder,
            tag,
            REPO,
            seasons=seasons,
            exts=("parquet", "rds", "csv.gz"),
            notes=f"NBA G League {family.replace('_', '-')} from NBA.com, one file per season (END year).",
            dry_run=dry_run,
        )
        failed += len(result["failed"])  # type: ignore[arg-type]
        print(f"{tag}: {len(result['files'])} file(s)" + (" (dry run)" if dry_run else ""))  # type: ignore[arg-type]
    return failed


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("-s", "--start-season", type=int, default=2010, help="first END-year season")
    ap.add_argument("-e", "--end-season", type=int, default=2026, help="last END-year season")
    ap.add_argument("--raw-root", required=True, help="hoopR-nba-stats-raw checkout")
    ap.add_argument("--staging", required=True, help="staging directory of v3_backfill")
    ap.add_argument("--execute", action="store_true", help="upload the seasons that pass")
    args = ap.parse_args(argv)

    parts = []
    for season in range(args.start_season, args.end_season + 1):
        if read_summary(args.staging, season, LEAGUE) is None:
            print(f"season {season}: not staged")
            continue
        parts.append(check_season(args.raw_root, args.staging, season))
    if not parts:
        print("nothing staged")
        return 2
    checks = pl.concat(parts)
    seasons = summarize(checks)
    checks.write_csv(Path(args.staging) / "nbagl_checks.csv")
    seasons.write_csv(Path(args.staging) / "nbagl_checks_seasons.csv")
    with pl.Config(tbl_rows=-1, tbl_cols=-1, tbl_width_chars=200):
        print(seasons)

    good = seasons.filter(pl.col("passes") == True)["season"].to_list()  # noqa: E712
    held = [s for s in seasons["season"].to_list() if s not in good]
    if held:
        print(f"held back, a check failed: {held}")
    if not args.execute:
        print(f"would publish: {good} (--execute uploads them)")
        return 1 if held else 0
    failed = publish(args.staging, good, dry_run=False) if good else 0
    return 1 if failed or held else 0


if __name__ == "__main__":
    sys.exit(main())
