# `game_rotations`

NBA Stats Game Rotations from hoopR data repository — `gamerotation` (game-level).

Player rotations from stats.nba.com `gamerotation`: one row per stint, the time from a player entering a game to leaving it, for regular season, playoffs, play-in and NBA Cup final (`season_type_id`). `in_time_real` and `out_time_real` are TENTHS OF A SECOND of game time since the tip: a quarter is 7,200, regulation ends at 28,800 and each overtime adds 3,000. `player_pts`, `pt_diff` and `usg_pct` are the player's points, his team's scoring margin and his usage share during the stint. `side` is `home` or `away`. `game_id` is the zero-padded text id; player and team ids are stats.nba.com ids (Int64). Filter on `rotation_complete` before adding stints up: it is false for about 1 team game in 220, where upstream's stints are missing, inverted or wrong and do not account for five players the whole game (rows kept as served). Where it is true, a player's stints match his box score minutes within two seconds in every game but 0022600009 and 0022600142. Points match the box score for over 99.9% of players, plus-minus for 97% to 99% depending on the season. No file for game 0022000832, and one team only for 0022600260. Span 2015-16-present (END-year seasons: 2016 = 2015-16); upstream answers empty for most earlier games.

| | |
|---|---|
| **Builder** | [`python/nba_stats_32_game_rotations_creation.py`](../../python/nba_stats_32_game_rotations_creation.py) |
| **Release tag** | [`nba_stats_game_rotations`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_rotations) |
| **File stem** | `game_rotations_{season}.{parquet,csv,rds}` |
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
| `team_id` | Int64 | stats.nba.com team id (e.g. 1610612737 = Atlanta Hawks). |
| `team_city` | String | Team city name. |
| `team_name` | String | Team nickname or full name as the source endpoint ships it. |
| `person_id` | Int64 | stats.nba.com person id of the player (or official) the row describes; the same id space as player_id. |
| `player_first` | String | Player's first name. |
| `player_last` | String | Player's last name. |
| `in_time_real` | Int64 | When the player came on, in tenths of a second of game time since the tip: a quarter is 7,200, regulation ends at 28,800 and each overtime adds 3,000. |
| `out_time_real` | Int64 | When the player went off, on the same clock as in_time_real. |
| `player_pts` | Int64 | Points the player scored during the stint. |
| `pt_diff` | Int64 | The player's team's points minus the opponent's during the stint. |
| `usg_pct` | Float64 |  |
| `season` | Int64 | Season the row belongs to, as the season's ENDING year Int (2024 = the 2023-24 season), matching the asset filename -- on the reshaped RELEASE assets (the 2026-08-13 republish moved every `nba_stats_*` asset onto END-year names) and on the stage-99 master artifacts committed to `nba_stats/` (`schedule_master`, `games_in_data_repo`; the span STRING "1996-97" they carried until 2026-09-30 is gone). `draft` and `draft_combine` are an Int in a second sense: the four-digit draft year (2003 = the June 2003 draft, which precedes the 2003-04 season). |
| `season_type_id` | String | Season-type digit: the 3rd character of game_id (and the leading digit of season_id). 1 = preseason, 2 = regular season, 3 = All-Star, 4 = playoffs, 5 = play-in, 6 = NBA Cup final, 9 = international. |
| `side` | String | Which side of the game the row's team was on: "home" or "away". In `game_matchups`, where a row carries two teams, it is the OFFENSIVE player's team (`off_team_id`) -- the defender is always the other side. In `game_report_spotlights`: the side ("home" / "away") of the spotlighted player's team. |
| `rotation_complete` | Boolean | Whether the team's stints in that game account for five players from the tip to the final buzzer. Leave a team's game out of minutes, points or lineups when it is false: the source's stints are missing, inverted or wrong. |

## Coverage

_Coverage is tracked per release asset on [`nba_stats_game_rotations`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_rotations)._
