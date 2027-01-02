# Model registry

One row per model dataset this repo publishes (Track C step 1). These are
compute-on-demand model datasets — no fitted booster artifacts; the engines
live in sdv-py and each publish writes a `*_card.json` provenance sidecar,
which is the metadata authority. `tests/test_model_registry.py` keeps this
table in lockstep.

The release card is canonical: a publish MERGES onto it (`nba_model_publish card-merge`,
run by the `impact` CLI before any upload, `--dry-run` included) — per-season entries for the
seasons it publishes, full-history gates (yoy / DARKO-forward / oracle) only from a build that
publishes every season (`publish_gates.full_history_gates_as_of`). The one-season nightly
refreshes its season and keeps the rest.

| model | artifact(s) | release tag | training data | fitting script | gates at publish | last publish | cadence |
|---|---|---|---|---|---|---|---|
| NBA player impact (RAPM / adj-RAPM / DARKO-style engines, consolidated) | `nba_player_impact_{season}.parquet`, 30 seasons + `nba_player_impact_card.json` + `nba_player_impact_spm_coefficients.json` (additive sidecar) — **91 assets published; 92 after the next publish**; the parquet + rds + card are ALSO committed to `nba_stats/player_impact/` (decision 2026-09-02, see CLAUDE.md -- this is a deliberate carve-out from the D36 release-only rule, which governs the reshaped datasets, not model output) | `nba_player_impact` | this repo's possessions/lineups trees (offline via the committed raw store; `readonly` = offline, a store miss raises) | `nba_data_build/models.py` via `nba_models.yml` (Build + publish step) | **seven numeric floors, publish-blocking** (`nba_model_publish/gates.py`; table below) — evaluated on every `impact` invocation, report written into the card sidecar under `publish_gates` | 2026-12-23 (29 of 31 seasons refit on that morning's possessions, 2013 that evening once its schedule was corrected, with 2014-2026 refit on it; 1997 and 2004 keep 2026-12-22, see `nba_stats/player_impact/blocked_seasons.json`; lineup source `auto` since 2026-10-12) | `nba_models.yml` — by hand (`dry_run` defaults true), and by itself after finished seasons' possessions are republished (owner, 2026-12-23): `refit_check.py` compares the possession hashes on the card with the release's; it reads the published possession files, so the full history fits on the runner. The current season is nightly (`scripts/nightly_nba_impact.sh`), seeded from the published earlier seasons |
| NBA current impact (BB-D39: box prior v2 + Kalman-filtered deviation, as of opening night, every 7 days after and, for the newest season built, its latest game day and the day after) | `nba_current_impact_{season}.parquet` (+ rds, csv), 2007-2026; one row per player per as-of date; zero is league average (each date averages zero over the possessions of the 365 days before it) | `nba_current_impact` | regular-season possessions 2006 on + the raw store's box lines / bio, offline | `nba_model_publish current-impact` (filter constants: sportsdataverse-py `tools/fit_current_impact.py`; box prior models: `models/box_prior_v2.json` from `tools/fit_box_prior_v2.py` via `scripts/export_box_prior_models.py`) | sdv-py BB-D39 gate (2014-2026: +5.53 bp 28-day forward MSE vs season-to-date); at publish: every logged game has possessions (the latest two game days may lag) and the season in progress has a game in the last 10 days; no accuracy floor | 2026-11-12 (2007-2026); 2026-12-03 (2027, 7 as-of dates through 2026-12-01) | daily in season, about 08:35 ET: `.github/workflows/daily_nba_current_impact.yml` rebuilds and republishes the current season when hoopR-nba-stats-raw pushes last night's captures (backstop: 16:30 UTC Oct 20-Apr), from the `nba_stats_possessions` release plus, until that takes them at 10:15 ET, the new games built from the captures (owner, 2026-12-22; it replaces the Tuesday droplet cron of `scripts/weekly_nba_current_impact.sh`); history stays manual (`current-impact --publish`, or a dispatch with `seasons`) |
| NBA shot value (stage 10: bundled shot-make booster; shooter talent + shot-selection quality) | `nba_shot_value_{season}` (player-season) + `nba_shot_xfg_{season}` (per shot), parquet + rds + csv, 1997-2027; `nba_shot_value_card.json` | `nba_shot_value` | this repo's committed `nba_stats/shots/parquet/shots_{season}.parquet`, offline; booster trained by sdv-py on 2022-23..2024-25, walk-forward checked 2019-2026 (earlier seasons are an extrapolation; zone_value_map not published) | `nba_model_publish shot-value` (`python/nba_model_10_shot_value.py`); `scripts/run_value_stages.sh` | >= 300 players (observed min 344, 1999); >= 140 xfg rows per built game (observed min 156.4, 1999); shots cover 1.0 of the game log's expected games, every season (observed 1.0 for 1997-2026; see the expected-games rule below); level: \|mean booster xfg - make rate\| <= 0.10 (observed -0.0010..0.0883), then xfg recentered per season (logit shift in the card) | not yet | nightly in season (cron below, not installed); backfill 1997:2026 by hand |
| NBA tracking value (stage 11: rebounding / passing / drive / shot-diet / touch / rim-protection value over expected) | `nba_tracking_value_{season}`, parquet + rds + csv, 2014-2027; one row per (player, team); `nba_tracking_value_card.json` | `nba_tracking_value` | raw store `leaguedashptstats/{season}/regular-season_*_totals.json` + `playerindex/{season}.json`, offline (a missing capture raises) | `nba_model_publish tracking-value` (`python/nba_model_11_tracking_value.py`); `scripts/run_value_stages.sh` | >= 400 players (observed min 476, 2016); each family join m:1 with the row count unchanged | not yet | nightly in season; backfill 2014:2026 |
| NBA play-type ratings (stage 12: schedule-adjusted Synergy play-type team ratings) | `nba_playtype_{season}`, parquet + rds + csv, 2016-2027; one row per team; `nba_playtype_card.json` | `nba_playtype` | raw store `synergyplaytypes/{season}/regular-season_*_totals.json` (PLAYER rows summed to teams) + `leaguegamelog/{season}/regular-season.json`, offline | `nba_model_publish playtype` (`python/nba_model_12_playtype.py`); `scripts/run_value_stages.sh` | exactly 30 teams; Synergy points / game-log points per team in [0.70, 1.05] (observed 0.7631..0.9814); no null/NaN adj_* for a side with input (adj_def_ppp_ for Transition, Cut, OffRebound and Misc is always null: Synergy has no defensive rows for them) | not yet | nightly in season; backfill 2016:2026 |
| NBA play context (stage 13: CTG-style transition / halfcourt / putback splits) | `nba_play_context_team_{season}`, `_player_{season}` (on/off), `_lineup_{season}` (>= 50 poss), `_shots_{season}`, parquet + rds + csv, 1997-2027, regular season; `nba_play_context_card.json` | `nba_play_context` | raw store `playbyplayv3` per game + stage 01's `compile_nba_season` lineups (same store, read-only), offline; transition window 6.0 s fitted on 3 games; garbage time margin-only | `nba_model_publish play-context` (`python/nba_model_13_play_context.py`); `scripts/run_value_stages.sh` | exactly 29 teams (1997-2004) / 30 (2005 on); >= 400 players (456, 2003); >= 400 lineups (470, 1999); >= 140 shots per game (156.4, 1999); lineup coverage >= 0.97 (observed 1.0); compiled games / the game log's expected games = 1.0, every season (no observed value yet for 1997-2026: the first full-history publish run measures it and raises before any upload if a season compiles short; a season with no game log raises, partial or not); lineup join m:1, row count and (offense, order index, points) checked; player/lineup/shot floors measured on the committed stage-01 possessions and shots tree | not yet | nightly in season; backfill 1997:2026 (slow: every game's play-by-play) |
| NBA stints, lineup units and on/off per game (stage 14: player stints, every group of two to five teammates, team numbers with each player on and off) | `nba_game_stints_{season}`, `nba_game_units_{season}` (no csv), `nba_game_on_off_{season}`, parquet + rds + csv, 1997 on, preseason included; one `{tag}_card.json` per tag; release-only | `nba_game_stints`, `nba_game_units`, `nba_game_on_off` | the published play-by-play, lineups, possessions and schedule releases, no fitted model | `nba_model_publish game-stints` (`python/nba_model_14_game_stints.py`) | no null or duplicate key; every finished game with play-by-play in all three tables; a finished game other than preseason or All-Star without play-by-play after 3 days fails; share of team-games off the official final score within `LIMITS` (1997-2015: own points 1.2%, points on the floor 5.5%, units 9%, on/off 0.4% of games; 2016 on: 0.7%, 0.3%, 0.4%, 0.1%); no stint outside its period's clock; All-Star weekend games without a clock, or with an untimed last period, are left out and listed on the card (`no_game_clock`), and so are periods nobody played (`periods_not_played`). All 31 seasons pass (1997-2027, measured 2026-12-26) | first publish approved 2026-12-26; `built_at` on each card has the last one | by hand: `.github/workflows/nba_game_stints.yml` (`dry_run` defaults true) |
| NBA best stretches (stage 15: every player's rating over each run of one to five straight seasons, one pooled plain RAPM fit per window) | `nba_best_stretches.parquet` + rds + csv, one file, regular seasons 1997 on; `nba_best_stretches_card.json`; release-only | `nba_best_stretches` | the published possessions and schedule releases; `nba_player_impact` for names and the check | `nba_model_publish best-stretches` (`python/nba_model_15_best_stretches.py`) | no null or duplicate key; every one-season window equals the published `rapm` within 1e-6, except 1997 and 2004, whose published fit is older | yes (first on 2026-12-25) | by hand, once a year: `.github/workflows/nba_whole_history.yml` (`dry_run` defaults true) |
| Men's college seasons to the NBA (stage 16: links college players to draft picks and NBA careers) | `nba_players_from_college`, `mens_college_seasons_to_nba`, parquet + rds + csv; `nba_college_to_pro_card.json`; release-only | `nba_college_to_pro` | the published ESPN college season stats and bios, `mbb_player_value`, `nba_stats_draft`, NBA bios, `nba_player_impact` and the player crosswalk | `nba_model_publish college-to-pro` (`python/nba_model_16_college_to_pro.py`) | no key disagrees with another; no repeated person or college season; at least 98.5% of players drafted out of college since 2005 linked, 95% in every year | yes (first on 2026-12-25) | by hand, once a year: `.github/workflows/nba_whole_history.yml` (`dry_run` defaults true) |
| NBA timeout habits (stage 17: how many timeouts, how early, how often after a run against the team, how many left late; a description, never a ranking) | `nba_timeout_habits_team` (season, team), `nba_timeout_habits_coach` (season, team, coach), parquet + rds + csv, regular seasons 1997 on; `nba_timeout_habits_card.json`; release-only | `nba_timeout_habits` | the published play-by-play, possessions and schedule releases, no fitted model; head coaches from `python/nba_model_publish/data/nba_head_coach_runs.csv` | `nba_model_publish timeout-habits` (`python/nba_model_17_timeout_habits.py`) | no repeated key; every finished regular-season game has play-by-play; 29 teams through 2004, 30 since; every team game has a coach and the coach rows add up to the team rows; charged timeouts equal the feed's own count in at least 99.8% of team games (lowest 99.84%, 2018); at most 0.5% of team games with no timeout on record, left out (highest 6 of 2,378, 1997) | first publish approved 2026-12-26; `built_at` on the card has the last one | by hand, once a year: `.github/workflows/nba_whole_history.yml` (`dry_run` defaults true) |

Known operational notes:
- Per-stat current impact (`current-impact --stat-memory`; box prior models `models/box_prior_stat_memory.json`, filter
  constants `NBA_STAT_MEMORY` / `NBA_STAT_MEMORY_PARAMS`, all frozen in sportsdataverse-py `nba_stat_memory.py` and
  `tools/gate_stat_memory.py`): the same files and columns, with a prior that remembers each box stat at its own rate over
  every game since 1996-97. NOT published, and the CLI refuses `--publish` with it. It beat the published version by 0.53 bp
  (95% 0.28 to 0.76) on 2014-2026, scored once on 2026-12-22; those seasons are used up. To replace the published version it
  must also beat it on the 2026-27 dates from 2026-12-22 on, scored once after the season, and be approved. Checked
  2026-12-24 on 2006-2008: priors equal to `gate_stat_memory.py`'s, ratings within 4e-15.
- `nba_player_impact` carries the BB-D38 columns (`o_box_prior` / `d_box_prior` / `box_prior`, `o_reml_rapm` / `d_reml_rapm` / `reml_rapm`; Regular Season rows only) from `models/box_prior_v2.json`, one walk-forward model per season 1997-2027. 1997-2026 were appended to the published seasons with `d38-append` (2026-11-12: every other column left as published). Fit the next season's model once its predecessor completes: sportsdataverse-py `tools/fit_box_prior_v2.py panel`/`prior`, then `scripts/export_box_prior_models.py OUT --next YEAR`.
- Box prior without height (`models/box_prior_v2_height_free.json`; read only when `SDV_BOX_PRIOR_HEIGHT_FREE=1`): the
  same walk-forward models, 1997-2027, fitted without `height_rel` and `position_c` (age and the box rates stay). NOT
  published: with the variable set, `impact`, `current-impact` and `d38-append` build only and mark their folder, and the
  CLI refuses to upload with the variable set or from a marked folder. There is no per-stat version of it
  (`--stat-memory` raises). Fitted 2027-01-02 on that day's possessions with sportsdataverse-py
  `tools/fit_box_prior_v2.py --height-free`, then `scripts/export_box_prior_models.py OUT --next 2027 --dest` this file,
  run with a sportsdataverse that has `train_box_prior(features=)`. Measured that day on 1998-2026, fixed penalty,
  height-free less a same-day fit with height: held-out error +0.026 hundredths of a percent (SE 0.014) on the player
  folds and +0.114 (SE 0.042) on the chronological split; `reml_rapm` of players with 2,000+ possessions, 2022-2026,
  correlates 0.9988 to 0.9993 and moves 0.07 to 0.09 on average, 0.37 at most. Against the published column, which is
  fitted on November's possessions: 0.9985 to 0.9990, 0.09 to 0.11 on average, 0.53 at most. Publishing it needs an owner
  decision and a republish of every season; the daily current rating's filter constants were not refit for it.
- The 2026-07-28 publish was driven locally; the CI workflow existed but had
  **never run** as of the 2026-08-28 status render — treat the badge
  accordingly.
- Season dirs use the league-aware END-year convention (0.0.72 BREAKING).

## Publish floors (`nba_model_publish/gates.py`)

Every floor sits strictly BELOW the value observed on the 2026-07-29 published
release across all 30 seasons (1997–2026), measured 2026-09-01 with

```sh
python -m nba_model_publish gates --from-release   --oracle-dir "$SDV_PY_NBA_ORACLE_DIR" --json-out gates.json
```

A floor is a regression detector, not a target: **never lower one to make a
publish pass** — debug the build, and a re-derivation must record the new
observation beside the constant.

| gate | floor | observed (min across seasons) | what it catches |
|---|---:|---:|---|
| `rs_rows_min` | 350 (400 until 2026-10-26: blocked the in-progress season at 397) | 428 (2003) | a season that silently lost its population |
| `r_rapm_adj_min` | 0.75 | 0.806 (2013) | the SPM prior overwriting RAPM instead of shrinking it |
| `r_spm_rapm_min` | 0.35 (possession-weighted Pearson, `off_poss + def_poss`, since 2026-11-25; 0.22 unweighted before) | 0.422 weighted (2018) on the release it replaced; 0.264 (1999) unweighted | SPM no longer fitting the target it was trained on |
| `r_rapm_yoy_min` | 0.24 | 0.289 (2020→2021) | the panel losing player-level persistence |
| `r_darko_fwd_min` | 0.20 | 0.242 (2020) | the projection decoupling from next-season RAPM |
| `oracle_rapm_r_min` | 0.90 | 0.948 (2014) | concurrent validity vs published Ryan Davis RAPM |
| `oracle_rapm_beat_minutes_min` | 0.50 | +0.602 (2015) | RAPM beating the minutes-played baseline |

The oracle pair runs only when `SDV_PY_NBA_ORACLE_DIR` (or `--oracle-dir`)
holds the published CSVs; absent, they report **SKIPPED — which is not PASS**.
The 14 oracle-covered seasons (2010–2023) show `r` 0.948–0.990 against Ryan
Davis single-season RAPM, beating the minutes baseline by **+0.60 to +0.75
correlation points** — the registry previously recorded this as "~10%", which
understated the measured margin. Dunks & Threes EPM is recorded in the report
but NOT gated: two covered seasons (2025–26, `r` 0.636/0.659 vs a minutes
baseline of 0.620/0.622) are too thin to set a floor from, and EPM's own
minutes dependence makes the margin uninformative.

## Value stages 10-13 (`nba_model_publish/value_stages.py`)

Offline by contract: the shots tree and the raw store only, no stats.nba.com call;
a missing capture raises. Each `{tag}_card.json` carries the sdv-py version, inputs,
caveats, row floors and per-season row counts (merged with the published card on
`--publish`, so a one-season nightly keeps the history). Guards mirror the WNBA
stage-09 `current-impact`: no upload without `--publish`; nothing built exits 0 and
uploads nothing; an `--out` holding other tables' files is refused; the newest
requested season with no input is skipped before its due date, an earlier one raises; a season under a
row floor raises. Under `--allow-partial` (the nightly) the newest season is partial
while its game log is short of a full season (1230 games; 1189 through 2004; 725 in 1999,
990 in 2012, 1059 in 2020, 1080 in 2021; a full log gets the complete-season checks). A
partial season's count and team floors are waived only until Nov 15 of its start year (the due
date `stale_empty_log_warning` uses; opening night 2026-10-20 logged 6 teams), then count floors
scale with games / a full season; per-game floors always apply (an early lineup table can be
empty: no lineup reaches `lineup_min_poss` in the first few games). Shot-value and play-context
share one expected-games rule (`expected_games`): the game log's games with a result (2013's
canceled BOS-IND 0021201214 has none), minus a game missing from the build that is dated on the
log's newest `game_date`, the newest night, while it is within 2 days of the run (that night's
capture may not have landed). Exactly one night's lag is tolerated, and only while recent: an
older missing game, or a complete season's final night once it has passed, is expected. A log
whose rows expect no game raises. Both stages' per-game floors divide by the expected
games plus any built game the log lacks, and both coverage gates (shot games / compiled games
matching the expected games, over the expected games) must be 1.0 for every season: complete,
partial and before the due date. A log without `game_date` raises; shot-value requires
`--raw-store-dir`, and a season with no game log raises, partial or not. Other level checks: the xfg
gap band (0.03 from 2019, 0.10 before; waived before the due date), and the play-type
Synergy / box points band [0.70, 1.05] (per team for a complete season; for a partial one
the league-wide ceiling always and the full band plus the per-team ceiling past its due
date). Play-type input gaps: a complete season raises on any (team, play type) with no
Synergy row (defense leaves out Transition, Cut, OffRebound and Misc, which Synergy never
captures; those `adj_def_ppp_` cells are null). A newest
season with no input past its due date fails the run. Each card season row carries `partial`, `games`, the level
measurements (play-context also its `lineup_min_poss`), `sdv_py_version`, `generated_at` and an input fingerprint (raw-store
commit sha, shots parquet sha256). The card is uploaded only after every data file
uploaded. The raw store must be a local checkout (http roots are refused).
Floors sit below the values observed 2026-12-13 (constants and observations in
`value_stages.py`); never lower one to make a build pass.

Cron line (droplet, ET; documented here, not installed -- add it only after one manual
`--publish` run of each stage, including play-context's first full-history run that measures its
game coverage, has been checked):

```cron
30 5 * 10-12,1-6 * cd /mnt/sdv_repos/hoopR-nba-stats-data && scripts/run_value_stages.sh --publish
```

## Operability (Track C steps 2–6)

- `models/manifest.yaml` — single home for the model/stage list (guarded by `tests/test_model_manifest.py`).
- One model = one numbered pipeline, flat in `python/` beside the data stages; run subsets with `scripts/nba_models.sh`.
- Compute-on-demand / enrichment surfaces: no fitted artifacts to commit, no fingerprint skip (living upstream inputs), card sidecars carry per-publish metadata.
- Additive artifact (2026-09-01): `nba_player_impact_spm_coefficients.json` — one record per season with the fitted offense/defense SPM coefficient vectors, feature names, the fit population's feature SDs, and the train-time fit metrics. Written by the build; rebuildable from published seasons + the committed raw store with `python -m nba_model_publish spm-coefficients --seasons 1997:2026 --raw-store-dir <hoopR-nba-stats-raw> --out docs/models`.
- Engine individualization (2026-09-01): stages `nba_model_01_possessions` … `nba_model_07_darko` run ONE engine each with parquet handoffs (`build_out/impact_engines/`); `nba_model_08_impact` is the consolidated build+publish and remains the production path.
