"""Registry of the published NBA stats datasets — the reshaper's contract.

Each entry names where a dataset comes from in the raw store and where it goes on
``sportsdataverse-data``, so the builders stay declarative and the release tags
live in one place rather than scattered across ten scripts.

``nba_type`` is not decoration: the R producers stamp it via
``hoopR:::make_hoopR_data(type, timestamp)`` and it is what ``print.hoopR_data``
shows as the header, so published artifacts keep identifying themselves the same way.

``season_floor`` is the first END-year season with real data for a dataset's source
endpoint (from the Phase 0 coverage probe). ``None`` means 1997 (1996-97) — the full history —
applies. A season below the floor produces no artifact rather than shipping an empty
release; two datasets have a floor above 1997 — ``lineups`` (tracking-style lineup
data begins 2007-08) and ``game_matchups`` (matchup tracking begins 2017-18).

Datasets whose source is ``None`` are *derived* rather than reshaped from a single
endpoint (shots comes out of play-by-play), and are built by dedicated code.

Retired 2026-09-30: ``pbp`` (``play_by_play_{E}`` on ``nba_stats_pbp``) and
``schedules`` (``nba_stats_schedule_{E}`` on ``nba_stats_schedules``). They
duplicated the v3 ``nba_play_by_play`` and ``player_game_logs``; the v3 families
still publish to those tags from the nightly v3 refresh, not from this registry.
Their stage numbers (08, 10) stay retired rather than being reused.
"""

from __future__ import annotations

from typing import NamedTuple


class Dataset(NamedTuple):
    """One published dataset."""

    key: str
    #: Raw-store endpoint, or None when the dataset is derived from another.
    endpoint: str | None
    #: resultSet name within the payload; None takes the first non-empty set.
    result_set: str | None
    #: Released filename stem; the season is appended (``standings_2025``).
    stem: str
    release_tag: str
    #: Stamped as the rds's ``hoopR_type``.
    nba_type: str
    #: "season" = one payload per season; "game" = one per game, bound per season.
    level: str = "season"
    #: First END-year season with real data; None means the full history (1997).
    season_floor: int | None = None
    #: ``leaguegamelog`` only: "P" reads the player captures (``{season_type}_p.json``),
    #: "T" the team captures (``{season_type}.json``). None reads every variant.
    player_or_team: str | None = None


_R = "from hoopR data repository"

DATASETS: tuple[Dataset, ...] = (
    Dataset(
        "standings",
        "leaguestandingsv3",
        None,
        "standings",
        "nba_stats_standings",
        f"NBA Stats League Standings V3 {_R}",
    ),
    Dataset(
        "player_season_stats",
        "leaguedashplayerstats",
        None,
        "player_season_stats",
        "nba_stats_player_season_stats",
        f"NBA Stats Player Season Stats {_R}",
    ),
    Dataset(
        "team_season_stats",
        "leaguedashteamstats",
        None,
        "team_season_stats",
        "nba_stats_team_season_stats",
        f"NBA Stats Team Season Stats {_R}",
    ),
    Dataset(
        "lineups",
        "leaguedashlineups",
        None,
        "lineups",
        "nba_stats_lineups",
        f"NBA Stats Lineups {_R}",
        season_floor=2008,  # 2007-08
    ),
    Dataset(
        "rosters",
        "commonteamroster",
        "CommonTeamRoster",
        "rosters",
        "nba_stats_rosters",
        f"NBA Stats Rosters {_R}",
    ),
    Dataset(
        "coaches",
        "commonteamroster",
        "Coaches",
        "coaches",
        "nba_stats_coaches",
        f"NBA Stats Coaches {_R}",
    ),
    Dataset(
        "draft",
        "drafthistory",
        None,
        "draft",
        "nba_stats_draft",
        f"NBA Stats Draft History {_R}",
    ),
    Dataset(
        "player_game_logs",
        "leaguegamelog",
        None,
        "player_game_logs",
        "nba_stats_player_game_logs",
        f"NBA Stats Player Game Logs {_R}",
        # Team rows until 2026-11-13: the build read only the team capture, then (once
        # the player top-up landed beside it) stacked both. One row per player-game now.
        player_or_team="P",
    ),
    # -- per-game, bound into one frame per season --------------------------------
    Dataset(
        "game_rosters",
        "boxscoresummaryv2",
        "InactivePlayers",
        "game_rosters",
        "nba_stats_game_rosters",
        f"NBA Stats Game Rosters {_R}",
        level="game",
    ),
    Dataset(
        "officials",
        "boxscoresummaryv2",
        "Officials",
        "officials",
        "nba_stats_officials",
        f"NBA Stats Officials {_R}",
        level="game",
    ),
    Dataset(
        "player_boxscores",
        "boxscoretraditionalv3",
        None,
        "player_boxscores",
        "nba_stats_player_boxscores",
        f"NBA Stats Player Boxscores {_R}",
        level="game",
    ),
    Dataset(
        "team_boxscores",
        "boxscoretraditionalv3",
        None,
        "team_boxscores",
        "nba_stats_team_boxscores",
        f"NBA Stats Team Boxscores {_R}",
        level="game",
    ),
    # -- derived ------------------------------------------------------------------
    Dataset(
        "shots",
        None,
        None,
        "shots",
        "nba_stats_shots",
        f"NBA Stats Shots {_R}",
        level="derived",
    ),
    # -- per-game, added after the original 15 ------------------------------------
    #
    # Appended rather than slotted next to the other per-game datasets: stage
    # numbers follow this order and are stable dataset identities, so inserting
    # in the middle would renumber shims that already exist.
    Dataset(
        "game_matchups",
        "boxscorematchupsv3",
        None,
        "game_matchups",
        "nba_stats_game_matchups",
        f"NBA Stats Game Matchups {_R}",
        level="game",
        # Measured 2026-09-02 over the whole captured tree: matchup tracking is
        # absent before 2016-17 (every payload back to 1996 is a well-formed
        # EMPTY envelope, not a capture gap) and 2016-17 itself carries only 21
        # of its 1,414 games -- 1.5% coverage, which a season asset would
        # misrepresent as the season. 2017-18 onward is complete (1,304-1,322).
        season_floor=2018,  # 2017-18
    ),
    # -- derived from the committed tree (stages 17-18, F3b-T2 / F4-T4) -------------
    #
    # Built by sdv-py over the season's `shots` -- the frame this run just built,
    # or the committed `nba_stats/shots/parquet/shots_{E}.parquet` when shots is not
    # in the run (cli.build_dataset). `rolling_windows` also reads every earlier
    # committed shots season (career history) and the committed schedule master
    # (game dates).
    Dataset(
        "rolling_windows",
        None,
        None,
        "rolling_windows",
        "nba_stats_rolling_windows",
        f"NBA Stats Rolling Shooting Windows {_R}",
        level="derived",
    ),
    Dataset(
        "metric_curves",
        None,
        None,
        "metric_curves",
        "nba_stats_metric_curves",
        f"NBA Stats Metric Curves {_R}",
        level="derived",
    ),
    # -- read straight from the raw store's own format (stage 19) -------------------
    #
    # The official injury report is not a stats.nba.com endpoint: the raw store keeps
    # one JSON per report date (`injury_report/{E}/{YYYY-MM-DD}.json`), parsed from the
    # league's PDFs, so it has a dedicated builder (reshape/injury_report.py).
    Dataset(
        "injury_report",
        None,
        None,
        "injury_report",
        "nba_stats_injury_report",
        f"NBA Stats Official Injury Report {_R}",
        level="derived",
        # The league's report archive starts 2018-12-17, inside the 2018-19 season.
        season_floor=2019,
    ),
    # -- split from player_game_logs (stage 20, 2026-11-13) --------------------------
    Dataset(
        "team_game_logs",
        "leaguegamelog",
        None,
        "team_game_logs",
        "nba_stats_team_game_logs",
        f"NBA Stats Team Game Logs {_R}",
        player_or_team="T",
    ),
    # -- nba.com Inside the Game (stages 21-26, 2026-12-07) --------------------------
    #
    # Flat `{params, <rows key>: [...]}` payloads, not resultSets: built by
    # reshape/inside_the_game.py, `result_set` naming the rows key. Every one answers
    # HTTP 500 before 2025-26 (dunk score: 2024-25), hence the floors.
    Dataset(
        "shot_quality",
        "shotqualityleaders",
        "shots",
        "shot_quality",
        "nba_stats_shot_quality",
        f"NBA Stats Shot Quality Leaders {_R}",
        season_floor=2026,
    ),
    Dataset(
        "gravity",
        "gravityleaders",
        "leaders",
        "gravity",
        "nba_stats_gravity",
        f"NBA Stats Gravity Leaders {_R}",
        season_floor=2026,
    ),
    Dataset(
        "leverage",
        "leverageleaders",
        "leaders",
        "leverage",
        "nba_stats_leverage",
        f"NBA Stats Leverage Leaders {_R}",
        season_floor=2026,
    ),
    Dataset(
        "zone_defense",
        "zonedefenseteamleaders",
        "teamZoneDefense",
        "zone_defense",
        "nba_stats_zone_defense",
        f"NBA Stats Team Zone Defense {_R}",
        season_floor=2026,
    ),
    Dataset(
        "handle_scores",
        "handlescore",
        "handleScores",
        "handle_scores",
        "nba_stats_handle_scores",
        f"NBA Stats Handle Scores {_R}",
        season_floor=2026,
    ),
    Dataset(
        "dunk_scores",
        "dunkscoreleaders",
        "dunks",
        "dunk_scores",
        "nba_stats_dunk_scores",
        f"NBA Stats Dunk Scores {_R}",
        season_floor=2025,
    ),
    # -- nba.com Inside the Game blueprint game reports (stages 27-29, 2026-12-12) ------
    #
    # www.nba.com, not stats.nba.com: one report per game (`blueprint/{E}/{game_id}.json`,
    # hoopR-nba-stats-raw stage 05), parsed by sdv-py's parse_nba_game_report and built by
    # reshape/inside_the_game.py. Reports start with 2026-27, hence the floor.
    Dataset(
        "game_report_shots",
        "blueprint",
        None,
        "game_report_shots",
        "nba_stats_game_report_shots",
        f"NBA Stats Game Report Shots {_R}",
        level="game",
        season_floor=2027,
    ),
    Dataset(
        "game_report_spotlights",
        "blueprint",
        None,
        "game_report_spotlights",
        "nba_stats_game_report_spotlights",
        f"NBA Stats Game Report Spotlights {_R}",
        level="game",
        season_floor=2027,
    ),
    Dataset(
        "game_report_moments",
        "blueprint",
        None,
        "game_report_moments",
        "nba_stats_game_report_moments",
        f"NBA Stats Game Report Moments {_R}",
        level="game",
        season_floor=2027,
    ),
    # -- derived from the committed v3 possessions + schedules (stage 30) --------------
    #
    # sdv-py's `nba_team_strength` over the season's two v3 files in the tree, so it
    # never reads the raw store. Built only by the nightly season refresh, right after it
    # copies those files in (NIGHTLY_ONLY).
    Dataset(
        "team_strength",
        None,
        None,
        "team_strength",
        "nba_stats_team_strength",
        f"NBA Stats Team Strength {_R}",
        level="derived",
    ),
    # -- hustle by game (stage 31, 2026-12-24) ------------------------------------------
    #
    # The per-game half of the hustle family; hustle_cli compiles the season half. Built by
    # build.build_game_hustle, which drops upstream's blank placeholder games.
    Dataset(
        "game_hustle",
        "hustlestatsboxscore",
        "PlayerStats",
        "game_hustle",
        "nba_stats_game_hustle",
        f"NBA Stats Game Hustle {_R}",
        level="game",
        season_floor=2016,  # 2015-16, playoffs only
    ),
    # -- player rotations by game (stage 32, 2026-12-25) ---------------------------------
    #
    # Two result sets, one per team; build.build_game_rotations binds both (the one named
    # here is only the first) and marks the team games upstream serves broken.
    Dataset(
        "game_rotations",
        "gamerotation",
        "AwayTeam",
        "game_rotations",
        "nba_stats_game_rotations",
        f"NBA Stats Game Rotations {_R}",
        level="game",
        season_floor=2016,  # 2015-16: earlier seasons answer empty for most games
    ),
    # -- official.nba.com (stages 33-34, 2026-12-28) -------------------------------------
    #
    # Last Two Minute reports and referee crews, built by reshape/official_nba.py.
    Dataset(
        "l2m",
        "official_nba_l2m",
        None,
        "l2m",
        "nba_stats_l2m",
        f"NBA Stats Last Two Minute Reports {_R}",
        level="game",
        season_floor=2019,  # earlier reports are PDFs
    ),
    Dataset(
        "referee_assignments",
        "official_nba_referee_assignments",
        None,
        "referee_assignments",
        "nba_stats_referee_assignments",
        f"NBA Stats Referee Assignments {_R}",
        level="game",
        season_floor=2016,  # the feed starts 2015-12-02
    ),
)

#: Left out of a run that names no dataset (the daily compile). Publishing follows every
#: build, so one raise here (a stale season's possessions) would upload nothing for that
#: season; and a past season rebuilt from the tree would overwrite the release's backfill.
NIGHTLY_ONLY: tuple[str, ...] = ("team_strength",)

#: The Inside the Game datasets (reshape/inside_the_game.py builds them).
INSIDE_THE_GAME: tuple[str, ...] = (
    "shot_quality",
    "gravity",
    "leverage",
    "zone_defense",
    "handle_scores",
    "dunk_scores",
)

#: The blueprint game-report datasets (reshape/inside_the_game.py builds them).
GAME_REPORTS: tuple[str, ...] = (
    "game_report_shots",
    "game_report_spotlights",
    "game_report_moments",
)

#: Reader-facing description per release tag: the body a tag is created with
#: (``upload_artifacts(notes=)``) and the paragraph its generated dataset page
#: carries. A tag with no entry keeps publish.py's generic body.
RELEASE_NOTES: dict[str, str] = {
    "nba_stats_team_strength": (
        "Team strength -- adjusted offensive, defensive and net ratings, strength of schedule and "
        "strength of victory, with pace and the four factors for and against. One row per (season, "
        "team), regular season only (NBA Cup final, play-in and playoff games are not "
        "counted), computed by `sportsdataverse.nba.nba_team_strength` from the committed "
        "`nba_stats_possessions` and `nba_stats_schedules`. `adj_off_rtg` / `adj_def_rtg` / "
        "`adj_net_rtg` are a possession-level ridge regression with a home-court term: points per "
        "100 possessions against an average opponent on a neutral court. `sos` is the mean "
        "opponent `adj_net_rtg` over the team's games and `sov` the same over its wins. Pace is "
        "per 48 minutes. Every metric carries `_rank` (1 = best; 1 = hardest schedule for `sos`), "
        "`_pct` (percentile) and `_n` (the sample behind it). `wins` / `losses` come from the "
        "schedule's final scores; a game never played (scored 0-0) counts for neither side. The "
        "current season is as of the last nightly refresh. Span 1997-present (END-year seasons: 1997 = 1996-97)."
    ),
    "nba_stats_rolling_windows": (
        "Rolling shooting form -- every shooter's last N field-goal attempts (`fga`, metric "
        "`fg_pct`) and last N three-point attempts (`fg3a`, metric `fg3_pct`), N = 50 and 200, "
        "computed by `sportsdataverse.analytics.rolling_windows` from the committed `nba_stats_shots`. One "
        "row per (season, player, window_unit, window_n) for every player with an attempt that "
        "season. Windows count ATTEMPTS, not games, and cross season boundaries: `cur` is the "
        "make rate over the last `n` attempts through the season (`n < window_n` only for a "
        "short career, `qualified = false`); `prev` is the window before it, `season_start` the "
        "window entering the season and `career_baseline` every attempt before `cur`'s window -- "
        "each null rather than partial when there is not a full window of history. "
        "`delta_prev_rank` is 1 for the biggest riser among qualified rows with a `prev`. "
        "Attempts are regular-season and playoff shots only (`season_type_id` 2 and 4 -- play-in "
        "and NBA Cup final games are not counted), ordered by game date, period and clock. Ids "
        'are stats.nba.com ids as text with `id_source = "nba_stats"`; `entity_name` is the '
        "family name the shots carry. Span 1997-present, the shots' own span (END-year seasons: "
        "1997 = 1996-97)."
    ),
    "nba_stats_metric_curves": (
        "FG% by shot distance -- league, team and player curves per season, computed by "
        "`sportsdataverse.analytics.metric_curves` from the committed `nba_stats_shots`. One row per "
        "(season, entity, bucket): 1-ft bins from 0 to 35 ft, then 35-50 and 50-95 ft "
        "(`x_lo` inclusive, `x_hi` exclusive), each carrying `attempts`, `successes` (makes) "
        "and `rate = successes / attempts`; an empty bucket is absent, never a zero row. "
        "Attempts are regular-season and playoff shots only (`season_type_id` 2 and 4 -- "
        "play-in and NBA Cup final games are not counted). Ids are stats.nba.com ids as text "
        'with `id_source = "nba_stats"`: `entity_id` is the `team_id` / `person_id` (null on '
        "the league row), `team_id` on a player row is the team of most of that player's "
        "attempts. `down` and `epa_per_att` are null on every row (the cross-league "
        "contract's football-only columns). Span 1997-present, the shots' own span "
        "(END-year seasons: 1997 = 1996-97)."
    ),
}

RELEASE_NOTES["nba_stats_coaches"] = (
    "Historical coaching-staff snapshots from stats.nba.com `commonteamroster`, not a "
    "game-by-game record of who coached the season. The staff reflects the last capture of "
    "the requested season, which for completed seasons was taken after the season and can "
    "include hires for the next season (for example, Ime Udoka in Boston's 2021 file). "
    "Asset names and the `season` column still use the requested season's END year. "
    "Do not attribute games or wins to coaches from these rows alone; see the "
    "[coach-season reconstruction](https://github.com/sportsdataverse/sportsdataverse-py/"
    "blob/main/sportsdataverse/nba/nba_coach_seasons.py) for a documented approach and its "
    "coverage limits."
)

RELEASE_NOTES["nba_stats_player_game_logs"] = (
    "Player game logs from stats.nba.com `leaguegamelog` (PlayerOrTeam=P): one row per player "
    "per game he appeared in, regular season and playoffs (`season_type`), with his box line "
    "(`min` through `plus_minus`, `fantasy_pts`) and the game's team, matchup and result. Until "
    "2026-11-13 this tag held TEAM rows; those moved to `nba_stats_team_game_logs`. Span "
    "1997-present (END-year seasons: 1997 = 1996-97)."
)

RELEASE_NOTES["nba_stats_team_game_logs"] = (
    "Team game logs from stats.nba.com `leaguegamelog` (PlayerOrTeam=T): one row per team per "
    "game, regular season and playoffs (`season_type`), with the team's box line, matchup and "
    "result. These rows were published as `nba_stats_player_game_logs` until 2026-11-13. Span "
    "1997-present (END-year seasons: 1997 = 1996-97)."
)

RELEASE_NOTES["nba_stats_injury_report"] = (
    "The NBA's official injury report -- every published version, one row per listing. "
    "The league re-publishes the report through the day (three times a day through "
    "2021-10-14, hourly until 2025-12-21, every 15 minutes since), so a player appears "
    "once per version he is listed in, and `report_datetime` (US/Eastern, naive) tells "
    "the versions apart. `current_status` is the printed status (Available, Probable, "
    "Questionable, Doubtful, Out); a team that had not filed by a version is one row with "
    'a null `report_player_name` and `reason` "NOT YET SUBMITTED". `game_id` and '
    "`team_id` are joined from the schedule (`game_id` is null for a game postponed off "
    "its printed date, or a playoff game that was not needed); `person_id` is matched by "
    "name on the team from the season's player boxscores, then its rosters "
    "(`match_method` exact / family / league / roster, null when unmatched). Span "
    "2018-12-17 (the archive's first report) to present; seasons are END years "
    "(2019 = 2018-19)."
)

_ITG = (
    "From stats.nba.com `{ep}`, {page}. "
    "{grain} `season_type` is `regular-season` or `playoffs` (`playin` / `ist` when "
    "captured). {qual}Ids are stats.nba.com "
    "ids (`player_id` / `team_id` Int64). Span {span}-present; nba.com serves no earlier "
    "season (HTTP 500). Seasons are END years (2026 = 2025-26)."
)
_LEADERS_QUAL = (
    "The endpoint filters to qualified players server-side and no parameter lifts it "
    "(the 2025-26 regular-season rows bottom out at {cut}; the playoff bar is lower), so "
    "a player missing here was below the bar, not untracked. "
)
RELEASE_NOTES["nba_stats_shot_quality"] = _ITG.format(
    ep="shotqualityleaders",
    page="the endpoint behind nba.com's Inside the Game shot difficulty page",
    grain="One row per qualified shooter per season type: average shot quality (all, made, "
    "missed; 2PT and 3PT), FG% above expected, defender distance, hand height and pressure, "
    "with the league rank of each.",
    qual=_LEADERS_QUAL.format(cut="FGA 455"),
    span="2025-26",
)
RELEASE_NOTES["nba_stats_gravity"] = _ITG.format(
    ep="gravityleaders",
    page="the endpoint behind nba.com's Inside the Game gravity page",
    grain="One row per qualified player per season type: gravity score overall and on/off "
    "ball x perimeter/interior (frames, score and average score); `minutes` and the box "
    "columns (`pts`, `reb`, `ast`, ...) are per-game averages.",
    qual=_LEADERS_QUAL.format(cut="GP 55 and 8.4 MPG"),
    span="2025-26",
)
RELEASE_NOTES["nba_stats_leverage"] = _ITG.format(
    ep="leverageleaders",
    page="the endpoint behind nba.com's Inside the Game leverage page",
    grain="One row per qualified player per season type: leverage overall (`full`), offense, "
    "defense and the shooting, creation, turnover, rebounding and on-ball-defense components; "
    "`minutes` and the box columns (`pts`, `reb`, `ast`, ...) are per-game averages.",
    qual=_LEADERS_QUAL.format(cut="GP 57 and 8.5 MPG"),
    span="2025-26",
)
RELEASE_NOTES["nba_stats_zone_defense"] = _ITG.format(
    ep="zonedefenseteamleaders",
    page="the endpoint behind nba.com's Inside the Game team zone defense page",
    grain="One row per team per season type per `type`: `defense` is the team playing zone, "
    "`offense` the team facing one -- possessions, zone share, points per possession and the "
    "zone vs man shot mix, turnover, rebound and FG% splits, with ranks.",
    qual="Every participating team is listed (30 in the regular season, the playoff teams in "
    "the playoffs). ",
    span="2025-26",
)
RELEASE_NOTES["nba_stats_handle_scores"] = _ITG.format(
    ep="handlescore",
    page="the endpoint behind nba.com's Inside the Game handle score page",
    grain="One row per handle (a ball-handler's possession segment): game, period and clock, "
    "handle score, dribbles and moves, distance and speed, defender distance, and the clip "
    "(`video_*` URLs).",
    qual="Only handles scoring 60 or more are served. `game_id` is the zero-padded text id. ",
    span="2025-26",
)
RELEASE_NOTES["nba_stats_dunk_scores"] = _ITG.format(
    ep="dunkscoreleaders",
    page="the Inside the Game family's dunk feed (no page of its own)",
    grain="One row per dunk: dunk score and its jump, power, style and contest subscores, "
    "ball and body tracking, the lob passer on an alley-oop (`passer_id`) and the shooter "
    "whose miss a tip-in dunk put back (`shooter_id`), each null otherwise.",
    qual="Every dunk is listed. `game_id` is the zero-padded text id. ",
    span="2024-25",
)

_GAME_REPORT = (
    "From nba.com's Inside the Game game reports (www.nba.com/inside-the-game/blueprint/"
    "{{game_id}}, the page's server-rendered report), one report per finished game, "
    "preseason included, parsed by sportsdataverse-py's `parse_nba_game_report`. {grain} "
    "`game_id` is the zero-padded text id; player and team ids are stats.nba.com ids "
    "(Int64). Span 2026-27-present (no earlier game has a report). Seasons are END years "
    "(2027 = 2026-27). Refreshed daily from the Windows capture in hoopR-nba-stats-raw."
)
RELEASE_NOTES["nba_stats_game_report_shots"] = _GAME_REPORT.format(
    grain="One row per shot in the game, no qualifier: shooter and closest defender, "
    "contest distance and height, shot vertical, shooter speed, release time, shot "
    "distance, court `x` / `y`, the score, and nba.com's expected FG% (`exp_fg_pct`)."
)
RELEASE_NOTES["nba_stats_game_report_spotlights"] = _GAME_REPORT.format(
    grain="One row per game x team x spotlight `module` (`gravity`, `leverage`, "
    "`defensive`): the spotlighted player and the module's own components (the other "
    "modules' columns are null). Early preseason reports carry no gravity or defensive "
    "spotlight."
)
RELEASE_NOTES["nba_stats_game_report_moments"] = _GAME_REPORT.format(
    grain="One row per defining moment (five per game): rank, title, summary, the "
    "play-by-play `event_num`, the player, and the clip in three sizes (`large_*`, "
    "`medium_*`, `small_*` URLs, HLS streams, thumbnails, durations)."
)

RELEASE_NOTES["nba_stats_game_hustle"] = (
    "Hustle box score by game, from stats.nba.com `hustlestatsboxscore`: contested shots, "
    "deflections, charges drawn, screen assists, loose balls recovered and box outs. One row per "
    "(game, player), regular season, playoffs, play-in and NBA Cup final (`season_type_id`). "
    "`game_id` is the zero-padded text id; player and team ids are stats.nba.com ids (Int64). "
    "The season totals are in `nba_stats_hustle`. Span 2015-16-present (END-year seasons: 2016 = "
    "2015-16); 2015-16 holds the playoffs only, because the league served hustle numbers for just "
    "a few of that regular season's games. A count the league did not track is null, not 0: box "
    "outs and the offensive and defensive loose-ball split before 2017-18, and contested shots, "
    "screen assists and box outs in nine 2018-19 games. Game 0021800928 looks only partly recorded "
    "and is left as served. Sums over a season can differ from the `nba_stats_hustle` totals: "
    "contested shots run up to 0.1% lower in most seasons, and the 2016 playoffs 3.6% lower, nearly "
    "all in four games (0041500213, 0041500222, 0041500225, 0041500235)."
)

RELEASE_NOTES["nba_stats_game_rotations"] = (
    "Player rotations from stats.nba.com `gamerotation`: one row per stint, the time from a player "
    "entering a game to leaving it, for regular season, playoffs, play-in and NBA Cup final "
    "(`season_type_id`). `in_time_real` and `out_time_real` are TENTHS OF A SECOND of game time since "
    "the tip: a quarter is 7,200, regulation ends at 28,800 and each overtime adds 3,000. "
    "`player_pts`, `pt_diff` and `usg_pct` are the player's points, his team's scoring margin and "
    "his usage share during the stint. `side` is `home` or `away`. `game_id` is the zero-padded "
    "text id; player and team ids are stats.nba.com ids (Int64). Filter on `rotation_complete` "
    "before adding stints up: it is false for about 1 team game in 220, where upstream's stints "
    "are missing, inverted or wrong and do not account for five players the whole game (rows kept "
    "as served). Where it is true, a player's stints match his box score minutes within two "
    "seconds in every game but 0022600009 and 0022600142. Points match the box score for over 99.9% "
    "of players, plus-minus for 97% to 99% depending on the season. No file for game 0022000832, "
    "and one team only for 0022600260. Span 2015-16-present (END-year seasons: 2016 = 2015-16); "
    "upstream answers empty for most earlier games."
)

RELEASE_NOTES["nba_stats_l2m"] = (
    "The NBA's Last Two Minute reports from official.nba.com: one row per play the league reviewed "
    "in the last two minutes of the fourth quarter and of overtime, in the close games it reviews. "
    "`decision` is CC (correct call), CNC (correct non-call), IC (incorrect call) or INC (incorrect "
    "non-call), and null where the league gave no grade (`decision_raw` keeps its text). `play_num` "
    "is the row's place in the report. `committing` and `disadvantaged` are names as printed, a "
    "player's, a team's or a coach's; `committing_player_id` and `disadvantaged_player_id` are "
    "matched by full name to the game's box score, whatever the accents, and null for a team, a coach, "
    "a name spelled another way (about 1 player in 370) or a game whose box score is not saved yet. `comment` is the league's own text. The source prints ? "
    "for some accented letters and apostrophes (Jakob P?ltl). `game_id` is the "
    "zero-padded text id; player and team ids are stats.nba.com ids (Int64). The scores are the "
    "report's: 0022500392 says 119-114, the box score 119-116. Regular season, playoffs and play-in "
    "(`season_type_id`). Span 2018-19-present (END-year seasons: 2019 = 2018-19); earlier reports "
    "are PDFs and are not included."
)

RELEASE_NOTES["nba_stats_referee_assignments"] = (
    "Referee crews from official.nba.com's daily assignments: one row per official per game, for "
    "regular season, playoffs, play-in and NBA Cup final (`season_type_id`). `crew_position` is the "
    "league's order; it does not name the roles, but the first is the crew chief by custom, and a "
    "fourth is the alternate. A postponed game appears once, on the day it was played, and a game "
    "that was called off does not appear. The crew is the one announced that morning, so a late "
    "change can differ from `nba_stats_officials`, which has the officials of the box score. Match "
    "officials between the two by `official_id` first and then by name: a few carry another id "
    "there, most of them in 2015-16 and 2016-17, and a few another first name (Dan and Danny "
    "Crawford). `jersey_num` is null in 2015-16. The 12 games of 2019-04-03 are missing, because the league's file for "
    "that day holds the next day's crews. `game_id` is the zero-padded text id. Span "
    "2015-12-02-present (END-year seasons: 2016 = 2015-16)."
)

BY_KEY: dict[str, Dataset] = {d.key: d for d in DATASETS}

#: Every release tag this repo publishes to.
RELEASE_TAGS: tuple[str, ...] = tuple(dict.fromkeys(d.release_tag for d in DATASETS))
