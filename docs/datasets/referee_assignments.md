# `referee_assignments`

NBA Stats Referee Assignments from hoopR data repository — `official_nba_referee_assignments` (game-level).

Referee crews from official.nba.com's daily assignments: one row per official per game, for regular season, playoffs, play-in and NBA Cup final (`season_type_id`). `crew_position` is the league's order; it does not name the roles, but the first is the crew chief by custom, and a fourth is the alternate. A postponed game appears once, on the day it was played, and a game that was called off does not appear. The crew is the one announced that morning, so a late change can differ from `nba_stats_officials`, which has the officials of the box score. Match officials between the two by `official_id` first and then by name: a few carry another id there, most of them in 2015-16 and 2016-17, and a few another first name (Dan and Danny Crawford). `jersey_num` is null in 2015-16. The 12 games of 2019-04-03 are missing, because the league's file for that day holds the next day's crews. `game_id` is the zero-padded text id. Span 2015-12-02-present (END-year seasons: 2016 = 2015-16).

| | |
|---|---|
| **Builder** | [`python/nba_stats_34_referee_assignments_creation.py`](../../python/nba_stats_34_referee_assignments_creation.py) |
| **Release tag** | [`nba_stats_referee_assignments`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_referee_assignments) |
| **File stem** | `referee_assignments_{season}.{parquet,csv,rds}` |
| **Seasons built** | — |
| **Last published** | — (newest release asset) |
| **Tag created** | — |
| **Release assets** | — |

## Automation

`.github/workflows/daily_nba_stats.yml` — nightly reshape + publish from the raw store (capture runs in `hoopR-nba-stats-raw`; this repo makes no stats.nba.com calls). Runs `scripts/daily_nba_stats_python_processor.sh`; the stage-99 schedule master is restamped at the end of every run.

## Columns

| col_name | type | description |
|---|---|---|
| `season` | Int64 | Season the row belongs to, as the season's ENDING year Int (2024 = the 2023-24 season), matching the asset filename -- on the reshaped RELEASE assets (the 2026-08-13 republish moved every `nba_stats_*` asset onto END-year names) and on the stage-99 master artifacts committed to `nba_stats/` (`schedule_master`, `games_in_data_repo`; the span STRING "1996-97" they carried until 2026-09-30 is gone). `draft` and `draft_combine` are an Int in a second sense: the four-digit draft year (2003 = the June 2003 draft, which precedes the 2003-04 season). |
| `season_type_id` | String | Season-type digit: the 3rd character of game_id (and the leading digit of season_id). 1 = preseason, 2 = regular season, 3 = All-Star, 4 = playoffs, 5 = play-in, 6 = NBA Cup final, 9 = international. |
| `game_id` | String | stats.nba.com game id, zero-padded 10-char string ("0022300001"; the "00" prefix is the NBA league id, so the id must never round-trip through int). |
| `game_date` | Date | Game date as the source ships it (calendar date, US Eastern). |
| `home_team_id` | Int64 | stats.nba.com team id of the home team. |
| `away_team_id` | Int64 | stats.nba.com team id of the away team. |
| `home_team_abbr` | String | Home team tricode ("ATL"). |
| `away_team_abbr` | String | Away team tricode ("CLE"). |
| `crew_position` | Int64 | Place in the league's crew list, 1 to 4. The first is the crew chief by custom and the fourth the alternate; the source does not name the roles. |
| `official_id` | Int64 | stats.nba.com person id of the game official. |
| `official_name` | String | The official's full name. |
| `jersey_num` | String |  |

## Coverage

_Coverage is tracked per release asset on [`nba_stats_referee_assignments`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_referee_assignments)._
