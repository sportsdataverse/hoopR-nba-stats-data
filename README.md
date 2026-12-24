# hoopR-nba-stats-data

## hoopR NBA Stats workflow diagram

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

`scripts/daily_refresh.sh` (raw, droplet cron) and
`scripts/daily_nba_stats_python_processor.sh` (data) are the drivers; the raw side
also publishes whole-season JSON bundles to its own `nba-stats-raw-json` release.
Stage numbers are intended build order, not run order.

[hoopR-mbb-raw repository (source: ESPN)](https://github.com/sportsdataverse/hoopR-mbb-raw)

[hoopR-mbb-data repository (source: ESPN)](https://github.com/sportsdataverse/hoopR-mbb-data)

[hoopR-nba-raw repository (source: ESPN)](https://github.com/sportsdataverse/hoopR-nba-raw)

[hoopR-nba-data repository (source: ESPN)](https://github.com/sportsdataverse/hoopR-nba-data)

[hoopR-nba-stats-raw repository (source: NBA Stats)](https://github.com/sportsdataverse/hoopR-nba-stats-raw)

[hoopR-nba-stats-data repository (source: NBA Stats)](https://github.com/sportsdataverse/hoopR-nba-stats-data)

[ncaa-mbb-hoops-raw repository (source: stats.ncaa.org)](https://github.com/sportsdataverse/ncaa-mbb-hoops-raw)

[ncaa-mbb-hoops-data repository (source: stats.ncaa.org)](https://github.com/sportsdataverse/ncaa-mbb-hoops-data)

[hoopR-kp-data repository (source: KenPom, dormant)](https://github.com/sportsdataverse/hoopR-kp-data)

## Repository layout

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

## Datasets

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
| [`python/nba_stats_99_schedule_master_creation.py`](python/nba_stats_99_schedule_master_creation.py) | [`schedule_master`](docs/datasets/schedule_master.md) | `nba_stats/nba_stats_schedule_master.parquet` (committed) | — |
| [`python/nba_stats_99_schedule_master_creation.py`](python/nba_stats_99_schedule_master_creation.py) | [`games_in_data_repo`](docs/datasets/games_in_data_repo.md) | `nba_stats/nba_stats_games_in_data_repo.parquet` (committed) | — |
<!-- END GENERATED: datasets -->

## Reports & explainers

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

## Automation & status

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

## Consumers

The packages that read what this repo produces:

- **R:** [hoopR](https://hoopR.sportsdataverse.org) — docs at <https://hoopR.sportsdataverse.org>
- **Python:** [`sportsdataverse.nba (nba_stats + load_nba_*)`](https://github.com/sportsdataverse/sportsdataverse-py) — docs at <https://py.sportsdataverse.org>

## Stage inventory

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

## License

The data in this repository and its releases is licensed under the [Creative Commons Attribution 4.0 International license (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/); see [LICENSE](LICENSE). You may share and adapt SportsDataverse's part of it for any purpose, including commercially, as long as you give credit. Suggested credit: "Data: SportsDataverse (sportsdataverse.org), CC BY 4.0."

The license covers SportsDataverse's rights in the data: how it was collected, cleaned, joined and modeled. It doesn't grant rights a source holds itself, such as league or team names and logos or a provider's own terms, and it doesn't cover betting lines or odds that appear in the data.

How this applies to private research, commercial use and upstream providers' terms: see [DATA-USE.md](https://github.com/sportsdataverse/sportsdataverse-data/blob/main/DATA-USE.md).
