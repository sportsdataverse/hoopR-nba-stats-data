# `dunk_scores`

NBA Stats Dunk Scores from hoopR data repository — `dunkscoreleaders` (season-level).

From stats.nba.com `dunkscoreleaders`, the Inside the Game family's dunk feed (no page of its own). One row per dunk: dunk score and its jump, power, style and contest subscores, ball and body tracking, the lob passer on an alley-oop (`passer_id`) and the shooter whose miss a tip-in dunk put back (`shooter_id`), each null otherwise. `season_type` is `regular-season` or `playoffs` (`playin` / `ist` when captured). Every dunk is listed. `game_id` is the zero-padded text id. Ids are stats.nba.com ids (`player_id` / `team_id` Int64). Span 2024-25-present; nba.com serves no earlier season (HTTP 500). Seasons are END years (2026 = 2025-26).

| | |
|---|---|
| **Builder** | [`python/nba_stats_26_dunk_scores_creation.py`](../../python/nba_stats_26_dunk_scores_creation.py) |
| **Release tag** | [`nba_stats_dunk_scores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_dunk_scores) |
| **File stem** | `dunk_scores_{season}.{parquet,csv,rds}` |
| **Seasons built** | — |
| **Last published** | 2026-12-12 (newest release asset) |
| **Tag created** | 2026-12-07 |
| **Release assets** | 11 |

## Automation

`.github/workflows/daily_nba_stats.yml` — nightly reshape + publish from the raw store (capture runs in `hoopR-nba-stats-raw`; this repo makes no stats.nba.com calls). Runs `scripts/daily_nba_stats_python_processor.sh`; the stage-99 schedule master is restamped at the end of every run.

## Columns

| col_name | type | description |
|---|---|---|
| `season` | Int64 | Season the row belongs to, as the season's ENDING year Int (2024 = the 2023-24 season), matching the asset filename -- on the reshaped RELEASE assets (the 2026-08-13 republish moved every `nba_stats_*` asset onto END-year names) and on the stage-99 master artifacts committed to `nba_stats/` (`schedule_master`, `games_in_data_repo`; the span STRING "1996-97" they carried until 2026-09-30 is gone). `draft` and `draft_combine` are an Int in a second sense: the four-digit draft year (2003 = the June 2003 draft, which precedes the 2003-04 season). |
| `season_type` | String | Season type the capture was made under, as the raw store's slug (`regular-season`, `playoffs`, and `playin` / `ist` where an endpoint captures them). Empty on `rosters` and `coaches`, which are captured per team and have no season type; copies downloaded before December 28, 2026 repeat `team_id` here. |
| `game_id` | String | stats.nba.com game id, zero-padded 10-char string ("0022300001"; the "00" prefix is the NBA league id, so the id must never round-trip through int). |
| `game_date` | Date | Game date as the source ships it (calendar date, US Eastern). |
| `matchup` | String | Matchup string from the log ("ATL @ BOS" away, "ATL vs. BOS" home). |
| `period` | Int64 | Period number (1-4; 5+ = overtime). |
| `game_clock_time` | String | Game clock (period time left, "M:SS") at the dunk. |
| `event_num` | Int64 | Play-by-play event number of the dunk in the game. In `game_report_moments`: the play- by-play event number of the clip's play. |
| `player_id` | Int64 | stats.nba.com person id of the player (Int64); joins rosters, boxscores, game logs and pbp (`person_id`). |
| `player_name` | String | Player display name as the stats API ships it ("LeBron James"). |
| `first_name` | String |  |
| `last_name` | String |  |
| `team_id` | Int64 | stats.nba.com team id (e.g. 1610612737 = Atlanta Hawks). |
| `team_name` | String | Team nickname or full name as the source endpoint ships it. |
| `team_city` | String | Team city name. |
| `team_abbreviation` | String | Three-letter team code ("ATL"). |
| `dunk_score` | Float64 | nba.com dunk score; `jump_subscore`, `power_subscore`, `style_subscore` and `defensive_contest_subscore` are its components. |
| `jump_subscore` | Float64 | Dunk score component for the jump. |
| `power_subscore` | Float64 | Dunk score component for power. |
| `style_subscore` | Float64 | Dunk score component for style. |
| `defensive_contest_subscore` | Float64 | Dunk score component for the defensive contest. |
| `max_ball_height` | Float64 |  |
| `ball_speed_through_rim` | Float64 |  |
| `player_vertical` | Float64 |  |
| `hang_time` | Float64 |  |
| `takeoff_distance` | Float64 |  |
| `reverse_dunk` | Boolean | True for a reverse dunk. |
| `dunk360` | Boolean | True for a 360 dunk. |
| `through_the_legs` | Boolean | True for a through-the-legs dunk. |
| `alley_oop` | Boolean | True for an alley-oop. |
| `tip_in` | Boolean | True for a tip-in dunk off a missed shot (`shooter_id` is the shooter). |
| `self_oop` | Boolean | True for a self-lob. |
| `player_rotation` | Float64 |  |
| `player_lateral_speed` | Float64 |  |
| `ball_distance_traveled` | Float64 |  |
| `ball_reach_back` | Float64 |  |
| `total_ball_acceleration` | Float64 |  |
| `dunking_hand` | String |  |
| `jumping_foot` | String |  |
| `pass_length` | Float64 |  |
| `catching_hand` | String |  |
| `catch_distance` | Float64 |  |
| `lateral_catch_distance` | Float64 |  |
| `passer_id` | Int64 | Player id of the lob passer on an alley-oop; null on every other dunk. |
| `passer_name` | String |  |
| `passer_first_name` | String |  |
| `passer_last_name` | String |  |
| `pass_release_point` | String |  |
| `shooter_id` | Int64 | Player id of the shooter whose miss the dunk tipped in (`tip_in`); null on every other dunk. |
| `shooter_name` | String |  |
| `shooter_first_name` | String | Shooter's first name. |
| `shooter_last_name` | String | Shooter's last name. |
| `shot_release_point` | String |  |
| `shot_length` | Float64 |  |
| `defensive_contest_level` | Float64 |  |
| `possible_attempted_charge` | Boolean |  |
| `video_available` | Boolean | 1 when the feed links video for the action/game row. |

## Coverage

_Coverage is tracked per release asset on [`nba_stats_dunk_scores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_dunk_scores)._
