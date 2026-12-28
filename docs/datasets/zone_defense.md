# `zone_defense`

NBA Stats Team Zone Defense from hoopR data repository — `zonedefenseteamleaders` (season-level).

From stats.nba.com `zonedefenseteamleaders`, the endpoint behind nba.com's Inside the Game team zone defense page. One row per team per season type per `type`: `defense` is the team playing zone, `offense` the team facing one -- possessions, zone share, points per possession and the zone vs man shot mix, turnover, rebound and FG% splits, with ranks. `season_type` is `regular-season` or `playoffs` (`playin` / `ist` when captured). Every participating team is listed (30 in the regular season, the playoff teams in the playoffs). Ids are stats.nba.com ids (`player_id` / `team_id` Int64). Span 2025-26-present; nba.com serves no earlier season (HTTP 500). Seasons are END years (2026 = 2025-26).

| | |
|---|---|
| **Builder** | [`python/nba_stats_24_zone_defense_creation.py`](../../python/nba_stats_24_zone_defense_creation.py) |
| **Release tag** | [`nba_stats_zone_defense`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_zone_defense) |
| **File stem** | `zone_defense_{season}.{parquet,csv,rds}` |
| **Seasons built** | — |
| **Last published** | 2026-12-15 (newest release asset) |
| **Tag created** | 2026-12-07 |
| **Release assets** | 8 |

## Automation

`.github/workflows/daily_nba_stats.yml` — nightly reshape + publish from the raw store (capture runs in `hoopR-nba-stats-raw`; this repo makes no stats.nba.com calls). Runs `scripts/daily_nba_stats_python_processor.sh`; the stage-99 schedule master is restamped at the end of every run.

## Columns

| col_name | type | description |
|---|---|---|
| `season` | Int64 | Season the row belongs to, as the season's ENDING year Int (2024 = the 2023-24 season), matching the asset filename -- on the reshaped RELEASE assets (the 2026-08-13 republish moved every `nba_stats_*` asset onto END-year names) and on the stage-99 master artifacts committed to `nba_stats/` (`schedule_master`, `games_in_data_repo`; the span STRING "1996-97" they carried until 2026-09-30 is gone). `draft` and `draft_combine` are an Int in a second sense: the four-digit draft year (2003 = the June 2003 draft, which precedes the 2003-04 season). |
| `season_type` | String | Season type the capture was made under, as the raw store's slug (`regular-season`, `playoffs`, and `playin` / `ist` where an endpoint captures them). Empty on `rosters` and `coaches`, which are captured per team and have no season type; copies downloaded before December 28, 2026 repeat `team_id` here. |
| `type` | String | zone_defense only: "defense" = the team playing zone defense, "offense" = the team on offense against a zone. Each participating team appears once per type (30 in the regular season, the playoff teams in the playoffs). `l2m`: the kind of foul, turnover or violation (SHOOTING, LOOSE BALL), the part of call_type after the colon. |
| `team_id` | Int64 | stats.nba.com team id (e.g. 1610612737 = Atlanta Hawks). |
| `team_city` | String | Team city name. |
| `team_name` | String | Team nickname or full name as the source endpoint ships it. |
| `team_abbreviation` | String | Three-letter team code ("ATL"). |
| `gp` | Int64 |  |
| `poss` | Int64 | Possessions. On team_strength, the team's offensive possessions counted from the v3 possession rows; elsewhere stats.nba.com's own count. |
| `poss_zone` | Int64 | Possessions in zone (the team playing zone when `type` is defense, facing one when offense). |
| `pct_poss_zone` | Float64 | Share of the team's possessions in zone (`poss_zone` / `poss`). |
| `poss_zone_pts` | Int64 | Points scored on the zone possessions. |
| `pts_per_poss_zone` | Float64 | Points per possession on zone possessions (`_no_zone` for man). |
| `pct_fga_2pt_zone` | Float64 |  |
| `pct_fga_3pt_zone` | Float64 |  |
| `pct_tov_zone` | Float64 |  |
| `dreb_pct_zone` | Float64 |  |
| `oreb_pct_zone` | Float64 |  |
| `fg_pct_zone` | Float64 |  |
| `fg3_pct_zone` | Float64 |  |
| `pct_poss_no_zone` | Float64 |  |
| `pts_per_poss_no_zone` | Float64 |  |
| `pct_fga_2pt_no_zone` | Float64 |  |
| `pct_fga_3pt_no_zone` | Float64 |  |
| `pct_tov_no_zone` | Float64 |  |
| `dreb_pct_no_zone` | Float64 |  |
| `oreb_pct_no_zone` | Float64 |  |
| `fg_pct_no_zone` | Float64 |  |
| `fg3_pct_no_zone` | Float64 |  |
| `gp_rank` | Int64 |  |
| `pct_poss_zone_rank` | Int64 | Rank of `pct_poss_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `pts_per_poss_zone_rank` | Int64 | Rank of `pts_per_poss_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `pct_fga_2pt_zone_rank` | Int64 | Rank of `pct_fga_2pt_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `pct_fga_3pt_zone_rank` | Int64 | Rank of `pct_fga_3pt_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `pct_tov_zone_rank` | Int64 | Rank of `pct_tov_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `dreb_pct_zone_rank` | Int64 | Rank of `dreb_pct_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `oreb_pct_zone_rank` | Int64 | Rank of `oreb_pct_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `fg_pct_zone_rank` | Int64 | Rank of `fg_pct_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `fg3_pct_zone_rank` | Int64 | Rank of `fg3_pct_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `pct_poss_no_zone_rank` | Int64 | Rank of `pct_poss_no_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `pts_per_poss_no_zone_rank` | Int64 | Rank of `pts_per_poss_no_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `pct_fga_2pt_no_zone_rank` | Int64 | Rank of `pct_fga_2pt_no_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `pct_fga_3pt_no_zone_rank` | Int64 | Rank of `pct_fga_3pt_no_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `pct_tov_no_zone_rank` | Int64 | Rank of `pct_tov_no_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `dreb_pct_no_zone_rank` | Int64 | Rank of `dreb_pct_no_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `oreb_pct_no_zone_rank` | Int64 | Rank of `oreb_pct_no_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `fg_pct_no_zone_rank` | Int64 | Rank of `fg_pct_no_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |
| `fg3_pct_no_zone_rank` | Int64 | Rank of `fg3_pct_no_zone` among the endpoint's rows of the same season type (and `type`), 1 = the highest value. |

## Coverage

_Coverage is tracked per release asset on [`nba_stats_zone_defense`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_zone_defense)._
