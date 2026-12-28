# `handle_scores`

NBA Stats Handle Scores from hoopR data repository — `handlescore` (season-level).

From stats.nba.com `handlescore`, the endpoint behind nba.com's Inside the Game handle score page. One row per handle (a ball-handler's possession segment): game, period and clock, handle score, dribbles and moves, distance and speed, defender distance, and the clip (`video_*` URLs). `season_type` is `regular-season` or `playoffs` (`playin` / `ist` when captured). Only handles scoring 60 or more are served. `game_id` is the zero-padded text id. Ids are stats.nba.com ids (`player_id` / `team_id` Int64). Span 2025-26-present; nba.com serves no earlier season (HTTP 500). Seasons are END years (2026 = 2025-26).

| | |
|---|---|
| **Builder** | [`python/nba_stats_25_handle_scores_creation.py`](../../python/nba_stats_25_handle_scores_creation.py) |
| **Release tag** | [`nba_stats_handle_scores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_handle_scores) |
| **File stem** | `handle_scores_{season}.{parquet,csv,rds}` |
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
| `season_type` | String | Season type the capture was made under, as the raw store's slug (`regular-season`, `playoffs`, and `playin` / `ist` where an endpoint captures them). Empty on `rosters` and `coaches`, which are captured per team and have no season type; copies downloaded before December 28, 2026 repeat `team_id` here. |
| `game_id` | String | stats.nba.com game id, zero-padded 10-char string ("0022300001"; the "00" prefix is the NBA league id, so the id must never round-trip through int). |
| `game_date` | Date | Game date as the source ships it (calendar date, US Eastern). |
| `home_team_id` | Int64 | stats.nba.com team id of the home team. |
| `home_team_city` | String | Home team city. |
| `home_team_name` | String | Home team nickname. |
| `home_team_abbreviation` | String |  |
| `away_team_id` | Int64 | stats.nba.com team id of the away team. |
| `away_team_city` | String | Away team city. |
| `away_team_name` | String | Away team nickname. |
| `away_team_abbreviation` | String |  |
| `period` | Int64 | Period number (1-4; 5+ = overtime). |
| `possession` | Int64 | Possession number within the game, as nba.com numbers it. |
| `start_game_clock` | String | Game clock (period time left, "M:SS") when the handle starts. |
| `end_game_clock` | String | Game clock (period time left, "M:SS") when the handle ends. |
| `player_id` | Int64 | stats.nba.com person id of the player (Int64); joins rosters, boxscores, game logs and pbp (`person_id`). |
| `player_name` | String | Player display name as the stats API ships it ("LeBron James"). |
| `team_id` | Int64 | stats.nba.com team id (e.g. 1610612737 = Atlanta Hawks). |
| `team_city` | String | Team city name. |
| `team_name` | String | Team nickname or full name as the source endpoint ships it. |
| `team_abbreviation` | String | Three-letter team code ("ATL"). |
| `handle_score` | Float64 | nba.com handle score of one handle (a ball-handler's possession segment); the endpoint serves only handles scoring 60 or more. |
| `dribbles` | Int64 | Dribbles in the handle. |
| `through_legs_count` | Int64 | Through-the-legs dribbles in the handle. |
| `behind_back_count` | Int64 | Behind-the-back dribbles in the handle. |
| `hand_switch_count` | Int64 | Hand switches in the handle. |
| `total_maneuvers` | Int64 | Total dribble maneuvers nba.com counts in the handle. |
| `spin_count` | Int64 | Spin moves in the handle. |
| `total_distance` | Float64 |  |
| `max_speed` | Float64 |  |
| `start_distance_to_basket` | Float64 | Ball handler's distance from the basket when the handle starts. |
| `end_distance_to_basket` | Float64 | Ball handler's distance from the basket when the handle ends. |
| `net_distance_change` | Float64 | Net change in the ball handler's distance to the basket over the handle. |
| `avg_primary_defender_distance` | Float64 | Mean distance of the primary defender during the handle. |
| `defender_on_ground` | Boolean |  |
| `video_guid` | String | nba.com clip id of the handle; the other `video_*` columns are the clip's MP4 / HLS / thumbnail / caption URLs and `video_duration` its length (ms). |
| `video_small_url` | String |  |
| `video_med_url` | String |  |
| `video_large_url` | String |  |
| `video_duration` | Int64 |  |
| `video_small_thumb` | String |  |
| `video_med_thumb` | String |  |
| `video_large_thumb` | String |  |
| `video_vtt` | String |  |
| `video_scc` | String |  |
| `video_srt` | String |  |
| `video_small_hls_url` | String |  |
| `video_med_hls_url` | String |  |
| `video_large_hls_url` | String |  |
| `video_playlist` | String |  |

## Coverage

_Coverage is tracked per release asset on [`nba_stats_handle_scores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_handle_scores)._
