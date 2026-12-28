# `leverage`

NBA Stats Leverage Leaders from hoopR data repository — `leverageleaders` (season-level).

From stats.nba.com `leverageleaders`, the endpoint behind nba.com's Inside the Game leverage page. One row per qualified player per season type: leverage overall (`full`), offense, defense and the shooting, creation, turnover, rebounding and on-ball-defense components; `minutes` and the box columns (`pts`, `reb`, `ast`, ...) are per-game averages. `season_type` is `regular-season` or `playoffs` (`playin` / `ist` when captured). The endpoint filters to qualified players server-side and no parameter lifts it (the 2025-26 regular-season rows bottom out at GP 57 and 8.5 MPG; the playoff bar is lower), so a player missing here was below the bar, not untracked. Ids are stats.nba.com ids (`player_id` / `team_id` Int64). Span 2025-26-present; nba.com serves no earlier season (HTTP 500). Seasons are END years (2026 = 2025-26).

| | |
|---|---|
| **Builder** | [`python/nba_stats_23_leverage_creation.py`](../../python/nba_stats_23_leverage_creation.py) |
| **Release tag** | [`nba_stats_leverage`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_leverage) |
| **File stem** | `leverage_{season}.{parquet,csv,rds}` |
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
| `team_id` | Int64 | stats.nba.com team id (e.g. 1610612737 = Atlanta Hawks). |
| `team_abbreviation` | String | Three-letter team code ("ATL"). |
| `team_name` | String | Team nickname or full name as the source endpoint ships it. |
| `team_city` | String | Team city name. |
| `offense` | Float64 | Leverage on offense. |
| `defense` | Float64 | Leverage on defense. |
| `full` | Float64 | Leverage overall (nba.com's FULL, the headline leverage number). |
| `shooting` | Float64 | Leverage from shooting. |
| `turnovers` | Float64 |  |
| `rebounds` | Float64 | Leverage from rebounding. |
| `creation` | Float64 | Leverage from shot creation. |
| `on_ball_def` | Float64 | Leverage from on-ball defense. |
| `games_played` | Int64 | Games the player appeared in, in this season type. |
| `minutes` | Float64 | Minutes played: "MM:SS" text in the box scores and `game_hustle`; a number in `gravity` and `leverage`, per game. |
| `pts` | Float64 | Points. |
| `reb` | Float64 | Total rebounds. |
| `ast` | Float64 | Assists. |

## Coverage

_Coverage is tracked per release asset on [`nba_stats_leverage`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_leverage)._
