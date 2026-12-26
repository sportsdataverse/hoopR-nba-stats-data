"""Stage 17: how each NBA team and coach uses timeouts, by season (from the published releases).

``timeout-habits`` writes two tables, one row per season and team and one per season, team and coach:
how many timeouts, how early the first one comes, how often a run against the team gets one and after how
large a run, and from 2017-18 how many are left with three minutes to go. Regular season, first four
quarters, 1996-97 to the last finished season. Seasons are END years.

The numbers describe habits, not results. A study of 2024 to 2026 (ACC-2026-0538) found no sign that a
timeout stops a run once the same moments without one are compared, and points on the play after a timeout
did not repeat from one half of a team's games to the other, so neither is here and nothing is ranked.

What counts as a timeout: a full or 20-second timeout charged to a team. The play-by-play's two
``timeouts_remaining_*`` columns hold the number USED so far, and a team's rows are checked against them. The
charged team is in ``person_id``. Officials' and TV timeouts name no team. A timeout called for a coach's
challenge is a ``Regular`` row with the replay ruling at the same clock when it was charged, and a
``Coach Challenge`` row when it was not: charged ones count as used, and stay out of the habit columns.

Inputs are the ``nba_stats_pbp``, ``nba_stats_possessions`` and ``nba_stats_schedules`` releases and
``data/nba_head_coach_runs.csv``; no stats.nba.com call. Every check runs before anything is uploaded
(:func:`check`).
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import polars as pl
from nba_data_build.reshape.io import RDS_CLASS
from sportsdataverse._rds import write_rds

from .best_stretches import publish
from .refit_check import last_finished_season
from .release_inputs import fetch

TAG = "nba_timeout_habits"
TEAM = "nba_timeout_habits_team"
COACH = "nba_timeout_habits_coach"
FIRST_SEASON = 1997
COACH_RUNS = Path(__file__).parent / "data" / "nba_head_coach_runs.csv"

#: A run is the net points over this many possessions, both teams' together ...
RUN_POSSESSIONS = 6
#: ... and a team is on the wrong end of one from this many points.
RUN_POINTS = 5
#: The fourth quarter's last two minutes are left out of the run columns: timeouts there manage the clock.
LATE_SECONDS = 120
#: Mandatory timeouts start at the first stoppage under 7:00, so an earlier one is always the coach's choice.
EARLY_SECONDS = 420
#: Seven timeouts a game, at most two of them after 3:00 of the fourth quarter, since 2017-18.
SEVEN_TIMEOUTS = 2018
ALLOWED = 7
CLOSING_SECONDS = 180

#: 1996-97 to 2001-02, Charlotte's timeouts carry the id New Orleans uses now.
_MOVED = {1610612740: 1610612766}
_LAST_MOVED = 2002

#: Checks. Team games whose charged rows equal the feed's own count (observed 99.84% in 2018, where that count
#: stays at 0 through two games, and over 99.9% in every other season), and team games left out because the feed
#: names no timeout for that team (observed 6 of 2,378 at most, 1997).
MIN_COUNT_MATCH = 0.998
MAX_UNRECORDED = 0.005

_CLOCK = ["game_id", "period", "seconds_remaining"]
_PBP = [*_CLOCK, "order_index", "person_id", "action_type", "sub_type", "is_timeout"]
_USED = ["timeouts_remaining_full", "timeouts_remaining_short"]
_CHARGED = (pl.col("is_timeout") == True) & pl.col("sub_type").is_in(["Regular", "Short"])
_POSS = [
    "game_id",
    "period",
    "possession_number",
    "offense_team_id",
    "end_order_index",
    "start_seconds_remaining",
    "points",
]
_NOTES = (
    "How each NBA team and coach uses timeouts, by season: how many, how early the first one comes, how often "
    "a run against the team gets one and after how large a run, and from 2017-18 how many are left with three "
    "minutes to go. Regular season, first four quarters, 1996-97 on; seasons are END years. Two tables: one row "
    "per season and team, one per season, team and coach.\n\n"
    "These are habits, not grades. We found no sign that timeouts stop runs, and points right after a timeout "
    "do not repeat, so neither is included. Mandatory timeouts are charged to a team and can't be told apart, "
    "except that one before 7:00 of the first quarter never is. The league changed the number and length of "
    "timeouts in 2017-18, so compare seasons on one side of it. A share over a few games says little: read "
    "`games` first. Timeouts called for a coach's challenge count as used and are left out of the rest. Before "
    "2017-18 the play-by-play names no team for up to 2.5% of a season's charged timeouts; those are not counted, "
    "and a team's game with none on record is left out.\n\n"
    "Coach names and dates come from Wikipedia, and the coach table is shared under CC BY-SA 4.0 "
    "(https://creativecommons.org/licenses/by-sa/4.0/). A coach keeps the games a stand-in ran.\n\n"
    "Built by hoopR-nba-stats-data/python/nba_model_publish timeout-habits."
)


def _regulation() -> pl.Expr:
    return (pl.col("game_id").str.slice(2, 1) == "2") & (pl.col("period") <= 4)


def season_games(schedule: pl.DataFrame) -> pl.DataFrame:
    """One row per team and finished regular-season game."""
    played = schedule.filter(
        pl.col("season_type") == "regular-season", pl.col("home_wl").is_not_null()
    )
    return pl.concat(
        played.select(
            "season",
            "game_id",
            game_date=pl.col("game_date").str.to_date(),
            team_id=pl.col(f"{side}_team_id"),
            team_abbreviation=pl.col(f"{side}_team_abbreviation"),
        )
        for side in ("home", "away")
    )


def charged_timeouts(pbp: pl.DataFrame, games: pl.DataFrame) -> pl.DataFrame:
    """Every timeout charged to a team in regulation, with ``used`` (the feed's count) and ``challenge``."""
    pbp = pbp.filter(_regulation())
    team = pl.col("person_id")
    if games["season"].max() <= _LAST_MOVED:
        team = team.replace(_MOVED)
    out = (
        pbp.filter(_CHARGED)
        .select(
            *_CLOCK,
            "order_index",
            team_id=team,
            used=pl.sum_horizontal(pl.col(_USED).fill_null(0)).cast(pl.Int64),
        )
        # a row with no team is an official's timeout, and one with a player's id is not a team's either
        .join(games.select("game_id", "team_id"), on=["game_id", "team_id"], how="semi")
        .sort("game_id", "order_index")
        # a repeated row has the clock and the count of the one before it. The count alone is not enough: it
        # stays at 0 through two games of 2017-18
        .unique([*_CLOCK, "team_id", "used"], keep="first", maintain_order=True)
    )
    rulings = pbp.filter(
        pl.col("action_type") == "Instant Replay",
        pl.col("sub_type").str.starts_with("Coach Challenge"),
    ).select(*_CLOCK, "order_index")
    # the ruling follows its timeout at the same clock
    challenged = (
        rulings.sort("order_index")
        .join_asof(
            out.select(*_CLOCK, "order_index", timeout="order_index").sort("order_index"),
            on="order_index",
            by=_CLOCK,
            strategy="backward",
            check_sortedness=False,
        )
        .drop_nulls("timeout")
        .select("game_id", order_index="timeout", challenge=True)
        .unique()
    )
    return out.join(challenged, on=["game_id", "order_index"], how="left").with_columns(
        pl.col("challenge").fill_null(False)
    )


def possession_starts(possessions: pl.DataFrame, timeouts: pl.DataFrame) -> pl.DataFrame:
    """Every possession with six before it in its quarter: the run against the team with the ball, and
    whether that team called a timeout before the possession ended."""
    quarter = ["game_id", "period"]
    first = pl.col("offense_team_id").min().over("game_id")
    p = (
        possessions.filter(_regulation())
        .sort(*quarter, "possession_number")
        .with_columns(sign=pl.when(pl.col("offense_team_id") == first).then(1).otherwise(-1))
        .with_columns(net=pl.col("points") * pl.col("sign"))
        .with_columns(before=pl.col("net").cum_sum().over(quarter) - pl.col("net"))
        .with_columns(
            run_against=-pl.col("sign")
            * (pl.col("before") - pl.col("before").shift(RUN_POSSESSIONS).over(quarter))
        )
    )
    called = (
        timeouts.filter(pl.col("challenge") == False)
        .sort("order_index")
        .join_asof(
            p.select(*quarter, "possession_number", "end_order_index").sort("end_order_index"),
            left_on="order_index",
            right_on="end_order_index",
            by=quarter,
            strategy="forward",
            check_sortedness=False,
        )
        .select(*quarter, "possession_number", offense_team_id="team_id", timeout=True)
        .unique()
    )
    return (
        p.join(called, on=[*quarter, "possession_number", "offense_team_id"], how="left")
        .filter(
            pl.col("run_against").is_not_null(),
            (pl.col("period") < 4) | (pl.col("start_seconds_remaining") >= LATE_SECONDS),
        )
        .select(
            "game_id",
            "run_against",
            team_id="offense_team_id",
            timeout=pl.col("timeout").fill_null(False),
        )
    )


def missing_quarters(possessions: pl.DataFrame, schedule: pl.DataFrame) -> int:
    """Finished games without possessions in each of the four quarters: their runs would go uncounted."""
    quarters = possessions.filter(_regulation()).group_by("game_id")
    full = quarters.agg(pl.col("period").n_unique()).filter(pl.col("period") == 4)
    games = season_games(schedule).select("game_id").unique()
    return games.join(full, on="game_id", how="anti").height


def game_table(
    pbp: pl.DataFrame, possessions: pl.DataFrame, schedule: pl.DataFrame
) -> pl.DataFrame:
    """One row per team and game: the counts both tables sum."""
    games = season_games(schedule)
    timeouts = charged_timeouts(pbp, games)
    choice = pl.col("challenge") == False
    clock = pl.col("seconds_remaining")
    per_game = timeouts.group_by("game_id", "team_id").agg(
        timeouts=pl.len().cast(pl.Int64),
        feed_count=pl.col("used").max(),
        challenge_timeouts=pl.col("challenge").sum().cast(pl.Int64),
        first_minutes=(pl.col("period") * 12 - clock / 60).filter(choice).min(),
        early=((pl.col("period") == 1) & (clock >= EARLY_SECONDS) & choice).any(),
        used_by_3_min=((pl.col("period") < 4) | (clock >= CLOSING_SECONDS)).sum().cast(pl.Int64),
    )
    down = pl.col("run_against") >= RUN_POINTS
    runs = (
        possession_starts(possessions, timeouts)
        .group_by("game_id", "team_id")
        .agg(
            down=down.sum().cast(pl.Int64),
            down_timeouts=(down & pl.col("timeout")).sum().cast(pl.Int64),
            run_timeouts=pl.col("timeout").sum().cast(pl.Int64),
            run_points=pl.col("run_against").filter("timeout").sum().cast(pl.Int64),
        )
    )
    out = (
        games.join(pbp.select("game_id").unique(), on="game_id", how="semi")
        .join(per_game, on=["game_id", "team_id"], how="left")
        .join(runs, on=["game_id", "team_id"], how="left")
    )
    counts = pl.col("timeouts", "feed_count", "challenge_timeouts", "used_by_3_min")
    # the feed can log an eighth timeout by mistake, and nobody has fewer than none left
    left = pl.max_horizontal(ALLOWED - pl.col("used_by_3_min"), 0)
    return out.with_columns(counts.fill_null(0), pl.col("early").fill_null(False)).with_columns(
        left_at_3_min=pl.when(pl.col("season") >= SEVEN_TIMEOUTS).then(left)
    )


def add_coaches(games: pl.DataFrame, runs: pl.DataFrame) -> pl.DataFrame:
    """``games`` with the head coach of each; a game outside every run gets none."""
    keys = ["season", "game_id", "team_id"]
    named = (
        games.select(*keys, "game_date")
        .join(runs, on=["season", "team_id"], how="inner")
        .filter(pl.col("game_date").is_between(pl.col("first_date"), pl.col("last_date")))
        .select(*keys, "coach_id", "coach_name", "is_interim")
    )
    return games.join(named, on=keys, how="left", validate="1:1")


def summarize(games: pl.DataFrame, by: list[str]) -> pl.DataFrame:
    """The published columns, one row per ``by``."""
    return (
        games.group_by(by)
        .agg(
            games=pl.len().cast(pl.Int64),
            timeouts=pl.col("timeouts").sum(),
            timeouts_per_game=pl.col("timeouts").mean(),
            challenge_timeouts=pl.col("challenge_timeouts").sum(),
            first_timeout_minutes=pl.col("first_minutes").mean(),
            early_timeout_games=pl.col("early").sum().cast(pl.Int64),
            early_timeout_share=pl.col("early").mean(),
            possessions_down_5=pl.col("down").sum(),
            timeouts_down_5=pl.col("down_timeouts").sum(),
            timeout_share_down_5=pl.col("down_timeouts").sum() / pl.col("down").sum(),
            run_against_at_timeout=pl.col("run_points").sum() / pl.col("run_timeouts").sum(),
            left_at_3_min=pl.col("left_at_3_min").mean(),
            under_2_left_at_3_min_share=(pl.col("left_at_3_min") < 2).mean(),
        )
        # 0 / 0: a coach of a game or two who never faced a run, or never called one
        .with_columns(
            pl.col("timeout_share_down_5", "run_against_at_timeout").fill_nan(None).round(4),
            pl.col(
                "timeouts_per_game",
                "first_timeout_minutes",
                "early_timeout_share",
                "left_at_3_min",
                "under_2_left_at_3_min_share",
            ).round(4),
        )
        .sort(by)
    )


def build(games: pl.DataFrame, runs: pl.DataFrame) -> dict[str, pl.DataFrame]:
    """Both tables. A team game with no timeout on record is a gap in the feed and is left out."""
    games = add_coaches(games.filter(pl.col("timeouts") > 0), runs)
    team = ["season", "team_id", "team_abbreviation"]
    return {
        TEAM: summarize(games, team),
        COACH: summarize(games, [*team, "coach_id", "coach_name", "is_interim"]),
    }


def check(
    tables: dict[str, pl.DataFrame], games: pl.DataFrame, source: dict[int, dict[str, int]]
) -> dict[str, Any]:
    """The card's numbers; raises ``ValueError`` naming every check that failed.

    ``source`` holds each season's ``scheduled`` finished regular-season games, counted once per team, its games
    ``without_possessions`` in all four quarters, and its ``timeouts_naming_no_team``.
    """
    team, coach = tables[TEAM], tables[COACH]
    problems = []
    for name, table, key in (
        (TEAM, team, ["season", "team_id"]),
        (COACH, coach, ["season", "team_id", "coach_id"]),
    ):
        if table.select(key).is_duplicated().any():
            problems.append(f"{name}: a key repeats")
    if coach["coach_id"].null_count():
        missing = coach.filter(pl.col("coach_id").is_null()).group_by("season").agg(pl.sum("games"))
        problems.append(f"team games with no coach, by season: {sorted(missing.rows())}")
    if team.drop("left_at_3_min", "under_2_left_at_3_min_share").null_count().sum_horizontal()[0]:
        problems.append("a team row has an empty value")
    if team.filter((pl.col("season") >= SEVEN_TIMEOUTS) & pl.col("left_at_3_min").is_null()).height:
        problems.append("timeouts left are missing since 2017-18")
    per_team = team.group_by("season").agg(pl.sum("games", "timeouts"), teams=pl.len())
    by_coach = coach.group_by("season").agg(pl.sum("games", "timeouts"))
    if not per_team.drop("teams").sort("season").equals(by_coach.sort("season")):
        problems.append("the coach rows do not add up to the team rows")
    seasons = {
        s: {"team_games": n, "timeouts": t, "teams": k}
        for s, n, t, k in per_team.sort("season").rows()
    }
    for season, match, none, n in (
        games.group_by("season")
        .agg(
            (pl.col("timeouts") == pl.col("feed_count")).mean(),
            (pl.col("timeouts") == 0).sum().alias("none"),
            pl.len(),
        )
        .sort("season")
        .rows()
    ):
        scheduled = source[season]["scheduled"]
        kept = seasons.setdefault(season, {"team_games": 0, "timeouts": 0, "teams": 0})
        kept |= {
            "games_left_out": none,
            "timeouts_naming_no_team": source[season]["timeouts_naming_no_team"],
            "count_matches_feed": round(match, 4),
        }
        if n != scheduled:
            problems.append(f"{season}: {n} of {scheduled} team games have play-by-play")
        if gone := source[season]["without_possessions"]:
            problems.append(f"{season}: {gone} games lack possessions in a quarter")
        if (k := kept["teams"]) != (want := 29 if season <= 2004 else 30):
            problems.append(f"{season}: {k} teams, not {want}")
        if match < MIN_COUNT_MATCH:
            problems.append(f"{season}: only {match:.2%} of team games match the feed's own count")
        if none > MAX_UNRECORDED * n:
            problems.append(f"{season}: {none} of {n} team games have no timeout on record")
    if missing := sorted(set(source) - set(seasons)):
        problems.append(f"no rows for {missing}")
    if problems:
        raise ValueError("timeout-habits: " + "; ".join(problems))
    return {
        "rows": {name: table.height for name, table in tables.items()},
        "by_season": {str(s): v for s, v in seasons.items()},
    }


def load(
    inputs: Path, repo: str, first: int, last: int
) -> tuple[pl.DataFrame, dict[int, dict[str, int]]]:
    """``(team games, source)`` from the releases, one season at a time; ``source`` as :func:`check` reads it."""
    years = range(first, last + 1)
    pbp = fetch(repo, "nba_stats_pbp", [f"nba_play_by_play_{y}.parquet" for y in years], inputs)
    poss = fetch(
        repo, "nba_stats_possessions", [f"nba_possessions_{y}.parquet" for y in years], inputs
    )
    sched = fetch(repo, "nba_stats_schedules", [f"nba_schedule_{y}.parquet" for y in years], inputs)
    games, source = [], {}
    for y, b, p, s in zip(years, pbp, poss, sched):
        plays, schedule = pl.read_parquet(b, columns=[*_PBP, *_USED]), pl.read_parquet(s)
        starts = pl.read_parquet(p, columns=_POSS)
        source[y] = {
            "scheduled": season_games(schedule).height,
            "without_possessions": missing_quarters(starts, schedule),
            # team ids are ten digits; 0 and players' ids are not
            "timeouts_naming_no_team": plays.filter(
                _regulation(), _CHARGED, pl.col("person_id") < 10**9
            ).height,
        }
        games.append(game_table(plays, starts, schedule))
    return pl.concat(games), source


def coach_runs() -> pl.DataFrame:
    """The committed coach runs; ``coach_id`` is text."""
    return pl.read_csv(
        COACH_RUNS, schema_overrides={"coach_id": pl.String}, try_parse_dates=True
    ).drop("games")


def run(args: Any) -> int:
    """CLI body of ``nba_model_publish timeout-habits``."""
    now = dt.datetime.now(dt.timezone.utc)
    last = args.last_season or last_finished_season(now.date())
    out = Path(args.out) / TAG
    out.mkdir(parents=True, exist_ok=True)
    games, source = load(Path(args.inputs), args.repo, FIRST_SEASON, last)
    tables = build(games, coach_runs())
    card = {
        "dataset": TAG,
        "producer": "hoopR-nba-stats-data/python/nba_model_publish timeout-habits",
        "seasons": [FIRST_SEASON, last],
        "run_possessions": RUN_POSSESSIONS,
        "run_points": RUN_POINTS,
        "coach_source": "Wikipedia, CC BY-SA 4.0",
        **check(tables, games, source),
        "built_at": now.isoformat(timespec="seconds"),
    }
    for name, table in tables.items():
        table.write_parquet(out / f"{name}.parquet")
        table.write_csv(out / f"{name}.csv")
        write_rds(table, out / f"{name}.rds", cls=list(RDS_CLASS))
    (out / f"{TAG}_card.json").write_text(json.dumps(card, indent=2), encoding="utf-8")
    print(f"{TAG}: {card['rows']}, seasons {FIRST_SEASON}-{last}")
    return publish(out, TAG, _NOTES, args)
