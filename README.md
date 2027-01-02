# **hoopR-nba-stats-data** <a href='https://hoopR.sportsdataverse.org/'><img alt="hoopR hex logo" src='https://raw.githubusercontent.com/sportsdataverse/hoopR/main/logo.png' align="right" width="20%" min-width="100px"/></a>

**Season-level stats.nba.com data (play-by-play, possessions, shots, box scores, tracking and player ratings), rebuilt daily in season and read by the `hoopR` R package and `sportsdataverse` for Python.**

<!-- badges: start -->

[![daily build](https://img.shields.io/github/actions/workflow/status/sportsdataverse/hoopR-nba-stats-data/daily_nba_stats.yml?branch=main&label=daily%20build&logo=github&style=for-the-badge)](https://github.com/sportsdataverse/hoopR-nba-stats-data/actions/workflows/daily_nba_stats.yml?query=branch%3Amain)
[![tests](https://img.shields.io/github/actions/workflow/status/sportsdataverse/hoopR-nba-stats-data/tests.yml?branch=main&label=tests&logo=github&style=for-the-badge)](https://github.com/sportsdataverse/hoopR-nba-stats-data/actions/workflows/tests.yml?query=branch%3Amain)
[![orphan scripts](https://img.shields.io/github/actions/workflow/status/sportsdataverse/hoopR-nba-stats-data/orphan_scripts.yml?branch=main&label=orphan%20scripts&logo=github&style=for-the-badge)](https://github.com/sportsdataverse/hoopR-nba-stats-data/actions/workflows/orphan_scripts.yml?query=branch%3Amain)
[![License: CC BY 4.0](https://img.shields.io/badge/License-CC%20BY%204.0-blue.svg?style=for-the-badge)](https://github.com/sportsdataverse/hoopR-nba-stats-data/blob/main/LICENSE)
[![Contributors](https://img.shields.io/github/contributors/sportsdataverse/hoopR-nba-stats-data?style=for-the-badge)](https://github.com/sportsdataverse/hoopR-nba-stats-data/graphs/contributors)
[![GitHub stars](https://img.shields.io/github/stars/sportsdataverse/hoopR-nba-stats-data?logo=github&style=for-the-badge)](https://github.com/sportsdataverse/hoopR-nba-stats-data)
[![X Follow](https://img.shields.io/twitter/follow/SportsDataverse?color=blue&label=%40SportsDataverse&logo=x&style=for-the-badge)](https://x.com/SportsDataverse)

<!-- badges: end -->

## **hoopR NBA Stats workflow diagram**

[`hoopR-nba-stats-raw`](https://github.com/sportsdataverse/hoopR-nba-stats-raw) stores what stats.nba.com returns. This repository
compiles those files into one table per season and publishes them as GitHub releases on [`sportsdataverse-data`](https://github.com/sportsdataverse/sportsdataverse-data/releases). The league dashboards are fetched from stats.nba.com directly.

```mermaid
  graph LR;
    S[stats.nba.com]-->A[hoopR-nba-stats-raw];
    A[hoopR-nba-stats-raw]-->B[hoopR-nba-stats-data];
    A[hoopR-nba-stats-raw]-->D[nba-stats-raw-json season bundles];
    B[hoopR-nba-stats-data]-->C1[nba_stats_schedules];
    B[hoopR-nba-stats-data]-->C2[nba_stats_pbp];
    B[hoopR-nba-stats-data]-->C3[nba_stats_possessions];
    B[hoopR-nba-stats-data]-->C4[nba_stats_game_lineups];
    B[hoopR-nba-stats-data]-->C5[nba_stats_lineups];
    B[hoopR-nba-stats-data]-->C6[nba_stats_shots];
    B[hoopR-nba-stats-data]-->C7[nba_stats_player_boxscores];
    B[hoopR-nba-stats-data]-->C8[nba_stats_team_boxscores];
    B[hoopR-nba-stats-data]-->C9[nba_stats_player_game_logs];
    B[hoopR-nba-stats-data]-->C10[nba_stats_player_season_stats];
    B[hoopR-nba-stats-data]-->C11[nba_stats_team_season_stats];
    B[hoopR-nba-stats-data]-->C12[nba_stats_game_rosters];
    B[hoopR-nba-stats-data]-->C13[nba_stats_rosters];
    B[hoopR-nba-stats-data]-->C14[nba_stats_standings];
    B[hoopR-nba-stats-data]-->C15[nba_stats_officials];
    B[hoopR-nba-stats-data]-->C16[nba_stats_coaches];
    B[hoopR-nba-stats-data]-->C17[nba_stats_draft];
    B[hoopR-nba-stats-data]-->C18[nba_stats_leaguedash];
    B[hoopR-nba-stats-data]-->C19[nba_stats_shot_quality];
    B[hoopR-nba-stats-data]-->C20[nba_stats_gravity];
    B[hoopR-nba-stats-data]-->C21[nba_stats_leverage];
    B[hoopR-nba-stats-data]-->C22[nba_stats_zone_defense];
    B[hoopR-nba-stats-data]-->C23[nba_stats_handle_scores];
    B[hoopR-nba-stats-data]-->C24[nba_stats_dunk_scores];
```

```mermaid
flowchart TB;
    subgraph A[hoopR-nba-stats-raw];
        direction TB;
        A0[scripts/daily_refresh.sh]-->A1[python/nba_stats_01_season_endpoints.py];
        A1[python/nba_stats_01_season_endpoints.py]-->A2[python/nba_stats_02_game_endpoints.py];
        A2[python/nba_stats_02_game_endpoints.py]-->A3[python/nba_stats_03_period_boxscores.py];
        A3[python/nba_stats_03_period_boxscores.py]-->A4[python/nba_stats_10_leaguegamelog_player_topup.py];
        A4[python/nba_stats_10_leaguegamelog_player_topup.py]-->A5[python/nba_stats_20_refill_empty.py];
        A5[python/nba_stats_20_refill_empty.py]-->A6[python/nba_stats_99_schedule_master_creation.py];
        A6[python/nba_stats_99_schedule_master_creation.py]-->A7[ops/publish_season_bundles.sh];
    end;

    subgraph B[hoopR-nba-stats-data];
        direction TB;
        B0[scripts/daily_nba_stats_python_processor.sh]-->B1[python/nba_data_build/reshape];
        B1[python/nba_data_build/reshape]-->B2[python/nba_stats_99_schedule_master_creation.py];
        B2[python/nba_stats_99_schedule_master_creation.py]-->B3[python/nba_data_build/master.py];
    end;

    subgraph C[sportsdataverse-data Releases];
        direction TB;
        C1[nba_stats_schedules];
        C2[nba_stats_pbp];
        C3[nba_stats_possessions];
        C4[nba_stats_game_lineups];
        C5[nba_stats_lineups];
        C6[nba_stats_shots];
        C7[nba_stats_player_boxscores];
        C8[nba_stats_team_boxscores];
        C9[nba_stats_player_game_logs];
        C10[nba_stats_player_season_stats];
        C11[nba_stats_team_season_stats];
        C12[nba_stats_game_rosters];
        C13[nba_stats_rosters];
        C14[nba_stats_standings];
        C15[nba_stats_officials];
        C16[nba_stats_coaches];
        C17[nba_stats_draft];
        C18[nba_stats_leaguedash];
        C19[nba_stats_shot_quality];
        C20[nba_stats_gravity];
        C21[nba_stats_leverage];
        C22[nba_stats_zone_defense];
        C23[nba_stats_handle_scores];
        C24[nba_stats_dunk_scores];
    end;

    A-->B;
    B-->C;
```

`scripts/daily_refresh.sh` (raw) and
`scripts/daily_nba_stats_python_processor.sh` (data) are the drivers; the raw side
also publishes whole-season JSON bundles to its own `nba-stats-raw-json` release.
Stage numbers are intended build order, not run order.

## **What it produces**

Each release holds its files as `parquet` plus, for most datasets, `rds` and `csv`. The `parquet` files of the stats datasets are also
committed here under `nba_stats/<dataset>/parquet/`; several model outputs are in the releases only. A season is the year it ends in: 2027 is 2026-27.

| Release tag | What it holds | Seasons | R | Python |
|---|---|---|---|---|
| [`nba_stats_schedules`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_schedules) | One row per game: date, teams, venue, score and status | 1997 to current | `load_nba_stats_schedule()` | `load_nba_stats_schedules()` |
| [`nba_stats_pbp`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_pbp) | Every play, with score and clock | 1997 to current | `load_nba_stats_pbp()` | `load_nba_stats_pbp()` |
| [`nba_stats_possessions`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_possessions) | One row per possession | 1997 to current | `load_nba_stats_possessions()` | `load_nba_stats_possessions()` |
| [`nba_stats_game_lineups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_lineups) | Five-player lineups on the floor in each game | 1997 to current | `load_nba_stats_game_lineups()` | `load_nba_stats_game_lineups()` |
| [`nba_stats_player_boxscores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_player_boxscores) | One row per player per game | 1994 to current | `load_nba_stats_player_boxscores()` | `load_nba_stats_player_boxscores()` |
| [`nba_stats_team_boxscores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_team_boxscores) | One row per team per game | 1994 to current | `load_nba_stats_team_boxscores()` | `load_nba_stats_team_boxscores()` |
| [`nba_stats_player_game_logs`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_player_game_logs) | Player game logs | 1997 to current | `load_nba_stats_player_game_logs()` | `load_nba_stats_player_game_logs()` |
| [`nba_stats_team_game_logs`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_team_game_logs) | Team game logs | 1997 to current | `load_nba_stats_team_game_logs()` | `load_nba_stats_team_game_logs()` |
| [`nba_stats_player_season_stats`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_player_season_stats) | Season statistics by player | 1997 to current | `load_nba_stats_player_season_stats()` | `load_nba_stats_player_season_stats()` |
| [`nba_stats_team_season_stats`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_team_season_stats) | Season statistics by team | 1997 to current | `load_nba_stats_team_season_stats()` | `load_nba_stats_team_season_stats()` |
| [`nba_stats_lineups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_lineups) | Season totals for each five-player lineup | 2008 to current | `load_nba_stats_lineups()` | `load_nba_stats_lineups()` |
| [`nba_stats_leaguedash`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_leaguedash) | League dashboard tables, by season type and per-game mode | 1996 to current | `load_nba_stats_leaguedash()` | — |
| [`nba_stats_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_rosters) | Team rosters | 1997 to current | `load_nba_stats_rosters()` | `load_nba_stats_rosters()` |
| [`nba_stats_game_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_rosters) | Who was on each team's roster for each game | 1997 to current | `load_nba_stats_game_rosters()` | `load_nba_stats_game_rosters()` |
| [`nba_stats_coaches`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_coaches) | Coaching staffs | 1997 to current | `load_nba_stats_coaches()` | `load_nba_stats_coaches()` |
| [`nba_stats_standings`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_standings) | Season standings | 1997 to current | `load_nba_stats_standings()` | `load_nba_stats_standings()` |
| [`nba_stats_officials`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_officials) | The officials who worked each game | 1997 to current | `load_nba_stats_officials()` | `load_nba_stats_officials()` |
| [`nba_stats_draft`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_draft) | Draft picks | 1997 to current | `load_nba_stats_draft()` | `load_nba_stats_draft()` |
| [`nba_stats_draft_combine`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_draft_combine) | Draft combine measurements and drills | 2001 to current | — | — |
| [`nbagl_stats_referee_assignments`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nbagl_stats_referee_assignments) | G League referee crews by game | 2018 to current | — | `load_nbagl_stats_referee_assignments()` |
| [`nba_stats_transactions`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_transactions) | Signings, waivers, trades and waiver claims, from the league's own log | 2016 to current | — | `load_nba_stats_transactions()` |
| [`nbagl_stats_transactions`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nbagl_stats_transactions) | G League assignments, recalls, call-ups, two-way signings, trades and waivers | 2022 to current | — | `load_nbagl_stats_transactions()` |
| [`wnba_stats_transactions`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/wnba_stats_transactions) | WNBA signings, waivers, trades, drafts, suspensions and activations | 2026 to current | — | `load_wnba_stats_transactions()` |
| [`nba_stats_shots`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_shots) | Every shot, with its location | 1997 to current | `load_nba_stats_shots()` | `load_nba_stats_shots()` |
| [`nba_stats_shooting`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_shooting) | Shooting tables | 1997 to current | `load_nba_stats_shooting()` | — |
| [`nba_stats_rolling_windows`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_rolling_windows) | Each shooter's last 50 and 200 attempts against the ones before | 1997 to current | `load_nba_stats_rolling_windows()` | `load_nba_stats_rolling_windows()` |
| [`nba_stats_metric_curves`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_metric_curves) | Field-goal percentage by shot distance, for the league, teams and shooters | 1997 to current | `load_nba_stats_metric_curves()` | `load_nba_stats_metric_curves()` |
| [`nba_stats_matchups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_matchups) | Season totals for each scorer and defender pair | 2018 to current | `load_nba_stats_matchups()`, `load_nba_stats_matchups_rollup()` | — |
| [`nba_stats_game_matchups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_matchups) | Scorer and defender pairs in each game | 2018 to current | `load_nba_stats_game_matchups()` | `load_nba_stats_game_matchups()` |
| [`nba_stats_hustle`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_hustle) | Season hustle statistics | 2016 to current | `load_nba_stats_hustle_player()`, `load_nba_stats_hustle_team()` | — |
| [`nba_stats_game_hustle`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_hustle) | Hustle statistics by player and game | 2016 to current | — | — |
| [`nba_stats_synergy`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_synergy) | Play-type tables | 2016 to current | `load_nba_stats_synergy()` | — |
| [`nba_stats_injury_report`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_injury_report) | The league's official injury reports | 2019 to current | `load_nba_stats_injury_report()` | `load_nba_stats_injury_report()` |
| [`nba_stats_team_strength`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_team_strength) | Adjusted ratings, schedule strength, pace and four factors by team | 1997 to current | `load_nba_stats_team_strength()` | `load_nba_stats_team_strength()` |
| [`nba_stats_shot_quality`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_shot_quality) | NBA.com shot quality leaders | 2026 to current | `load_nba_stats_shot_quality()` | `load_nba_stats_shot_quality()` |
| [`nba_stats_gravity`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_gravity) | NBA.com gravity leaders | 2026 to current | — | — |
| [`nba_stats_leverage`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_leverage) | NBA.com leverage leaders | 2026 to current | — | — |
| [`nba_stats_zone_defense`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_zone_defense) | NBA.com zone defense by team | 2026 to current | `load_nba_stats_zone_defense()` | `load_nba_stats_zone_defense()` |
| [`nba_stats_handle_scores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_handle_scores) | NBA.com handle scores | 2026 to current | `load_nba_stats_handle_scores()` | `load_nba_stats_handle_scores()` |
| [`nba_stats_dunk_scores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_dunk_scores) | NBA.com dunk scores | 2025 to current | `load_nba_stats_dunk_scores()` | `load_nba_stats_dunk_scores()` |
| [`nba_stats_game_report_shots`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_report_shots) | Shots in NBA.com's game reports | 2027 to current | `load_nba_stats_game_report_shots()` | `load_nba_stats_game_report_shots()` |
| [`nba_stats_game_report_spotlights`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_report_spotlights) | Player spotlights in NBA.com's game reports | 2027 to current | `load_nba_stats_game_report_spotlights()` | `load_nba_stats_game_report_spotlights()` |
| [`nba_stats_game_report_moments`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_report_moments) | Key moments in NBA.com's game reports | 2027 to current | `load_nba_stats_game_report_moments()` | `load_nba_stats_game_report_moments()` |
| [`nba_stats_l2m`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_l2m) | The league's Last Two Minute reports, call by call | 2019 to current | `load_nba_stats_l2m()` | `load_nba_stats_l2m()` |
| [`nba_stats_referee_assignments`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_referee_assignments) | Referee crews by game | 2016 to current | `load_nba_stats_referee_assignments()` | `load_nba_stats_referee_assignments()` |
| [`nba_player_impact`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_player_impact) | Player ratings: RAPM, SPM, BPM, DARKO and WAR | 1997 to current | `load_nba_player_impact()` | `load_nba_player_impact()` |
| [`nba_current_impact`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_current_impact) | A current player rating, updated daily in season | 2007 to current | `load_nba_current_impact()` | `load_nba_current_impact()` |
| [`nba_shot_value`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_shot_value) | Points above expected by shot zone, for players and teams | 1997 to current | `load_nba_shot_value()`, `load_nba_shot_xfg()` | `load_nba_shot_value()`, `load_nba_shot_xfg()` |
| [`nba_tracking_value`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_tracking_value) | Player value from tracking data | 2014 to current | `load_nba_tracking_value()` | `load_nba_tracking_value()` |
| [`nba_playtype`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_playtype) | Player value by play type | 2016 to current | `load_nba_playtype()` | `load_nba_playtype()` |
| [`nba_play_context`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_play_context) | Efficiency by how the possession started, for teams, lineups and players | 1997 to current | `load_nba_play_context_team()`, `load_nba_play_context_lineup()`, `load_nba_play_context_player()`, `load_nba_play_context_shots()` | `load_nba_play_context_team()`, `load_nba_play_context_lineup()`, `load_nba_play_context_player()`, `load_nba_play_context_shots()` |

Some loaders are in the GitHub versions of the packages and reach CRAN and PyPI with the next releases.

### **Dataset inventory**

The build scripts, their data dictionaries and when each dataset was last published:

<!-- BEGIN GENERATED: datasets -->
| Script | Dataset | Release tag | Last published |
|---|---|---|---|
| [`python/nba_stats_01_standings_creation.py`](python/nba_stats_01_standings_creation.py) | [`standings`](docs/datasets/standings.md) | [`nba_stats_standings`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_standings) | 2026-12-16 |
| [`python/nba_stats_02_player_season_stats_creation.py`](python/nba_stats_02_player_season_stats_creation.py) | [`player_season_stats`](docs/datasets/player_season_stats.md) | [`nba_stats_player_season_stats`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_player_season_stats) | 2026-12-16 |
| [`python/nba_stats_03_team_season_stats_creation.py`](python/nba_stats_03_team_season_stats_creation.py) | [`team_season_stats`](docs/datasets/team_season_stats.md) | [`nba_stats_team_season_stats`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_team_season_stats) | 2026-12-16 |
| [`python/nba_stats_04_lineups_creation.py`](python/nba_stats_04_lineups_creation.py) | [`lineups`](docs/datasets/lineups.md) | [`nba_stats_lineups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_lineups) | 2026-12-16 |
| [`python/nba_stats_05_rosters_creation.py`](python/nba_stats_05_rosters_creation.py) | [`rosters`](docs/datasets/rosters.md) | [`nba_stats_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_rosters) | 2026-12-15 |
| [`python/nba_stats_06_coaches_creation.py`](python/nba_stats_06_coaches_creation.py) | [`coaches`](docs/datasets/coaches.md) | [`nba_stats_coaches`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_coaches) | 2026-12-08 |
| [`python/nba_stats_07_draft_creation.py`](python/nba_stats_07_draft_creation.py) | [`draft`](docs/datasets/draft.md) | [`nba_stats_draft`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_draft) | 2026-11-08 |
| [`python/nba_stats_09_player_game_logs_creation.py`](python/nba_stats_09_player_game_logs_creation.py) | [`player_game_logs`](docs/datasets/player_game_logs.md) | [`nba_stats_player_game_logs`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_player_game_logs) | 2026-12-16 |
| [`python/nba_stats_11_game_rosters_creation.py`](python/nba_stats_11_game_rosters_creation.py) | [`game_rosters`](docs/datasets/game_rosters.md) | [`nba_stats_game_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_rosters) | 2026-12-16 |
| [`python/nba_stats_12_officials_creation.py`](python/nba_stats_12_officials_creation.py) | [`officials`](docs/datasets/officials.md) | [`nba_stats_officials`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_officials) | 2026-12-16 |
| [`python/nba_stats_13_player_boxscores_creation.py`](python/nba_stats_13_player_boxscores_creation.py) | [`player_boxscores`](docs/datasets/player_boxscores.md) | [`nba_stats_player_boxscores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_player_boxscores) | 2026-12-16 |
| [`python/nba_stats_14_team_boxscores_creation.py`](python/nba_stats_14_team_boxscores_creation.py) | [`team_boxscores`](docs/datasets/team_boxscores.md) | [`nba_stats_team_boxscores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_team_boxscores) | 2026-12-16 |
| [`python/nba_stats_15_shots_creation.py`](python/nba_stats_15_shots_creation.py) | [`shots`](docs/datasets/shots.md) | [`nba_stats_shots`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_shots) | 2026-12-16 |
| [`python/nba_stats_16_game_matchups_creation.py`](python/nba_stats_16_game_matchups_creation.py) | [`game_matchups`](docs/datasets/game_matchups.md) | [`nba_stats_game_matchups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_matchups) | 2026-12-15 |
| [`python/nba_stats_17_rolling_windows_creation.py`](python/nba_stats_17_rolling_windows_creation.py) | [`rolling_windows`](docs/datasets/rolling_windows.md) | [`nba_stats_rolling_windows`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_rolling_windows) | 2026-12-16 |
| [`python/nba_stats_18_metric_curves_creation.py`](python/nba_stats_18_metric_curves_creation.py) | [`metric_curves`](docs/datasets/metric_curves.md) | [`nba_stats_metric_curves`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_metric_curves) | 2026-12-16 |
| [`python/nba_stats_19_injury_report_creation.py`](python/nba_stats_19_injury_report_creation.py) | [`injury_report`](docs/datasets/injury_report.md) | [`nba_stats_injury_report`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_injury_report) | 2026-12-16 |
| [`python/nba_stats_20_team_game_logs_creation.py`](python/nba_stats_20_team_game_logs_creation.py) | [`team_game_logs`](docs/datasets/team_game_logs.md) | [`nba_stats_team_game_logs`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_team_game_logs) | 2026-12-16 |
| [`python/nba_stats_21_shot_quality_creation.py`](python/nba_stats_21_shot_quality_creation.py) | [`shot_quality`](docs/datasets/shot_quality.md) | [`nba_stats_shot_quality`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_shot_quality) | 2026-12-16 |
| [`python/nba_stats_22_gravity_creation.py`](python/nba_stats_22_gravity_creation.py) | [`gravity`](docs/datasets/gravity.md) | [`nba_stats_gravity`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_gravity) | 2026-12-16 |
| [`python/nba_stats_23_leverage_creation.py`](python/nba_stats_23_leverage_creation.py) | [`leverage`](docs/datasets/leverage.md) | [`nba_stats_leverage`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_leverage) | 2026-12-16 |
| [`python/nba_stats_24_zone_defense_creation.py`](python/nba_stats_24_zone_defense_creation.py) | [`zone_defense`](docs/datasets/zone_defense.md) | [`nba_stats_zone_defense`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_zone_defense) | 2026-12-16 |
| [`python/nba_stats_25_handle_scores_creation.py`](python/nba_stats_25_handle_scores_creation.py) | [`handle_scores`](docs/datasets/handle_scores.md) | [`nba_stats_handle_scores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_handle_scores) | 2026-12-16 |
| [`python/nba_stats_26_dunk_scores_creation.py`](python/nba_stats_26_dunk_scores_creation.py) | [`dunk_scores`](docs/datasets/dunk_scores.md) | [`nba_stats_dunk_scores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_dunk_scores) | 2026-12-16 |
| [`python/nba_stats_27_game_report_shots_creation.py`](python/nba_stats_27_game_report_shots_creation.py) | [`game_report_shots`](docs/datasets/game_report_shots.md) | [`nba_stats_game_report_shots`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_report_shots) | 2026-12-16 |
| [`python/nba_stats_28_game_report_spotlights_creation.py`](python/nba_stats_28_game_report_spotlights_creation.py) | [`game_report_spotlights`](docs/datasets/game_report_spotlights.md) | [`nba_stats_game_report_spotlights`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_report_spotlights) | 2026-12-16 |
| [`python/nba_stats_29_game_report_moments_creation.py`](python/nba_stats_29_game_report_moments_creation.py) | [`game_report_moments`](docs/datasets/game_report_moments.md) | [`nba_stats_game_report_moments`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_report_moments) | 2026-12-16 |
| [`python/nba_stats_30_team_strength_creation.py`](python/nba_stats_30_team_strength_creation.py) | [`team_strength`](docs/datasets/team_strength.md) | [`nba_stats_team_strength`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_team_strength) | — |
| [`python/nba_stats_31_game_hustle_creation.py`](python/nba_stats_31_game_hustle_creation.py) | [`game_hustle`](docs/datasets/game_hustle.md) | [`nba_stats_game_hustle`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_hustle) | — |
| [`python/nba_stats_32_game_rotations_creation.py`](python/nba_stats_32_game_rotations_creation.py) | [`game_rotations`](docs/datasets/game_rotations.md) | [`nba_stats_game_rotations`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_rotations) | — |
| [`python/nba_stats_33_l2m_creation.py`](python/nba_stats_33_l2m_creation.py) | [`l2m`](docs/datasets/l2m.md) | [`nba_stats_l2m`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_l2m) | — |
| [`python/nba_stats_34_referee_assignments_creation.py`](python/nba_stats_34_referee_assignments_creation.py) | [`referee_assignments`](docs/datasets/referee_assignments.md) | [`nba_stats_referee_assignments`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_referee_assignments) | — |
| [`python/nba_stats_99_schedule_master_creation.py`](python/nba_stats_99_schedule_master_creation.py) | [`schedule_master`](docs/datasets/schedule_master.md) | `nba_stats/nba_stats_schedule_master.parquet` (committed) | — |
| [`python/nba_stats_99_schedule_master_creation.py`](python/nba_stats_99_schedule_master_creation.py) | [`games_in_data_repo`](docs/datasets/games_in_data_repo.md) | `nba_stats/nba_stats_games_in_data_repo.parquet` (committed) | — |
<!-- END GENERATED: datasets -->

## **Usage**

### **Load the data**

In R:

```r
library(hoopR)

pbp <- load_nba_stats_pbp(seasons = 2027)
player_box <- load_nba_stats_player_boxscores(seasons = 2025:2027)
```

In Python:

```python
from sportsdataverse.nba import load_nba_stats_pbp

pbp = load_nba_stats_pbp(seasons=[2027])
```

### **Rebuild it**

| Command | What it does |
|---|---|
| `bash scripts/daily_nba_stats_python_processor.sh -s 2027 -e 2027` | Builds the daily datasets for the season range, **publishes the releases** and commits the `parquet` files |
| `uv run python -m nba_data_build.reshape --root <raw store> --seasons 2027 --datasets shots` | Builds one dataset locally. It uploads only with `--publish` |
| `bash scripts/nightly_nba_season_refresh.sh 2027 -n` | Builds the current season's play-by-play, possessions and dashboards, checks them and prints the upload plan. Without `-n` it publishes |
| `bash scripts/leaguedash_backfill.sh` | Rebuilds the dashboards for past seasons. It can't publish |
| `bash scripts/run_impact_backfill.sh 1997:2027` | Rebuilds the player ratings for those seasons. It uploads only with `--publish` after the range |

- **Reprocess or recreate:** everything above except the dashboards rebuilds from the stored JSON in `hoopR-nba-stats-raw`. To fetch a game again, run the scrapers there. The dashboards are fetched from stats.nba.com, which doesn't answer cloud servers, so the commands that build them need the proxy settings (`PROXY_ENDPOINT`, `PROXY_KEY`, `PROXY_PKG`).
- **The ratings rebuild needs a full set of saved possessions** in `SDV_PY_NBA_CACHE_DIR`. It fetches any game missing from there live.
- **`<raw store>`** is a local checkout's `nba_stats/json` folder or its `raw.githubusercontent.com` address.
- **Read a script's header before you run it.** The daily processor publishes; the backfill scripts only build.

## **Repository layout**

<!-- BEGIN GENERATED: layout -->

```
hoopR-nba-stats-data/
├── R/   # R pipeline stages and publish toolchain
│   ├── nba_stats_01_scrape_schedules.R
│   ├── nba_stats_02_scrape_pbp.R
│   ├── nba_stats_02_scrape_pbp_to_lineup.R
│   ├── nba_stats_03_scrape_boxscoretraditionalv2.R
│   ├── nba_stats_draftcombinedrillresults.R
│   └── utils.R
├── docs/   # explainers, model reports and dataset docs
│   ├── datasets/
│   ├── models/
│   └── superpowers/
├── logs/   # per-run logs (gitignored where large)
├── models/   # model artifacts, cards and the registry
├── nba_stats/
│   ├── lineups/
│   ├── pbp/
│   ├── pbpv3/
│   ├── possessions/
│   ├── schedule_v3/
│   └── schedules/
├── ops/   # cron definitions and runbooks
│   ├── init/
│   └── oneoff/
├── python/   # Python pipeline stages, numbered in build order
│   ├── build_out/
│   ├── hoopr_nba_stats_data_build.egg-info/
│   ├── nba_data_build/
│   ├── nba_model_publish/
│   ├── nba_model_01_possessions.py
│   ├── nba_model_02_rapm.py
│   ├── nba_model_03_spm.py
│   ├── nba_model_04_adj_rapm.py
│   ├── nba_model_05_bpm.py
│   ├── nba_model_06_war.py
│   ├── nba_model_07_darko.py
│   ├── nba_model_08_impact.py
│   ├── nba_stats_01_standings_creation.py
│   ├── nba_stats_02_player_season_stats_creation.py
│   ├── nba_stats_03_team_season_stats_creation.py
│   ├── nba_stats_04_lineups_creation.py
│   └── … 12 more
├── scripts/   # bash drivers (the daily/weekly entry points)
│   ├── daily_nba_stats_python_processor.sh
│   ├── hydrate_raw_store.sh
│   ├── leaguedash_backfill.sh
│   ├── nba_models.sh
│   ├── render_model_docs.sh
│   ├── run_impact_backfill.sh
│   ├── run_v3_backfill.sh
│   └── run_v3_cutover.sh
├── tests/   # test suite
│   ├── fixtures/
│   ├── __init__.py
│   ├── conftest.py
│   ├── test_availability.py
│   ├── test_backfill_no_publish.py
│   ├── test_build.py
│   ├── test_cache_guard.py
│   ├── test_cli.py
│   ├── test_docs.py
│   ├── test_impact_publish_optin.py
│   ├── test_impact_stages.py
│   ├── test_incremental.py
│   ├── test_io.py
│   ├── test_live.py
│   ├── test_model_manifest.py
│   ├── test_model_matches_loader_schema.py
│   └── … 25 more
└── v3_staging/
    └── _release_build/
```

<!-- END GENERATED: layout -->

## **Reports & explainers**

<!-- BEGIN GENERATED: reports -->

| Report | What it is | Last updated |
|---|---|---|
| [Model registry](models/REGISTRY.md) | model | artifact | gates | retrain, one row per published model | 2026-09-01 |
| [Model reports & cards](docs/models/) | 1 files, one per item | 2026-09-01 |
| [Dataset docs (column-level, generated)](docs/datasets/) | 17 files, one per item | 2026-08-13 |
| [DONE: `nba_stats_draft` (Phase 3) — published 2026-08-12](docs/nba-draft-todo.md) | explainer | 2026-08-12 |
| [NBA Stats v3 reshaper — implementation plan](docs/nba-reshaper-port-plan.md) | explainer | 2026-07-28 |
| [NBA Stats reshaper port — scope](docs/nba-reshaper-port-scope.md) | explainer | 2026-07-23 |
| [NBA Stats v3 reshaper — tag manifest (Phase 0, Task 0.1)](docs/nba-tag-manifest.md) | explainer | 2026-07-28 |
| [NBA v3 raw-store coverage probe](docs/nba-v3-coverage.md) | explainer | 2026-08-13 |
| [NBA player-impact backfill — completion handoff](docs/WARM_HANDOFF.md) | explainer | 2026-08-13 |

<!-- END GENERATED: reports -->

## **Automation & status**

<!-- BEGIN GENERATED: status -->

| workflow | schedule | last run |
|---|---|---|
| [![annual_nba_stats_draft.yml](https://github.com/sportsdataverse/hoopR-nba-stats-data/actions/workflows/annual_nba_stats_draft.yml/badge.svg)](https://github.com/sportsdataverse/hoopR-nba-stats-data/actions/workflows/annual_nba_stats_draft.yml) | day 27 08:00 UTC in Jun; day 29 08:00 UTC in Jun | never run |
| [![daily_nba_stats.yml](https://github.com/sportsdataverse/hoopR-nba-stats-data/actions/workflows/daily_nba_stats.yml/badge.svg)](https://github.com/sportsdataverse/hoopR-nba-stats-data/actions/workflows/daily_nba_stats.yml) | days 18-31 07:00 UTC in Oct; daily 07:00 UTC in Nov-Dec; daily 07:00 UTC in Jan-Jun; days 1-12 07:00 UTC in Jul | 2026-07-12 |
| [![nba_models.yml](https://github.com/sportsdataverse/hoopR-nba-stats-data/actions/workflows/nba_models.yml/badge.svg)](https://github.com/sportsdataverse/hoopR-nba-stats-data/actions/workflows/nba_models.yml) | on dispatch | never run |
| [![orphan_scripts.yml](https://github.com/sportsdataverse/hoopR-nba-stats-data/actions/workflows/orphan_scripts.yml/badge.svg)](https://github.com/sportsdataverse/hoopR-nba-stats-data/actions/workflows/orphan_scripts.yml) | on push / dispatch | 2026-08-19 |
| [![tests.yml](https://github.com/sportsdataverse/hoopR-nba-stats-data/actions/workflows/tests.yml/badge.svg)](https://github.com/sportsdataverse/hoopR-nba-stats-data/actions/workflows/tests.yml) | on push / PR / dispatch | 2026-08-28 |

| release tag | assets | size | last publish |
|---|---:|---:|---|
| [`nba_stats_coaches`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_coaches) | 90 | 0.8 MB | 2026-08-13 |
| [`nba_stats_draft`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_draft) | 90 | 0.5 MB | 2026-08-13 |
| [`nba_stats_game_lineups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_lineups) | 91 | 93.5 MB | 2026-08-13 |
| [`nba_stats_game_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_rosters) | 90 | 12.8 MB | 2026-08-13 |
| [`nba_stats_leaguedash`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_leaguedash) | 833 | 284.2 MB | 2026-08-13 |
| [`nba_stats_lineups`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_lineups) | 57 | 453.3 MB | 2026-08-13 |
| [`nba_stats_officials`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_officials) | 90 | 4.3 MB | 2026-08-13 |
| [`nba_stats_pbp`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_pbp) | 181 | 4,795.6 MB | 2026-08-13 |
| [`nba_stats_player_boxscores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_player_boxscores) | 90 | 187.8 MB | 2026-08-13 |
| [`nba_stats_player_game_logs`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_player_game_logs) | 90 | 16.3 MB | 2026-08-13 |
| [`nba_stats_player_season_stats`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_player_season_stats) | 90 | 127.4 MB | 2026-08-13 |
| [`nba_stats_possessions`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_possessions) | 91 | 310.5 MB | 2026-08-13 |
| [`nba_stats_rosters`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_rosters) | 90 | 2.7 MB | 2026-08-13 |
| [`nba_stats_schedules`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_schedules) | 188 | 19.0 MB | 2026-08-13 |
| [`nba_stats_shots`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_shots) | 90 | 1,070.5 MB | 2026-08-13 |
| [`nba_stats_standings`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_standings) | 90 | 1.6 MB | 2026-08-13 |
| [`nba_stats_team_boxscores`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_team_boxscores) | 90 | 12.2 MB | 2026-08-13 |
| [`nba_stats_team_season_stats`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_team_season_stats) | 90 | 9.3 MB | 2026-08-13 |

<!-- END GENERATED: status -->

## **Consumers**

The packages that read what this repo produces:

- **R:** [hoopR](https://hoopR.sportsdataverse.org): docs at <https://hoopR.sportsdataverse.org>
- **Python:** [`sportsdataverse.nba (nba_stats + load_nba_*)`](https://github.com/sportsdataverse/sportsdataverse-py): docs at <https://py.sportsdataverse.org>

Related repositories:

- [hoopR-mbb-raw repository (source: ESPN)](https://github.com/sportsdataverse/hoopR-mbb-raw)
- [hoopR-mbb-data repository (source: ESPN)](https://github.com/sportsdataverse/hoopR-mbb-data)
- [hoopR-nba-raw repository (source: ESPN)](https://github.com/sportsdataverse/hoopR-nba-raw)
- [hoopR-nba-data repository (source: ESPN)](https://github.com/sportsdataverse/hoopR-nba-data)
- [hoopR-nba-stats-raw repository (source: NBA Stats)](https://github.com/sportsdataverse/hoopR-nba-stats-raw)
- [ncaa-mbb-hoops-raw repository (source: stats.ncaa.org)](https://github.com/sportsdataverse/ncaa-mbb-hoops-raw)
- [ncaa-mbb-hoops-data repository (source: stats.ncaa.org)](https://github.com/sportsdataverse/ncaa-mbb-hoops-data)

## **Stage inventory**

Every numbered pipeline stage in `python/` (auto-listed; run subsets with the `scripts/*.sh` drivers by number or name):

- `python/nba_model_01_possessions.py`
- `python/nba_model_02_rapm.py`
- `python/nba_model_03_spm.py`
- `python/nba_model_04_adj_rapm.py`
- `python/nba_model_05_bpm.py`
- `python/nba_model_06_war.py`
- `python/nba_model_07_darko.py`
- `python/nba_model_08_impact.py`
- `python/nba_stats_01_standings_creation.py`
- `python/nba_stats_02_player_season_stats_creation.py`
- `python/nba_stats_03_team_season_stats_creation.py`
- `python/nba_stats_04_lineups_creation.py`
- `python/nba_stats_05_rosters_creation.py`
- `python/nba_stats_06_coaches_creation.py`
- `python/nba_stats_07_draft_creation.py`
- `python/nba_stats_09_player_game_logs_creation.py`
- `python/nba_stats_11_game_rosters_creation.py`
- `python/nba_stats_12_officials_creation.py`
- `python/nba_stats_13_player_boxscores_creation.py`
- `python/nba_stats_14_team_boxscores_creation.py`
- `python/nba_stats_15_shots_creation.py`
- `python/nba_stats_99_schedule_master_creation.py`

Model release tags published from here: `nba_player_impact`

## **Maintainer setup**

- **Python 3 with [uv](https://docs.astral.sh/uv/).** These are the checks `tests.yml` runs:

  ```sh
  uv sync --frozen --dev
  uv run pytest -q -m "not archive"
  uv run ruff check python tests
  uv run python -m nba_data_build.docs --check --no-live
  (for f in scripts/*.sh; do bash -n "$f" || exit 1; done)
  ```

- **Secrets (names only):** `SDV_GH_TOKEN` uploads to `sportsdataverse-data` and commits to this repository.
- **The dataset inventory above is generated** by `python -m nba_data_build.docs`. Don't edit it by hand.
- Contributions are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) has the commit and pull request rules; run the checks above instead of its R package steps.

## **The SportsDataverse**

`hoopR-nba-stats-data` is part of the [SportsDataverse](https://sportsdataverse.org/), a set of
open-source packages for sports data. It builds the stats.nba.com tables that `hoopR` and the Python package load.

| Package | Sport / Scope |
|---|---|
| [**cfbfastR**](https://cfbfastR.sportsdataverse.org/) | College football |
| [**hoopR**](https://hoopR.sportsdataverse.org/) | Men's basketball (NBA and NCAA) |
| [**wehoop**](https://wehoop.sportsdataverse.org/) | Women's basketball (WNBA and NCAA) |
| [**fastRhockey**](https://fastRhockey.sportsdataverse.org/) | Hockey (NHL and PWHL) |
| [**baseballr**](https://billpetti.github.io/baseballr/) | Baseball (MLB, MiLB, NCAA) |
| [**softballR**](https://github.com/sportsdataverse/softballR) | College softball |
| [**oddsapiR**](https://oddsapiR.sportsdataverse.org/) | Sports betting odds |
| [**recruitR**](https://recruitR.sportsdataverse.org/) | College football recruiting |
| [**usfootballR**](https://usfootballR.sportsdataverse.org/) | US soccer |
| [**cfbseedR**](https://cfbseedR.sportsdataverse.org/) · [**cfb4th**](https://cfb4th.sportsdataverse.org/) | CFB playoff simulation · fourth-down decisions |
| [**cfbplotR**](https://cfbplotR.sportsdataverse.org/) · [**sdvplotR**](https://sdvplotR.sportsdataverse.org/) · [**sportyR**](https://sportyR.sportsdataverse.org/) | Logos, colors, tables · playing surfaces |
| [**sportsdataverse-R**](https://r.sportsdataverse.org/) | Umbrella R metapackage |
| [**sportsdataverse-py**](https://py.sportsdataverse.org/) · [**sportsdataverse.js**](https://js.sportsdataverse.org/) | Python and Node.js |

See the full ecosystem at [sportsdataverse.org](https://sportsdataverse.org/).

## **Follow the [SportsDataverse](https://x.com/SportsDataverse) on X and star this repo**

[![X Follow](https://img.shields.io/twitter/follow/SportsDataverse?color=blue&label=%40SportsDataverse&logo=x&style=for-the-badge)](https://x.com/SportsDataverse)

[![GitHub stars](https://img.shields.io/github/stars/sportsdataverse/hoopR-nba-stats-data.svg?color=eee&logo=github&style=for-the-badge&label=Star%20hoopR--nba--stats--data&maxAge=2592000)](https://github.com/sportsdataverse/hoopR-nba-stats-data)

## **Our Authors**

- [Saiem Gilani](https://x.com/saiemgilani)
  <a href="https://x.com/saiemgilani" target="blank"><img src="https://img.shields.io/twitter/follow/saiemgilani?color=blue&label=%40saiemgilani&logo=x&style=for-the-badge" alt="@saiemgilani" /></a>
  <a href="https://github.com/saiemgilani" target="blank"><img src="https://img.shields.io/github/followers/saiemgilani?color=eee&logo=Github&style=for-the-badge" alt="@saiemgilani" /></a>

Contributors: Jason Lee, Billy Fryer and Ross Drucker.

## **Code of Conduct**

This project has a [Code of Conduct](CODE_OF_CONDUCT.md). By contributing, you agree to follow it.

## **Citations**

To cite this data in publications, please use:

```bibtex
@misc{hoopR_nba_stats_data,
  author = {Gilani, Saiem},
  title = {hoopR-nba-stats-data: NBA Stats data for the SportsDataverse},
  url = {https://github.com/sportsdataverse/hoopR-nba-stats-data},
  year = {2023}
}
```

## **License**

The data in this repository and its releases is licensed under the [Creative Commons Attribution 4.0 International license (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/); see [LICENSE](LICENSE). You may share and adapt SportsDataverse's part of it for any purpose, including commercially, as long as you give credit. Suggested credit: "Data: SportsDataverse (sportsdataverse.org), CC BY 4.0."

The license covers SportsDataverse's rights in the data: how it was collected, cleaned, joined and modeled. It doesn't grant rights a source holds itself, such as league or team names and logos or a provider's own terms, and it doesn't cover betting lines or odds that appear in the data.

How this applies to private research, commercial use and upstream providers' terms: see [DATA-USE.md](https://github.com/sportsdataverse/sportsdataverse-data/blob/main/DATA-USE.md).
