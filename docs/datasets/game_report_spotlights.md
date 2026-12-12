# `game_report_spotlights`

NBA Stats Game Report Spotlights from hoopR data repository — `blueprint` (game-level).

From nba.com's Inside the Game game reports (www.nba.com/inside-the-game/blueprint/{game_id}, the page's server-rendered report), one report per finished game, preseason included, parsed by sportsdataverse-py's `parse_nba_game_report`. One row per game x team x spotlight `module` (`gravity`, `leverage`, `defensive`): the spotlighted player and the module's own components (the other modules' columns are null). Early preseason reports carry no gravity or defensive spotlight. `game_id` is the zero-padded text id; player and team ids are stats.nba.com ids (Int64). Span 2026-27-present (no earlier game has a report). Seasons are END years (2027 = 2026-27). Refreshed daily from the Windows capture in hoopR-nba-stats-raw.

| | |
|---|---|
| **Builder** | [`python/nba_stats_28_game_report_spotlights_creation.py`](../../python/nba_stats_28_game_report_spotlights_creation.py) |
| **Release tag** | [`nba_stats_game_report_spotlights`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_report_spotlights) |
| **File stem** | `game_report_spotlights_{season}.{parquet,csv,rds}` |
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
| `module` | String | game_report_spotlights: which spotlight the row is: "gravity", "leverage" or "defensive". Only that module's columns are filled; the others are null. |
| `side` | String | Which side of the game the row's team was on: "home" or "away". In `game_matchups`, where a row carries two teams, it is the OFFENSIVE player's team (`off_team_id`) -- the defender is always the other side. In `game_report_spotlights`: the side ("home" / "away") of the spotlighted player's team. |
| `team_id` | Int64 | stats.nba.com team id (e.g. 1610612737 = Atlanta Hawks). |
| `player_id` | Int64 | stats.nba.com person id of the player (Int64); joins rosters, boxscores, game logs and pbp (`person_id`). |
| `player_first_name` | String | Spotlighted player's first name. |
| `player_last_name` | String | Spotlighted player's last name. |
| `player_jersey` | String | Spotlighted player's jersey number (text). |
| `player_position` | String | Spotlighted player's position. |
| `summary` | String | game_report_spotlights / game_report_moments: nba.com's one-sentence write-up of the spotlight or the moment. |
| `gravity_overall` | Float64 | Gravity spotlight: the player's game gravity score, overall. |
| `gravity_on_ball_perimeter` | Float64 | Gravity spotlight: gravity on the ball, on the perimeter. |
| `gravity_off_ball_perimeter` | Float64 | Gravity spotlight: gravity off the ball, on the perimeter. |
| `gravity_on_ball_interior` | Float64 | Gravity spotlight: gravity on the ball, in the interior. |
| `gravity_off_ball_interior` | Float64 | Gravity spotlight: gravity off the ball, in the interior. |
| `gravity_frames_total` | Int64 | Gravity spotlight: tracked frames behind the score. |
| `gravity_frames_on_ball` | Int64 | Gravity spotlight: tracked frames with the ball. |
| `gravity_heat_maps` | String | Gravity spotlight: the report's heat-map grids, as a JSON string. |
| `leverage_overall` | Float64 | Leverage spotlight: the player's game leverage, overall. |
| `leverage_shooting` | Float64 | Leverage spotlight: shooting component. |
| `leverage_creation` | Float64 | Leverage spotlight: creation component. |
| `leverage_on_ball_defense` | Float64 | Leverage spotlight: on-ball defense component. |
| `leverage_rebounding` | Float64 | Leverage spotlight: rebounding component. |
| `leverage_turnovers` | Float64 | Leverage spotlight: turnovers component. |
| `matchup_player_id` | Int64 | Defensive spotlight: person id of the offensive player the defender guarded most. |
| `matchup_player_first_name` | String | Defensive spotlight: that offensive player's first name. |
| `matchup_player_last_name` | String | Defensive spotlight: that offensive player's last name. |
| `matchup_team_id` | Int64 | Defensive spotlight: that offensive player's team id. |
| `matchup_time` | String | Defensive spotlight: time the defender spent on that player, "M:SS". |
| `total_defense_time` | String | Defensive spotlight: the defender's total time on defense, "MM:SS". |
| `matchup_player_points` | Int64 | Defensive spotlight: the offensive player's points off field goals in the matchup. |
| `matchup_team_points` | Int64 | Defensive spotlight: his team's points off field goals in the matchup. |
| `matchup_fgm` | Int64 | Defensive spotlight: field goals made in the matchup. |
| `matchup_fga` | Int64 | Defensive spotlight: field goals attempted in the matchup. |
| `matchup_fg_pct` | Float64 | Defensive spotlight: field-goal percentage in the matchup. |
| `matchup_fg3m` | Int64 | Defensive spotlight: threes made in the matchup. |
| `matchup_fg3a` | Int64 | Defensive spotlight: threes attempted in the matchup. |
| `matchup_fg3_pct` | Float64 | Defensive spotlight: three-point percentage in the matchup. |
| `matchup_assists` | Int64 | Assists by the offensive player while guarded by this defender. In `game_report_spotlights` (`defensive` rows): the same, for the defender's primary matchup. |

## Coverage

_Coverage is tracked per release asset on [`nba_stats_game_report_spotlights`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_report_spotlights)._
