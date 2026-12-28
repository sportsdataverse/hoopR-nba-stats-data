# `shot_quality`

NBA Stats Shot Quality Leaders from hoopR data repository — `shotqualityleaders` (season-level).

From stats.nba.com `shotqualityleaders`, the endpoint behind nba.com's Inside the Game shot difficulty page. One row per qualified shooter per season type: average shot quality (all, made, missed; 2PT and 3PT), FG% above expected, defender distance, hand height and pressure, with the league rank of each. `season_type` is `regular-season` or `playoffs` (`playin` / `ist` when captured). The endpoint filters to qualified players server-side and no parameter lifts it (the 2025-26 regular-season rows bottom out at FGA 455; the playoff bar is lower), so a player missing here was below the bar, not untracked. Ids are stats.nba.com ids (`player_id` / `team_id` Int64). Span 2025-26-present; nba.com serves no earlier season (HTTP 500). Seasons are END years (2026 = 2025-26).

| | |
|---|---|
| **Builder** | [`python/nba_stats_21_shot_quality_creation.py`](../../python/nba_stats_21_shot_quality_creation.py) |
| **Release tag** | [`nba_stats_shot_quality`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_shot_quality) |
| **File stem** | `shot_quality_{season}.{parquet,csv,rds}` |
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
| `player_id` | Int64 | stats.nba.com person id of the player (Int64); joins rosters, boxscores, game logs and pbp (`person_id`). |
| `first_name` | String |  |
| `last_name` | String |  |
| `player_name` | String | Player display name as the stats API ships it ("LeBron James"). |
| `jersey_num` | String |  |
| `position` | String |  |
| `team_id` | Int64 | stats.nba.com team id (e.g. 1610612737 = Atlanta Hawks). |
| `team_city` | String | Team city name. |
| `team_name` | String | Team nickname or full name as the source endpoint ships it. |
| `team_abbreviation` | String | Three-letter team code ("ATL"). |
| `avg_shot_quality` | Float64 | Mean expected field-goal percentage of the player's shot attempts (nba.com's shot quality model), all attempts; `_2pt` / `_3pt` split by shot value and `avg_made_` / `avg_missed_` by result. |
| `avg_made_shot_quality` | Float64 |  |
| `avg_missed_shot_quality` | Float64 |  |
| `min_shot_quality_on_make` | Float64 | Lowest shot quality among the player's made shots. |
| `avg_shot_quality_2pt` | Float64 |  |
| `avg_made_shot_quality_2pt` | Float64 |  |
| `avg_missed_shot_quality_2pt` | Float64 |  |
| `avg_shot_quality_3pt` | Float64 |  |
| `avg_made_shot_quality_3pt` | Float64 |  |
| `avg_missed_shot_quality_3pt` | Float64 |  |
| `fg2m` | Int64 |  |
| `fg2m_rank` | Int64 | Meant as the rank of `fg2m` (1 = the highest), but nba.com fills the playoff rows with the `fg2a` rank (equal to `fg2a_rank` on all 71 2025-26 playoff rows); rank `fg2m` yourself for playoff rows. |
| `fg2a` | Int64 |  |
| `fg2a_rank` | Int64 | Rank of `fg2a` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `fg3m` | Int64 | Three-point field goals made. |
| `fg3m_rank` | Int64 |  |
| `fg3a` | Int64 | Three-point field goals attempted. |
| `fg3a_rank` | Int64 |  |
| `fgm` | Int64 | Field goals made. |
| `fgm_rank` | Int64 |  |
| `fga` | Int64 | Field goals attempted. |
| `fga_rank` | Int64 |  |
| `fg_pct` | Float64 | Field-goal percentage (0-1). |
| `fg_pct_above_expected` | Float64 | Actual FG% minus the mean shot quality (expected FG%); positive = making more than the shots' difficulty predicts. `fg3_pct_above_expected` for threes. |
| `fg3_pct` | Float64 | Three-point percentage (0-1). |
| `fg3_pct_above_expected` | Float64 |  |
| `avg_defensive_hand_height` | Float64 |  |
| `avg_defender_ball_distance` | Float64 |  |
| `avg_shooter_speed` | Float64 |  |
| `avg_rotation_degrees` | Float64 | Mean shooter rotation (degrees). 0.0 on every 2025-26 row: nba.com does not fill it yet, so `avg_rotation_degrees_rank` is 1 for everyone. |
| `avg_defender_pressure_score` | Float64 | Mean defender pressure score on the player's attempts. |
| `avg_shot_quality_rank` | Int64 | Rank of `avg_shot_quality` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `avg_made_shot_quality_rank` | Int64 | Rank of `avg_made_shot_quality` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `avg_missed_shot_quality_rank` | Int64 | Rank of `avg_missed_shot_quality` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `min_shot_quality_on_make_rank` | Int64 | Rank of `min_shot_quality_on_make` among the endpoint's rows of the same season type (and `type`), 1 = the LOWEST value. |
| `avg_shot_quality_2pt_rank` | Int64 | Rank of `avg_shot_quality_2pt` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `avg_made_shot_quality_2pt_rank` | Int64 | Rank of `avg_made_shot_quality_2pt` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `avg_missed_shot_quality_2pt_rank` | Int64 | Rank of `avg_missed_shot_quality_2pt` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `avg_shot_quality_3pt_rank` | Int64 | Rank of `avg_shot_quality_3pt` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `avg_made_shot_quality_3pt_rank` | Int64 | Rank of `avg_made_shot_quality_3pt` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `avg_missed_shot_quality_3pt_rank` | Int64 | Rank of `avg_missed_shot_quality_3pt` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `fg_pct_rank` | Int64 |  |
| `fg_pct_above_expected_rank` | Int64 | Rank of `fg_pct_above_expected` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `fg3_pct_rank` | Int64 |  |
| `fg3_pct_above_expected_rank` | Int64 | Rank of `fg3_pct_above_expected` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `avg_defensive_hand_height_rank` | Int64 | Rank of `avg_defensive_hand_height` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `avg_defender_ball_distance_rank` | Int64 | Rank of `avg_defender_ball_distance` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `avg_shooter_speed_rank` | Int64 | Rank of `avg_shooter_speed` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `avg_rotation_degrees_rank` | Int64 | Rank of `avg_rotation_degrees` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `avg_defender_pressure_score_rank` | Int64 | Rank of `avg_defender_pressure_score` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |

## Coverage

_Coverage is tracked per release asset on [`nba_stats_shot_quality`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_shot_quality)._
