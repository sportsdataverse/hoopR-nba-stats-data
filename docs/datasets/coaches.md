# `coaches`

NBA Stats Coaches from hoopR data repository — `commonteamroster` (season-level).

Historical coaching-staff snapshots from stats.nba.com `commonteamroster`, not a game-by-game record of who coached the season. The staff reflects the last capture of the requested season, which for completed seasons was taken after the season and can include hires for the next season (for example, Ime Udoka in Boston's 2021 file). Asset names and the `season` column still use the requested season's END year. Do not attribute games or wins to coaches from these rows alone; see the [coach-season reconstruction](https://github.com/sportsdataverse/sportsdataverse-py/blob/main/sportsdataverse/nba/nba_coach_seasons.py) for a documented approach and its coverage limits.

| | |
|---|---|
| **Builder** | [`python/nba_stats_06_coaches_creation.py`](../../python/nba_stats_06_coaches_creation.py) |
| **Release tag** | [`nba_stats_coaches`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_coaches) |
| **File stem** | `coaches_{season}.{parquet,csv,rds}` |
| **Seasons built** | — |
| **Last published** | 2026-12-04 (newest release asset) |
| **Tag created** | 2026-07-24 |
| **Release assets** | 97 |

## Automation

`.github/workflows/daily_nba_stats.yml` — nightly reshape + publish from the raw store (capture runs in `hoopR-nba-stats-raw`; this repo makes no stats.nba.com calls). Runs `scripts/daily_nba_stats_python_processor.sh`; the stage-99 schedule master is restamped at the end of every run.

## Columns

| col_name | type | description |
|---|---|---|
| `team_id` | Int64 | stats.nba.com team id (e.g. 1610612737 = Atlanta Hawks). |
| `season` | Int64 | Season the row belongs to, as the season's ENDING year Int (2024 = the 2023-24 season), matching the asset filename -- on the reshaped RELEASE assets (the 2026-08-13 republish moved every `nba_stats_*` asset onto END-year names) and on the stage-99 master artifacts committed to `nba_stats/` (`schedule_master`, `games_in_data_repo`; the span STRING "1996-97" they carried until 2026-09-30 is gone). `draft` and `draft_combine` are an Int in a second sense: the four-digit draft year (2003 = the June 2003 draft, which precedes the 2003-04 season). |
| `coach_id` | Int64 |  |
| `first_name` | String |  |
| `last_name` | String |  |
| `coach_name` | String |  |
| `is_assistant` | Int64 |  |
| `coach_type` | String |  |
| `sort_sequence` | Int64 |  |
| `sub_sort_sequence` | Int64 |  |
| `season_type` | String | Season type the capture was made under, as the raw store's slug (`regular-season`, `playoffs`, and `playin` / `ist` where an endpoint captures them). Empty on `rosters` and `coaches`, which are captured per team and have no season type; copies downloaded before December 28, 2026 repeat `team_id` here. |

## Coverage

_Coverage is tracked per release asset on [`nba_stats_coaches`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_coaches)._

**1999-2000 (END-year 2000) lists head coaches only, and comes from Wikipedia.** stats.nba.com answers that season with
the 2010-11 staffs, so the file is built from
[`coaches_2000.csv`](../../python/nba_data_build/data/README.md) and shared under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). A team that changed coaches has one row per coach.
