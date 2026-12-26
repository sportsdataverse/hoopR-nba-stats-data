"""Stage 14: NBA stints, lineup units and on/off per game, each on its own release tag.

``game-stints`` builds three tables per season END year with sdv-py's own functions, from the
published play-by-play, lineups, possessions and schedule (no stats.nba.com call):

* ``nba_game_stints_{season}``: one row per player stint (in and out clock, possessions, points
  while on the floor and the player's own box counts);
* ``nba_game_units_{season}``: one row per game and group of two to five teammates;
* ``nba_game_on_off_{season}``: one row per game and player, team numbers with the player on and off.

They are the tables sdv-db builds as ``game_stints`` / ``game_units`` / ``game_on_off``. Preseason
games are included, as there.

Every season is built and checked before anything is uploaded; one that fails a check raises and
nothing is uploaded, for any season. Checks (:func:`check_season`; limits measured 2026-12-25 on
1997-2027, and a limit is never raised to make a build pass):

* the key columns hold no null and no duplicate, and a stint row holds no null at all;
* every finished game with play-by-play is in all three tables, and no other game is, except an
  All-Star weekend game the schedule has no score for (listed on the card);
* no stint is negative, and no team has more seconds in a period than its five players can play. An
  All-Star weekend game played without a game clock (first to a target score) has no stint times: it is
  left out of all three tables and listed on the card. Any other game without a clock fails;
* a finished game without play-by-play is listed on the card. Preseason and All-Star games are
  often missing at the source; any other type fails once the game is ``PENDING_DAYS`` old, unless it
  is in ``KNOWN_NO_PBP``;
* team totals add up to the official final score, within ``LIMITS`` (``FEW`` rows always pass, so one odd
  game does not stop the first week of a season). Before 2015-16 a substitute the
  play-by-play does not name leaves an empty slot, so points on the floor fall short more often.
  Games that disagree are listed on the card.

``--publish`` uploads; ``--dry-run`` (which wins) builds, checks and lists the uploads. Twin of
wehoop-wnba-stats-data's ``wnba_model_publish/game_stints.py``: change both together.
"""

from __future__ import annotations

import datetime as dt
import json
from importlib.metadata import distribution
from pathlib import Path
from typing import Any, Optional

import polars as pl
from nba_data_build.publish import upload_artifacts
from nba_data_build.reshape.io import RDS_CLASS
from sportsdataverse._rds import write_rds

LEAGUE_ID = "00"
FIRST_SEASON = 1997
PRODUCER = "hoopR-nba-stats-data/python/nba_model_publish game-stints"

_KEY = ("season", "game_id", "team_id")
#: Release tag (also the file prefix) -> its key columns.
TABLES: dict[str, tuple[str, ...]] = {
    "nba_game_stints": (*_KEY, "player_id", "stint_number"),
    "nba_game_units": (*_KEY, "n_players", "lineup_id"),
    "nba_game_on_off": (*_KEY, "player_id"),
}
STINTS, UNITS, ON_OFF = TABLES
#: csv is left out for the units: about 600,000 rows by 64 columns a season.
EXTS = {
    STINTS: ("parquet", "rds", "csv"),
    UNITS: ("parquet", "rds"),
    ON_OFF: ("parquet", "rds", "csv"),
}

NOTES = {
    STINTS: "NBA player stints per game: time in and out, possessions, team points while on the floor and the "
    "player's own box counts (sportsdataverse game_stints). ",
    UNITS: "NBA lineup units per game: every group of two to five teammates that shared the floor, with ratings, "
    "four factors and shot profile (sportsdataverse game_units). ",
    ON_OFF: "NBA on/off per game: team numbers with each player on and off the floor (sportsdataverse game_on_off). ",
}
_NOTES_TAIL = f"One file per season END year, preseason included, plus a card with each season's checks. Built by {PRODUCER}."

#: Season types whose games often have no play-by-play at the source.
NO_PBP_TYPES = ("preseason", "all-star")
#: Finished games whose capture is empty at the source: listed on the card, never waited for. Add one only
#: after it was captured again and came back empty.
KNOWN_NO_PBP: frozenset[str] = frozenset()
#: Days a finished game may wait for its play-by-play before the build fails.
PENDING_DAYS = 3
#: First season END year of an era -> largest share of rows that may disagree with the official final
#: score: own_points (sum of the players' own points), floor_points (team points over the five on the
#: floor), unit_totals (sdv-py's nba_lineup_totals_check) per team-game, on_off per game.
#: Observed maxima, 1997-2015: .0101 (2014), .0498 (2014), .0821 (2014), .0024 (1997);
#: 2016-2027: .0055 (2027), .0014 (2025), .0022 (2018), 0.
LIMITS: dict[int, dict[str, float]] = {
    1997: {"own_points": 0.012, "floor_points": 0.055, "unit_totals": 0.09, "on_off": 0.004},
    2016: {"own_points": 0.007, "floor_points": 0.003, "unit_totals": 0.004, "on_off": 0.001},
}
#: Early in a season one odd game is already over a share, so this many rows never fail a check.
FEW = 2


def _today() -> dt.date:
    return dt.datetime.now(dt.timezone.utc).date()


def load_inputs(season: int) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """The published ``(play-by-play, lineups, possessions, schedule)`` of one season END year."""
    from sportsdataverse.nba.nba_game_impact import _load_releases

    return _load_releases(season, LEAGUE_ID)


def unplayed_periods(pbp: pl.DataFrame) -> pl.DataFrame:
    """``game_id``, ``period`` of the periods with rows but no player in them.

    The feed can hold a blank period 0, or start a period nobody played (0021500916's overtime).
    """
    return (
        pbp.group_by("game_id", "period")
        .agg((pl.col("person_id") > 0).any().alias("played"))
        .filter(pl.col("played") == False)
        .select("game_id", "period")
        .sort("game_id", "period")
    )


def untimed_games(pbp: pl.DataFrame, schedule: pl.DataFrame) -> list[str]:
    """All-Star weekend games with no game clock; ``ValueError`` when any other game has none.

    Their clock stays at 0:00 or 1:00, or counts down from 99:00. A real one reads more than an
    overtime's 5:00 at some point, and at most the 20:00 of a half. An All-Star Game played to a
    target score has a clock until its last period, where every play is at 0:00.
    """
    top = pbp.group_by("game_id").agg(pl.col("seconds_remaining").max().alias("top"))
    untimed = set(top.filter(~pl.col("top").is_between(301, 1200).fill_null(False))["game_id"])
    stopped = (
        pbp.filter(pl.col("person_id") > 0)
        .group_by("game_id", "period")
        .agg(pl.col("seconds_remaining").max().alias("top"))
        .filter((pl.col("top") > 0).fill_null(False) == False)
    )
    untimed |= set(stopped["game_id"])
    if odd := sorted(
        untimed - set(schedule.filter(pl.col("season_type") == "all-star")["game_id"])
    ):
        raise ValueError(f"games without a game clock: {odd[:5]} ({len(odd)})")
    return sorted(untimed)


def build_season(
    pbp: pl.DataFrame, lineups: pl.DataFrame, possessions: pl.DataFrame, schedule: pl.DataFrame
) -> tuple[dict[str, pl.DataFrame], pl.DataFrame]:
    """``({tag: table}, unit_totals)``; ``unit_totals`` lists team-games whose units miss the final score."""
    from sportsdataverse._common.game_stints import game_on_off, game_stints, game_units
    from sportsdataverse.nba.nba_game_impact import nba_impact_rows, nba_lineup_totals_check
    from sportsdataverse.nba.nba_game_stints import nba_box_events, nba_stint_rows
    from sportsdataverse.nba.nba_lineup_seasons import nba_lineup_count_rows

    ids = pl.Int64()
    inputs = (pbp, lineups, possessions, schedule)
    rows = nba_impact_rows(*inputs, league_id=LEAGUE_ID)
    tables = {
        STINTS: game_stints(
            nba_stint_rows(*inputs, league_id=LEAGUE_ID),
            player_dtype=ids,
            events=nba_box_events(pbp, schedule),
        ),
        UNITS: game_units(
            rows, nba_lineup_count_rows(possessions, schedule, pbp=pbp), player_dtype=ids
        ),
        ON_OFF: game_on_off(rows, player_dtype=ids),
    }
    # one row order, so an unchanged season gives an identical file and is not uploaded again
    return {t: f.sort(TABLES[t]) for t, f in tables.items()}, nba_lineup_totals_check(
        rows, schedule
    )


def check_season(
    season: int,
    tables: dict[str, pl.DataFrame],
    unit_totals: pl.DataFrame,
    pbp: pl.DataFrame,
    schedule: pl.DataFrame,
) -> dict[str, Any]:
    """The season's card row; raises ``ValueError`` naming every check that failed."""
    problems: list[str] = []
    for tag, keys in TABLES.items():
        frame = tables[tag]
        nulls = (
            frame.select(frame.columns if tag == STINTS else list(keys))
            .null_count()
            .row(0, named=True)
        )
        if any(nulls.values()):
            problems.append(f"{tag} has nulls: {[c for c, n in nulls.items() if n]}")
        if dup := frame.height - frame.n_unique(list(keys)):
            problems.append(f"{tag} has {dup} duplicate keys")
        if frame["season"].unique().to_list() != [season]:
            problems.append(f"{tag} holds seasons {sorted(frame['season'].unique().to_list())}")

    done = schedule.filter((pl.col("home_pts") > 0) & (pl.col("away_pts") > 0))
    with_pbp = done.join(pbp.select("game_id").unique(), on="game_id", how="semi")
    expected = set(with_pbp["game_id"])
    # a rookie or celebrity game the schedule has no score for: kept, and listed on the card
    unscored = set(schedule.filter(pl.col("season_type") == "all-star")["game_id"]) - set(
        done["game_id"]
    )
    if not expected:
        problems.append("no finished game with play-by-play")
    for tag, frame in tables.items():
        games = set(frame["game_id"])
        if missing := sorted(expected - games):
            problems.append(f"{tag} misses {len(missing)} games with play-by-play: {missing[:5]}")
        if extra := sorted(games - expected - unscored):
            problems.append(
                f"{tag} has {len(extra)} games that are not finished games: {extra[:5]}"
            )

    played = pbp.filter(pl.col("person_id") > 0).select("game_id", "period").unique()
    ghost = tables[STINTS].join(played, on=["game_id", "period"], how="anti")
    if ghost.height:
        problems.append(
            f"{STINTS} has stints in a period nobody played: {sorted(set(ghost['game_id']))[:5]}"
        )
    if short := tables[STINTS].filter(pl.col("seconds") < 0).height:
        problems.append(f"{STINTS} has {short} stints with negative seconds")
    clock = pbp.group_by("game_id").agg(
        ((pl.col("seconds_remaining").max() / 60).ceil() * 60).alias("length")
    )
    # two halves or four quarters, then overtimes of 5 minutes
    regulation = pl.when(pl.col("length") > 12 * 60).then(2).otherwise(4)
    timed = (
        tables[STINTS]
        .join(clock, on="game_id")
        .with_columns(
            pl.when(pl.col("period") > regulation)
            .then(pl.min_horizontal("length", pl.lit(300.0)))
            .otherwise("length")
            .alias("most")
        )
    )
    on_floor = timed.group_by("game_id", "team_id", "period", "most").agg(pl.col("seconds").sum())
    long = pl.concat(
        [
            timed.filter(pl.col("seconds") > pl.col("most") + 0.5)["game_id"],
            on_floor.filter(pl.col("seconds") > 5 * pl.col("most") + 0.5)["game_id"],
        ]
    )
    if long.len():
        problems.append(
            f"{STINTS} has more seconds in a period than its clock: {sorted(set(long))[:5]}"
        )

    no_pbp = done.join(with_pbp, on="game_id", how="anti").sort("game_id")
    late = no_pbp.filter(
        ~pl.col("season_type").is_in(NO_PBP_TYPES)
        & ~pl.col("game_id").is_in(sorted(KNOWN_NO_PBP))
        & (pl.col("game_date").str.to_date("%Y-%m-%d") < _today() - dt.timedelta(days=PENDING_DAYS))
    )["game_id"].to_list()
    if late:
        problems.append(
            f"finished games without play-by-play, capture them again: {late[:5]} ({len(late)})"
        )

    finals = pl.concat(
        with_pbp.select(
            "game_id",
            team_id=pl.col(f"{side}_team_id").cast(pl.Int64),
            final=pl.col(f"{side}_pts").cast(pl.Int64),
        )
        for side in ("home", "away")
    )
    stints = (
        tables[STINTS].group_by("game_id", "team_id").agg(pl.col("points", "pts").sum())
    ).join(finals, on=["game_id", "team_id"])
    on_off = tables[ON_OFF].join(finals, on=["game_id", "team_id"])
    off = {
        "own_points": stints.filter(pl.col("points") != pl.col("final")),
        "floor_points": stints.filter(pl.col("pts") != 5 * pl.col("final")),
        "unit_totals": unit_totals,
        "on_off": on_off.filter(pl.col("pts_on") + pl.col("pts_off") != pl.col("final")),
    }
    limits = LIMITS[max(y for y in LIMITS if y <= season)]
    disagree: dict[str, dict[str, Any]] = {}
    for name, frame in off.items():
        per_game = name == "on_off"
        n = frame["game_id"].n_unique() if per_game else frame.height
        of = max(len(expected) if per_game else finals.height, 1)
        disagree[name] = {"n": n, "of": of, "games": sorted(set(frame["game_id"]))}
        if n > FEW and n / of > limits[name]:
            problems.append(
                f"{name}: {n} of {of} disagree with the final score (limit {limits[name]:.1%})"
            )
    if problems:
        raise ValueError(f"{season}: " + "; ".join(problems))
    return {
        "season": season,
        "games": len(expected),
        "rows": {tag: frame.height for tag, frame in tables.items()},
        "no_play_by_play": dict(
            no_pbp.group_by("season_type").agg("game_id").sort("season_type").iter_rows()
        ),
        "no_final_score": sorted(unscored & set(tables[STINTS]["game_id"])),
        "disagree_with_final_score": disagree,
    }


def write_season(season: int, tables: dict[str, pl.DataFrame], out: Path) -> None:
    """``{out}/{tag}/{tag}_{season}.*``, one directory per tag because the uploader takes a directory."""
    for tag, frame in tables.items():
        path = out / tag / f"{tag}_{season}.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.write_parquet(path)
        if "csv" in EXTS[tag]:
            frame.write_csv(path.with_suffix(".csv"))
        write_rds(frame, path.with_suffix(".rds"), cls=list(RDS_CLASS))


def _sdv_py() -> dict[str, Optional[str]]:
    dist = distribution("sportsdataverse")
    url = json.loads(dist.read_text("direct_url.json") or "{}")
    return {
        "sdv_py_version": dist.version,
        "sdv_py_commit": url.get("vcs_info", {}).get("commit_id"),
    }


def write_card(tag: str, built: list[dict[str, Any]], out: Path) -> Path:
    path = out / tag / f"{tag}_card.json"
    card = {
        "dataset": tag,
        "producer": PRODUCER,
        "key": list(TABLES[tag]),
        "inputs": "published play-by-play, lineups, possessions and schedule releases",
        "limits": {str(y): v for y, v in LIMITS.items()},
        "seasons": built,
    }
    path.write_text(json.dumps(card, indent=2), encoding="utf-8")
    return path


def run(args: Any) -> int:
    """CLI body of ``nba_model_publish game-stints``."""
    from .builders import published_model_card
    from .value_stages import merge_card

    if min(args.seasons) < FIRST_SEASON:
        raise SystemExit(f"game-stints: seasons start at {FIRST_SEASON}, got {min(args.seasons)}")
    out = Path(args.out)
    if out.is_dir() and any(out.iterdir()):
        raise SystemExit(f"game-stints: {out} is not empty")
    built = []
    for season in args.seasons:
        inputs = load_inputs(season)
        unplayed = unplayed_periods(inputs[0])
        inputs = (inputs[0].join(unplayed, on=["game_id", "period"], how="anti"), *inputs[1:])
        untimed = untimed_games(inputs[0], inputs[3])
        inputs = tuple(f.filter(~pl.col("game_id").is_in(untimed)) for f in inputs)
        tables, unit_totals = build_season(*inputs)
        row = check_season(season, tables, unit_totals, inputs[0], inputs[3])
        write_season(season, tables, out)
        built.append(
            {
                **row,
                "no_game_clock": untimed,
                "periods_not_played": [f"{g} period {p}" for g, p in unplayed.rows()],
                **_sdv_py(),
                "built_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            }
        )
        off = {k: v["n"] for k, v in row["disagree_with_final_score"].items()}
        print(
            f"{season}: games={row['games']} rows={list(row['rows'].values())} off the final score={off}",
            flush=True,
        )
    cards = {tag: write_card(tag, built, out) for tag in TABLES}
    if not (args.publish or args.dry_run):
        print(f"publish: skipped seasons={len(built)} -> {out} (pass --publish or --dry-run)")
        return 0
    rc = 0
    for tag, card in cards.items():
        common = {"notes": NOTES[tag] + _NOTES_TAIL, "dry_run": args.dry_run}
        if not args.dry_run:  # keep the release card's other seasons
            merge_card(card, published_model_card(args.repo, tag, card.name))
        res = upload_artifacts(
            out / tag, tag, args.repo, seasons=args.seasons, exts=EXTS[tag], **common
        )
        files, failed = list(res["files"]), list(res["failed"])
        if failed:  # the card describes the seasons on the release
            print(f"publish: {len(failed)} uploads failed; {card.name} not uploaded")
        else:
            res = upload_artifacts(out / tag, tag, args.repo, pattern=card.name, **common)
            files, failed = files + list(res["files"]), list(res["failed"])
        rc = rc or int(bool(failed))
        verb = "would upload" if args.dry_run else "sent"
        print(f"publish: {verb} {len(files)} files ({len(failed)} failed) -> {args.repo}:{tag}")
    return rc
