# `game_report_shots`

NBA Stats Game Report Shots from hoopR data repository — `blueprint` (game-level).

From nba.com's Inside the Game game reports (www.nba.com/inside-the-game/blueprint/{game_id}, the page's server-rendered report), one report per finished game, preseason included, parsed by sportsdataverse-py's `parse_nba_game_report`. One row per shot in the game, no qualifier: shooter and closest defender, contest distance and height, shot vertical, shooter speed, release time, shot distance, court `x` / `y`, the score, and nba.com's expected FG% (`exp_fg_pct`). `game_id` is the zero-padded text id; player and team ids are stats.nba.com ids (Int64). Span 2026-27-present (no earlier game has a report). Seasons are END years (2027 = 2026-27). Refreshed daily from the Windows capture in hoopR-nba-stats-raw.

| | |
|---|---|
| **Builder** | [`python/nba_stats_27_game_report_shots_creation.py`](../../python/nba_stats_27_game_report_shots_creation.py) |
| **Release tag** | [`nba_stats_game_report_shots`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_report_shots) |
| **File stem** | `game_report_shots_{season}.{parquet,csv,rds}` |
| **Seasons built** | — |
| **Last published** | — (newest release asset) |
| **Tag created** | — |
| **Release assets** | — |

## Automation

`.github/workflows/daily_nba_stats.yml` — nightly reshape + publish from the raw store (capture runs in `hoopR-nba-stats-raw`; this repo makes no stats.nba.com calls). Runs `scripts/daily_nba_stats_python_processor.sh`; the stage-99 schedule master is restamped at the end of every run.

## Columns

| col_name | type | description |
|---|---|---|
| `game_id` | String | stats.nba.com game id, zero-padded 10-char string ("0022300001"; the "00" prefix is the NBA league id, so the id must never round-trip through int). |
| `season` | Int64 | Season the row belongs to, as the season's ENDING year Int (2024 = the 2023-24 season), matching the asset filename -- on the reshaped RELEASE assets (the 2026-08-13 republish moved every `nba_stats_*` asset onto END-year names) and on the stage-99 master artifacts committed to `nba_stats/` (`schedule_master`, `games_in_data_repo`; the span STRING "1996-97" they carried until 2026-09-30 is gone). `draft` and `draft_combine` are an Int in a second sense: the four-digit draft year (2003 = the June 2003 draft, which precedes the 2003-04 season). |
| `period` | Int64 | Period number (1-4; 5+ = overtime). |
| `game_clock` | String | Game clock at the shot, "MM:SS" remaining in the period. |
| `shot_clock` | Float64 | Shot clock at the shot, seconds. |
| `shot_type` | String | game_report_shots: "2pt" or "3pt". |
| `home_score` | Int64 | Home team's score after the shot; in `l2m`, the final score. |
| `away_score` | Int64 | Away team's score after the shot; in `l2m`, the final score. |
| `shot_made` | Boolean | True when the shot went in (`shot_result` "MADE"). |
| `featured` | Boolean | game_report_shots: nba.com's featured flag on the shot (true on every shot of the 2026-27 reports seen so far). |
| `shooter_player_id` | Int64 | stats.nba.com person id of the shooter (Int64). |
| `shooter_first_name` | String | Shooter's first name. |
| `shooter_last_name` | String | Shooter's last name. |
| `shooter_name_i` | String | Shooter's initial-and-last-name label ("S. Gilgeous-Alexander"). |
| `shooter_team_id` | Int64 | stats.nba.com team id of the shooter's team. |
| `shooter_team_city` | String | Shooter's team city. |
| `shooter_team_name` | String | Shooter's team name. |
| `shooter_team_abbreviation` | String | Shooter's team three-letter code. |
| `defender_player_id` | Int64 | stats.nba.com person id of the closest defender at the shot (Int64). |
| `defender_first_name` | String | Closest defender's first name. |
| `defender_last_name` | String | Closest defender's last name. |
| `defender_name_i` | String | Closest defender's initial-and-last-name label. |
| `defender_team_id` | Int64 | stats.nba.com team id of the closest defender's team. |
| `defender_team_city` | String | Closest defender's team city. |
| `defender_team_name` | String | Closest defender's team name. |
| `defender_team_abbreviation` | String | Closest defender's team three-letter code. |
| `contest_distance` | Float64 | Distance from the closest defender to the shooter at the release, as nba.com's tracking serves it (units not documented upstream). |
| `contest_height` | Float64 | Height of the closest defender's contest at the release, as nba.com serves it. |
| `shot_vertical` | Float64 | Shooter's vertical leap on the shot, as nba.com serves it. |
| `shooter_speed` | Float64 | Shooter's speed going into the shot, as nba.com serves it. |
| `shot_distance` | Float64 | Shot distance in whole feet as the stats.nba.com play-by-play feed reports it (0 for non-shots). The feed reports every three under 23.5 ft (the corner) as 0; those threes are restored as sqrt(x_legacy^2 + y_legacy^2) / 10 rounded half up, the feed's own rounding, and are null when the three has no location (legacy 0, 0). In `game_report_shots`: nba.com's tracked shot distance in feet, one decimal, for every shot. |
| `release_time` | Float64 | Time from catch or gather to release, seconds, as nba.com serves it. |
| `shot_result` | String | "Made" / "Missed" for shot actions; empty otherwise. In `game_report_shots`: "MADE" / "MISS". |
| `exp_fg_pct` | Float64 | nba.com's expected field-goal percentage for the shot (0-1), from its shot quality model; compare with `shot_made`. |
| `ngss_event_id` | Int64 | nba.com tracking (NGSS) event id of the shot. |
| `x` | Float64 | game_report_shots: court x of the shot as the report serves it (about -250 to 250 across the court, the basket at 0). |
| `y` | Float64 | game_report_shots: court y of the shot as the report serves it (distance up the court from the baseline end, about -50 to 350+). |

## Coverage

_Coverage is tracked per release asset on [`nba_stats_game_report_shots`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_report_shots)._
