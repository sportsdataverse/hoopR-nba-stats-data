# CLAUDE.md — hoopR-nba-stats-data

Reshaper + release uploader for the **NBA Stats API** (`stats.nba.com`). Distinct
from the ESPN-sourced `hoopR-nba-raw` / `hoopR-nba-data`. Output is consumed
downstream by the **hoopR** R package via `load_nba_*()` (through
`sportsdataverse-data` releases). Package `hoopR.nba` v0.0.1, CC BY 4.0.
Authors: Saiem Gilani (cre); Jason Lee, Billy Fryer, Ross Drucker (ctb).

> **This repo does not scrape, and it is no longer R.** Capture lives in
> `hoopR-nba-stats-raw` — **not a placeholder**: it holds the committed
> 1996–2026 raw JSON store this repo reads (that claim inverted long ago and
> was corrected in that repo's own docs first). The producer here is
> `python/nba_data_build/`.
>
> **`R/` is empty.** `R/nba_stats_01_scrape_schedules.R`,
> `02_scrape_pbp.R`, `02_scrape_pbp_to_lineup.R`,
> `03_scrape_boxscoretraditionalv2.R`, `nba_stats_draftcombinedrillresults.R`
> and `scripts/daily_nba_stats_scraper.sh` were all deleted at the Python
> cutover; this file listed them under a heading reading "Commands (verified)".

## sportsdataverse SPM default (2026-11-26)

`train_spm`'s default is the published equal-weight fit (`SPM_ALPHA` 100, adjusted-RAPM prior scale 2). From
sportsdataverse-py #1331 (`eb8cf71`) on, a rebuild on any later lock reproduces the published `spm` / `adj_rapm`.
Rebuilding NBA and WNBA 2024-2025 from the raw store matched the release to 1e-13. The normal lock bumps can move
past `d192fe2` again. The minute-weighted SPM (#1309) is opt-in only:
`train_spm(..., weight="min", alpha=SPM_ALPHA_WEIGHTED)` with `ADJ_RAPM_PRIOR_SCALE_WEIGHTED`. It is not
published, because it fails the NBA `r_rapm_adj_min` publish floor. Do not switch the producers to it without an
owner decision and a full republish of every season. Record: ClaudeCowork `notes/2026-11-25-spm-retrain.md`
(ACC-2026-0001).

## Commands

```sh
# Daily flow (the workflow calls this same script)
bash scripts/daily_nba_stats_python_processor.sh -s 2025 -e 2025

# Direct reshape (RAW_ROOT may be a local checkout or a raw.githubusercontent URL)
python -m nba_data_build.reshape --root <hoopR-nba-stats-raw>/nba_stats/json --seasons 2025

# Runbook helpers
bash scripts/hydrate_raw_store.sh          # clone-free hydrate of the raw store
bash scripts/leaguedash_backfill.sh        # league-dash cube, BUILD-ONLY; .done_<mode>_<season> on rc 0
bash scripts/leaguedash_backfill.sh -s 2026 -e 2026 -n   # ...plan uploads, upload nothing
python -m nba_data_build.leaguedash_cli --seasons 2026 --publish   # publish (deliberate)
python -m nba_data_build.synergy_cli --seasons 2024 2025          # synergy cube, BUILD-ONLY
python -m nba_data_build.synergy_cli --seasons 2024 --publish     # publish (deliberate)
python -m nba_data_build.matchups_cli --seasons 2024 2025         # matchups, BUILD-ONLY
python -m nba_data_build.combine_cli                              # draft combine, BUILD-ONLY
python -m nba_data_build.hustle_cli --seasons 2024 2025           # hustle, BUILD-ONLY
# ^ the current season of these four is published nightly by scripts/nightly_nba_season_refresh.sh (cron)
python -m nba_data_build.shooting_cli --seasons 2024 2025         # shooting + shot defense, BUILD-ONLY; published daily by nba_shooting.yml
bash scripts/run_impact_backfill.sh        # nba_player_impact full-history backfill, BUILD-ONLY
#   (reads the committed raw store + a FULL possession cache: set SDV_PY_NBA_CACHE_DIR; the script warns if either is missing)
bash scripts/run_impact_backfill.sh 2025 --publish   # ...and upload to the release (deliberate)
python -m nba_model_publish impact --seasons 1997:2027 --out out/impact --raw-store-dir <raw>/nba_stats/json --possessions-from-release   # the same rebuild in minutes, from the published possession files; what nba_models.yml runs, by hand or by itself after finished seasons' possessions are republished. BUILD-ONLY (--publish uploads)
python3 python/nba_model_publish/refit_check.py   # are the published ratings still fit on the published possessions? (read-only; nba_models.yml's first step)
#   --plan (needs the venv) lists the ranges that can publish and rewrites blocked_seasons.json. One refused season stops its whole
#   `impact` run, so publish around it, oldest range first: 1998:2003, then 2005:2027.
#   A range that starts after 1997 (the nightly's one season) takes the earlier seasons from the published nba_player_impact files:
#   they are the adj-RAPM prior. BOBAN doesn't need them: a finished season's comes from boban/history.parquet, the current one's from
#   boban/pack_<season>.zip by boban/rate.py, which has an environment of its own. Each October needs a new pack first: boban/README.md.
bash scripts/nightly_nba_impact.sh --dry-run         # current season, plan only, no commit
python -m nba_model_publish current-impact --seasons 2007:2026 --out out/ci --raw-store-dir <raw>/nba_stats/json   # BB-D39 current rating, BUILD-ONLY (--publish uploads nba_current_impact)
#   published daily in season by .github/workflows/daily_nba_current_impact.yml (when hoopR-nba-stats-raw pushes last night's
#   captures, about 08:20 ET; backstop 16:30 UTC, Oct 20-Apr; release only, no commit):
#   the same command with --possessions-from-release and an https raw store, so no checkout of the raw repo. Dispatch it by hand
#   with `seasons` / `dry_run` (default true) to rebuild an earlier season.
#   --stat-memory builds the unpublished per-stat version instead (models/REGISTRY.md); --publish is refused with it
bash scripts/weekly_nba_current_impact.sh --dry-run   # the same build from a local raw store on the droplet, plan only; its Tuesday cron is superseded by the workflow
python -m nba_model_publish d38-append --seasons 1997:2026 --built out/impact --out out/d38   # BB-D38 columns onto the published seasons (--publish)
bash scripts/nightly_nba_impact.sh 2026 --publish    # ...publish AND commit the artifacts
bash scripts/run_value_stages.sh --dry-run           # value stages 10-13 (shot/tracking value, playtype, play context), offline; current season: full build + card, plans the upload, uploads nothing
bash scripts/run_value_stages.sh --stages shot-value --seasons 1997:2026   # history backfill of one stage, build + card only (--publish uploads; see models/REGISTRY.md)
python -m nba_model_publish game-stints --seasons 2026 --out out/gs --dry-run   # stage 14: player stints, lineup units, on/off per game from the published releases; checked against the final scores, uploads nothing (.github/workflows/nba_game_stints.yml, by hand)
python -m nba_model_publish best-stretches --inputs in --out out --dry-run   # stage 15: every player rated over 1 to 5 straight seasons, all seasons at once (.github/workflows/nba_whole_history.yml, by hand, once a year)
python -m nba_model_publish college-to-pro --inputs in --out out --dry-run   # stage 16: men's college seasons linked to the draft and NBA careers (same workflow)
python -m nba_model_publish timeout-habits --inputs in --out out --dry-run   # stage 17: timeouts by team and coach, 1997 on (same workflow); add a new season's head coaches to python/nba_model_publish/data/nba_head_coach_runs.csv first
python scripts/export_box_prior_models.py <OUT> --next 2027   # rewrite models/box_prior_v2.json (BB-D38/D39 box prior) from <OUT>
#   = sportsdataverse-py tools/fit_box_prior_v2.py `panel` + `prior` output. Once a season completes: extend that tool's hard-coded
#   SEASONS / GATE_SEASONS through it, rerun `panel` and `prior` into <OUT>, then --next the new season. Skip the extension
#   and the rewrite drops the completed season's record and trains the new prior without it (exit 0 either way).
bash scripts/run_v3_backfill.sh -s 1997 -e 2026   # Program V v3 backfill (resumable)
PYTHONPATH=python python -m nba_data_build.v3_backfill --league 20 -s 2025 -e 2025 --raw-root <hoopR-nba-stats-raw>   # G League schedule, plays, possessions, lineups -> v3_staging/nbagl_*; publishes nothing
PYTHONPATH=python python -m nba_data_build.nbagl_release -s 2025 -e 2025 --raw-root <hoopR-nba-stats-raw> --staging v3_staging   # checks every game against its box score; --execute uploads the seasons that pass to nbagl_stats_*
python -m nba_data_build.nbagl_referees_cli --seasons 2027 --dry-run   # G League referee crews -> nbagl_stats_referee_assignments; runs in the nightly season refresh
bash scripts/daily_transactions.sh -n   # NBA, G League and WNBA transaction logs -> {nba,nbagl,wnba}_stats_transactions; a year-round cron at 07:40 ET saves the raw files first (raw stage 17) and uploads the seasons that changed
bash scripts/run_v3_cutover.sh -s 1997 -e 2026    # D26d cutover -- DRY RUN by default
#   Rebuilding finished NBA seasons: .github/workflows/nba_v3_rebuild.yml (by hand, dry run by default). It uploads the play-by-play,
#   possessions and lineups only when every season built, passed the gate and equals ops/v3_rebuild_fingerprints.json, the reviewed test
#   build. For a new rebuild: test-build with v3_backfill, compare with the published files, then record it with
#   `python -m nba_data_build.v3_fingerprint -s 1997 -e 2026 --staging DIR --write ops/v3_rebuild_fingerprints.json`.
bash scripts/nightly_nba_season_refresh.sh         # droplet cron: current-season v3 + leaguedash publish
bash scripts/nightly_nba_season_refresh.sh 2027 -n # ...build + gate + plan, upload nothing
PYTHONPATH=python python -m nba_data_build.schedule_republish --season 2013 --games 0021201214   # publish a finished season's corrected, committed schedule; PLAN ONLY (--execute uploads). Run by hand through republish_schedule.yml; docs/GAME_RECONCILIATION.md
python -m nba_data_build.warm_possession_cache 2000:2024   # warm the possession cache
```

Env: `HOOPR_NBA_STATS_RAW_ROOT` overrides the raw store location,
`HOOPR_NBA_STATS_PYBIN` the interpreter (the workflow sets both). The driver
fails fast when the raw store has no `playbyplayv3/` rather than compiling zero
games and reporting success.

**`leaguedash_backfill.sh` builds; it cannot publish.** It writes under
`build_out/` and has no upload path at all — `-n` plans a publish without
uploading, and `-p` is a usage error. It used to pass `--publish`
unconditionally and upload after every season, leaving a live release one stray
invocation away from a rewrite — the same hazard as the R creation stages that
overwrote three WNBA 2025 tags. An opt-in flag was rejected as the fix: a flag
can be typed by accident or copied out of a runbook line, whereas a script
carrying no upload path cannot publish at all. Publishing is the deliberate
module invocation
`python -m nba_data_build.leaguedash_cli --seasons <y> --publish`.

**`synergy_cli` compiles `nba_stats_synergy` from the raw store and makes no
network calls** -- every payload is already committed in `hoopR-nba-stats-raw`
(22 season dirs, 1,096 files, 88 variants). It writes one asset per
`(variant, season)` and **never writes a zero-row asset**: seasons 1996-97..2005-06 and
the in-progress season return well-formed payloads with an empty `rowSet`, and
publishing those is exactly how 84 schema-only `ncaa_baseball` assets reached a
release and had to be deleted. Default seasons are 2016-2026 (END years), the measured range
that actually carries rows. `R/nba_stats_synergyplaytypes.R` is the language
twin (no `sportsdataverse_save()` -- publishing stays on the Python path).

**`matchups_cli` and `combine_cli` are the same compile on the other two layouts.**
`nba_stats_matchups` carries BOTH `leagueseasonmatchups` and `matchupsrollup`,
so asset names are endpoint-prefixed -- the two use identical stems and would
otherwise overwrite each other. **Its `leagueseasonmatchups_playoffs_*` assets
are DERIVED** from the season's playoff `boxscorematchupsv3` games (`004…`):
stats.nba.com returns no playoff rows for that endpoint (0 rows, HTTP 500 for any
`PORound`), and the per-game sum reproduces the official regular-season pair
table exactly (2024-25 and 2025-26). A real non-empty playoffs payload always
wins. Do not "fix" this with `matchupsrollup`: it has no offensive player, and
from 2025-26 it no longer agrees with the pair table. `nba_stats_draft_combine` is the five
`draftcombine*` endpoints, flat `{year}.json`, and is distinct from
`nba_stats_draft`, which is draft HISTORY and carries no measurements. Measured
default ranges (END years = dir = asset year): matchups 2018-2026, combine 2001-2027
(the 2000-2026 combines). All three share
`raw_compile.py`, whose empty-frame skip is the real guard.

**`hustle_cli` is the fourth, and the one where the empty-frame skip is not
enough.** `nba_stats_hustle` carries `leaguehustlestatsplayer` +
`leaguehustlestatsteam` on the same `{season}/{season_type}_{per_mode}.json`
layout as matchups, so it is that CLI with the endpoint names swapped -- both
stamp through the shared `raw_compile.stamp_season_type_per_mode`, because a
divergent second copy of that grammar would not fail, it would stamp a playoff
frame as regular season. Default 2016-2026 (END years; 2013-14 and 2014-15 answer a
valid zero-row envelope), and:

- **2015-16's REGULAR SEASON is 2 games and is dropped; its PLAYOFFS are
  complete and are kept.** 147 players / 15 teams / `max(g) == 2` against 211
  players / all 16 teams / `max(g) == 24` -- consistent with the league having
  launched hustle tracking at the 2016 playoffs. 147 rows is not an empty frame,
  so the empty-payload guard writes it happily and a consumer reads 256
  league-wide deflections as the 2015-16 regular season, against 38,174 the
  following year. Hence `hustle_cli._THIN` and the new `skip=` predicate on
  `compile_season_dirs`: a coverage floor scoped to the season TYPE, so dropping
  the trial does not also throw away a complete playoffs. The raw store keeps
  all four variants -- capture records what upstream served; this is the publish
  decision layered on top.
- **Player rows sum EXACTLY to team rows**, every season, both season types,
  across deflections / contested shots / screen assists / charges drawn / box
  outs. That identity is the family's real integrity gate -- it exercises the
  capture, the parse and the id handling at once -- and is kept runnable as
  `tests/test_hustle_cli.py::test_player_rows_sum_to_the_team_rows` (marked
  `archive`; it needs the raw store).

**`shooting_cli` is the fifth, and the one that STACKS its slices.** `nba_stats_shooting`
carries nine tables from seven endpoints: shot locations by zone for players and teams, own
and opponent (END years 1997 on), tracked shots for players, teams and opponents, and shots
defended by players and teams (2014 on). Four things to keep:

- **One asset per table and season**, `{table}_{season}.parquet`, with `season_type`,
  `per_mode` and `defense_category` as columns. One asset per raw file would be about 1,260,
  and a GitHub release holds 1,000. The build takes about 10 seconds for all 31 seasons.
- **A season type is all or nothing.** Stacked, a slice that failed to download would just be
  missing rows, so some slices with rows and some without raises `IncompleteSeasonError`; so
  does a payload whose `parameters` contradict its file name. The rest publishes, exit code 1.
- **Shot defense names its five stat columns differently in each category**; `_DEFENSE` maps
  them onto `d_fgm`, `d_fga`, `d_fg_pct`, `normal_fg_pct`, `pct_plusminus`.
- **Don't add player shot defense up to teams.** It matches the team rows exactly in 2014 to
  2017, runs 9 to 11% over them in 2018 to 2025, and 1% under in 2026. Shot-location player
  rows do add up to the team rows, in every zone.

**`hustlestatsboxscore`, the PER-GAME half, is stage 31, `game_hustle`, in the reshaper**
(tag `nba_stats_game_hustle`, END years, floor 2016). It is the plain `resultSets` envelope,
one row per (game, player); do not use `boxscorehustlev2`, the nested envelope ruled out with
the rest of the `boxscore*v2` family. Four things to keep:

- **A game with no hustle data answers with ONE placeholder row whose ids are blank.** The
  per-game builder stamps `game_id` over every row, so `_game_result_set` drops any row whose
  own `GAME_ID` is not the file's. `HUSTLE_STATUS` alone does not tell those games apart.
- **The 2015-16 regular season is left out** (9 games have rows), as `hustle_cli` leaves its
  totals out. The 2016 playoffs are complete.
- Counts arrive as floats and are cast to Int64; a fractional one stops the build.
- **Upstream serves an untracked count as 0; the build makes it null**: box outs and the off/def loose-ball
  split before 2018 (END), and contested shots, screen assists and box outs in a game where nobody has a
  contested shot (nine 2018-19 games). Per-game sums do not match the season totals exactly, on the
  league's side: files downloaded again equal the saved ones (NM-0625). Don't chase the gap.

**`gamerotation` is stage 32, `game_rotations`** (tag `nba_stats_game_rotations`, END years, floor
2016; before that upstream answers empty for most games). One row per (game, player, stint), both
teams' result sets bound with `side`. Clocks are TENTHS of a second of game time. Three things to keep:

- **Upstream serves 131 of 29,239 team games broken** (stints missing, inverted, or other players').
  Rows are kept as served and `rotation_complete` is false on them. The test is that the stints add up
  to five players for a real game length; a sweep for five on the floor at every moment flags the same
  131, so don't add one. Only 0022600009 and 0022600142 pass it and still miss the box score minutes.
- It is part of the daily compile, and `--publish` creates a missing tag: merging a new dataset
  publishes its current season on the next run. Past seasons need a dispatch.
- The lineup builds read the raw files themselves (`process/from_raw.py`), not this table.

**official.nba.com is stages 33-34, `l2m` and `referee_assignments`** (2026-12-28, tags `nba_stats_l2m` and
`nba_stats_referee_assignments`, floors 2019 and 2016). hoopR-nba-stats-raw stage 08 saves the league's JSON;
`reshape/official_nba.py` builds both with sportsdataverse-py's parsers. Four things to keep:

- **Take a crew only from the listing on the schedule master's date.** A postponed game is listed on both days and a
  called-off one once. Without that, 24 games of 2021 carry the wrong crew. 2019-04-03 repeats the next day's file, so
  its 12 games have none.
- **The feed spells the possession id `posId`** in 2026-27 (and in 0022400063), `posID` before; the build reads both.
- **The season listing goes through the GitHub contents API**, which stops at 1,000 files. A season has under 500 of
  either; a season that reaches 1,000 needs the git trees API.
- The daily build is scheduled for 07:00 UTC, but GitHub started it between 7:52 AM and 12:41 PM ET on December 16 to 29,
  2026. The raw capture lands about 8:15 AM ET, so a game's crew is usually published the next morning, and a day later when
  the build starts first. A report is posted the afternoon after its game, so it usually
  follows one morning after the crew; both can arrive in one build when an earlier one missed the crew.

**`rolling_windows` is stage 17, derived from the committed `shots` tree** (F3b-T2,
2026-10-01). sdv-py's `shot_events` + `rolling_windows`: every shooter's last 50 /
200 field-goal (`fga`) and three-point (`fg3a`) attempts against the window before,
the window entering the season and the career before it, regular season + playoffs
only, ids as TEXT with `id_source = "nba_stats"` (exempt from the Int64-id test like
`metric_curves`). Windows cross seasons, so a build reads the season's shots (this
run's frame, else `{--base}/shots/parquet/shots_{E}.parquet`) PLUS every earlier
committed shots season since 1997 -- for that season's shooters only, which cannot
change a row (`tests/test_rolling_windows.py` pins it against the full league) --
dated by the committed schedule master's `game_date_est` (it carries every game
through next season, so a game is dated the night it is played; it agrees with
`nba_schedule_{E}` on all 40,961 games). A backfill season therefore needs every
earlier season's shots committed first. Publishes to `nba_stats_rolling_windows`
(`rolling_windows_{E}` + rds + csv) and commits `nba_stats/rolling_windows/parquet/`
through the generic sync loop. Seasons are END years in and out (no START offset).

**`metric_curves` is stage 18, derived from the committed `shots` tree** (F4-T4,
2026-10-01). sdv-py's
`sportsdataverse.analytics.metric_curves` over one season's shots: FG% by shot distance for
the league, every team and every shooter, 1-ft bins to 35 ft then 35-50 and 50-95,
regular season + playoffs only (`season_type_id` 2/4 -- play-in and Cup final are
not counted), ids as TEXT with `id_source = "nba_stats"` (the cross-league
contract; `MetricCurves` is the one model exempt from the Int64-id test). In the
daily run it derives from the shots frame the SAME invocation just built; a
standalone run (`--datasets metric_curves`) reads `{--base}/shots/parquet/shots_{E}.parquet`
(default `nba_stats`, relative to the repo root) and needs no raw store. Publishes
to `nba_stats_metric_curves` (`metric_curves_{E}.parquet` + rds + csv; the tag body
is `datasets.RELEASE_NOTES`) and commits `nba_stats/metric_curves/parquet/` through
the processor's generic sync loop -- no driver change. Backfill 1997-2026 per
season from the committed tree; no sdv-py loader yet (`PKG_FUNCTION` unlisted).

**Inside the Game is stages 21-26** (2026-12-07): `shot_quality`, `gravity`,
`leverage`, `zone_defense`, `handle_scores`, `dunk_scores`, from nba.com's tracking
leaderboards (`shotqualityleaders`, `gravityleaders`, `leverageleaders`,
`zonedefenseteamleaders`, `handlescore`, `dunkscoreleaders`). Their payloads are flat
`{params, <rows key>: [...]}`, not `resultSets`, so `reshape/inside_the_game.py` builds
them (`Dataset.result_set` names the rows key). The raw store files them as
`{endpoint}/{E}/{regular-season|playoffs}.json`; zone defense adds the API's `type` as
`_{defense|offense}` and publishes it as a `type` column, because each participating team is
measured twice (30 in the regular season, 16 in the 2025-26 playoffs). `season_floor` 2026 (every earlier season is HTTP 500; dunk score 2025).
The leaders endpoints filter to qualified players server-side (observed 2025-26
regular-season minima: FGA >= 455 for shot quality, GP 55 for gravity and GP 57
for leverage; the playoff bar is lower) and handle score serves only
handles scoring 60+, so absence from these tables is not absence of tracking. Ids are
Int64 (`passer_id` / `shooter_id` 0 publish as null), `game_id` zero-padded text,
`game_date` a Date, handle score's `VIDEO_DATA` flattened to `video_*`. Tests run on
real 2025-26 payloads in `tests/fixtures/inside_the_game/`. The tags carry nothing until
`hoopR-nba-stats-raw` captures these endpoints (its sdv-py pin and `ENDPOINT_MIN_SEASON`
floors); the daily processor then picks them up like any registry dataset. Backfill once
captured: `python -m nba_data_build.reshape --root <raw>/nba_stats/json --seasons 2025 2026
2027 --datasets shot_quality gravity leverage zone_defense handle_scores dunk_scores
--out <fresh empty dir> --publish` (a fresh `--out` so a stale asset left in `build_out`
cannot be published over a good one), then copy each built `<key>_<E>.parquet` into
`nba_stats/<key>/parquet/` and commit it, as the daily processor does (or run
`scripts/daily_nba_stats_python_processor.sh` for those seasons, which does both). A capture
the builder cannot read (unparseable, an error envelope, an unknown variant, a lost id
column) raises and halts that season's whole run, like any builder failure here: a failed
run is recoverable, a release quietly missing a season type is not.

**`team_strength` is stage 30, derived from the committed v3 possessions + schedules.**
sdv-py's `nba_team_strength_from_frames` over `nba_stats/possessions/parquet/nba_possessions_{E}.parquet`
and `nba_stats/schedules/parquet/nba_schedule_{E}.parquet`: one row per (season, team), regular
season only, 77 columns (adjusted ratings, SOS, SOV, pace, four factors, each with
`_rank` / `_pct` / `_n`). It never reads the raw store. `nightly_nba_season_refresh.sh` rebuilds and
publishes it right after the v3 files land; nothing else does. A run that names no dataset
(the daily compile) leaves it out (`datasets.NIGHTLY_ONLY`), because publishing follows every
build and one raise would upload nothing for that season. A season with no possessions from a
played regular-season game yet is skipped. Wins and losses match `nba_stats/standings` for every completed
season 1997-2026.
**Nightly team strength is enabled.** The first backfill is committed under
`nba_stats/team_strength/parquet/`. The nightly refresh builds the current season from
the updated possessions and schedules. It skips this step if the directory has no committed Parquet files.

**Backfill from the release files, not this tree:** pass `--base <dir>` holding
`possessions/parquet/` and `schedules/parquet/` downloaded from the release, and an empty `--out`
(a publish uploads whatever it finds there). The tree matched the release for every season on
2026-12-23, but it is a copy and can fall behind a release-only rebuild.
Tag `nba_stats_team_strength`.

**One hand-run `archive` test fails on that tree** (CI skips it):
`test_history_diagnostic_distinguishes_count_and_rating_gaps`, which compares 2022 possessions with an older saved
ratings file. `test_retained_release_matches` passes for 2025 and 2026 since the ratings were refit on 2026-12-23; it
fails again whenever the possessions are republished, until `nba_models.yml` has refit the ratings.

**The www.nba.com game reports are stages 27-29** (2026-12-12): `game_report_shots`,
`game_report_spotlights`, `game_report_moments`, from nba.com's Inside the Game "blueprint"
page per game (www.nba.com, not stats.nba.com). hoopR-nba-stats-raw stage 05 captures one
report per finished game as `blueprint/{E}/{game_id}.json` from a Windows scheduled task
(www.nba.com is verified only from a residential connection); `reshape/inside_the_game.py`
parses each with sdv-py's `parse_nba_game_report` (the frames publish as sdv-py documents them,
plus `season`) and reads a season once for all three datasets. A local root lists the captured
files; the nightly's URL root cannot list, so it reads the committed schedule master's finished
games (`game_status` 3) and skips the ones never captured. A report whose header names another
game raises. `season_floor` 2027 (no earlier game has a report). Tags `nba_stats_game_report_*`
(init script); sdv-db's catalog already carries the three tables (Hobby tier and up).

**`boxscorematchupsv3` is stage 16, `game_matchups`, in the reshaper** -- not in
`matchups_cli`. Its 25,732 PER-GAME payloads are the v3 envelope
(`{meta, boxScoreMatchups}`), not the `resultSets` shape the season compiles
use, and it publishes to its own tag `nba_stats_game_matchups` on the reshaper's
conventions (END-year asset names, parquet + rds + csv) rather than the season
compiles' parquet-only assets. Two things about it are load-bearing:

- **The outer player is the OFFENSIVE one; the nested `matchups[]` are the
  defenders.** nba_api's parser cannot be cited here -- it names the outer loop
  variable `_def_pl` while its own headers suffix the outer fields `Off`, inside
  one file. Measured instead on the committed 0022300001 fixture: summing an
  outer player's matchup `playerPoints` reproduces THAT player's own points from
  `boxscoretraditionalv3` (Mitchell 38 = 38, Allen 10 = 10, Mathurin 5 = 5).
  Inverting it would silently mislabel every defensive metric built on the tag,
  so `tests/test_reshape_matchups.py::test_outer_player_is_the_offensive_player`
  keeps the measurement runnable.
- **`season_floor=2018`** (2017-18, END year). 14,197 of the 25,732 payloads are well-formed EMPTY
  envelopes, not capture gaps: nothing before 2016-17, and 2016-17 itself has
  only 21 of its 1,414 games. Publishing a 1.5%-covered season would advertise
  coverage we do not hold, which is the `ncaa_baseball` failure in another
  costume. 2017-18 onward is complete (1,304-1,322 games per season;
  2,160,589 rows over the nine seasons).

**`run_impact_backfill.sh` also builds by default, but keeps a publish path.**
`nba_model_publish impact` requires `--publish` to touch the release; without
it the run builds and exits 0. The stronger no-upload-path-at-all treatment
was rejected HERE because this publisher is wired. **Correction 2026-09-02:**
the "daily droplet cron" this paragraph originally cited did not exist — the
crontab had no `nba_player_impact` entry. One exists now, but it drives
`scripts/nightly_nba_impact.sh`, not this script: `0 4` on the NBA window
(Oct 18-31, Nov-Dec, Jan-Jun, Jul 1-12), passing `--publish`. The publish-path
argument still holds for THIS script, which is the multi-hour full-history
backfill and would become a silent no-op without it. The runbook backfill line
passes `--publish`; `tests/test_impact_publish_optin.py`
pins both halves. `--dry-run` still plans the upload and beats `--publish`.

`daily_nba_stats_python_processor.sh` remains a publisher by design, so read a
script's header before running it.
`wehoop-wnba-stats-data/scripts/leaguedash_backfill.sh` is this script's twin —
change both together.

## Conventions

- **Seasons are END year** (`2026` = 2025-26) everywhere: every CLI `--seasons`,
  every published asset, and BOTH halves of the raw store (season-level dirs were
  re-keyed from START to END on 2026-09-30), so there is no START/END shift in
  any reader. Several stats.nba.com endpoints also need the span spelling `"2023-24"` and return a
  silent zero-row frame for a bare year — the shared engine owns that spelling.
- This repo makes no stats.nba.com requests. Capture bugs belong to
  `sportsdataverse.scrape.stats` (the shared engine behind both stats-raw
  twins); parsing/schema drift belongs to `sportsdataverse-py`.
- polars 2.x modern API only; snake_case.
- Daily commit subject `NBA Stats Update (Start: YYYY End: YYYY)` is **load-bearing** —
  downstream daily-update tooling parses the years out of it (`scraper_commit_format_loadbearing`).
- Pipe style: magrittr `%>%`, 2-space indent, snake_case. Never add AI co-author trailers to commits.

## Inputs / Outputs

- **Input:** NBA Stats API via hoopR. **Output committed to git** (the intentional SDV pattern).
- Raw per-game JSON: `nba_stats/json/pbp/{padded_game_id}.json` (flat, ~1300 files/season).
- Aggregates: `nba_stats/pbp/{csv,rds,parquet}/play_by_play_{season}.*` (csv is `.csv.gz`),
  `nba_stats/schedules/{csv,rds,parquet,qs}/schedule_{season}.*` (both R-era; see the
  schedule-master note below for what replaced the schedule family).
- `run_and_commit()` commits each script's output independently (schedules first, pbp last)
  so a slow/empty-cache pbp pass can't block the schedule commit.

### Python v3 reshaper (`python/nba_data_build/reshape/`, PR #18)
- Separate build+publish path that rebuilds the classic `nba_stats_*` release
  datasets from the **unified raw store** in the sibling `hoopR-nba-stats-raw`
  (`nba_stats/json/{endpoint}/{season}/`), reading the **v3** endpoints. Full
  replacement, not parity — the v3 schema is the new contract. Mirrors the WNBA
  reshaper (`wehoop-wnba-stats-data`).
- Entry: `python -m nba_data_build.reshape --root <store> --seasons … --publish`,
  or the sdv-orch-facing wrapper `scripts/daily_nba_stats_python_processor.sh -s -e`.
  **Droplet-safe** (reads committed JSON, uploads via `gh`, no stats.nba.com calls)
  — it is the `data.build_py` stage in sdv-orch's `nba_stats` pipeline.
- Ships **parquet + rds + csv** to 15 `nba_stats_*` tags (`hoopR_data` rds stamp).
  **Retired 2026-09-30:** the legacy `pbp` (`play_by_play_{E}`) and `schedules`
  (`nba_stats_schedule_{E}`) reshapes and their stage shims 08/10 -- they duplicated
  v3 `nba_play_by_play` and `player_game_logs`. `shots` still derives from an
  in-memory pbp frame. The `nba_stats_pbp` / `nba_stats_schedules` TAGS live on,
  fed by the nightly v3 refresh (`nba_play_by_play_{E}` / `nba_schedule_{E}`).
  All 19 tags this repo owns (those 15 + `nba_stats_rolling_windows` + `nba_stats_metric_curves` + the Program V cutover's
  `nba_stats_possessions` / `nba_stats_game_lineups`) are provisioned by
  `ops/init/0000_create_hoopr_nba_stats_releases_init.sh`. **Neither `gh release
  upload` nor `run_v3_cutover.sh -x` can CREATE a tag** — upload fails on a
  missing release and the cutover dry run cannot warn (`remote_assets()` returns
  `{}` for both "absent" and "empty"), so run the init script first whenever the
  pipeline gains a new release target.
  Every store dir is the season END year (`dir = season`, no split since the
  2026-09-30 re-key); `--seasons` is END. `lineups` floor 2008; history 1997–2026.
  **These tags have no hoopR loader** — `load_nba_*` read ESPN tags; the
  `nba_stats_*` tags are a standalone product (see memory `nba_stats_tags_standalone`).
- **Draft is NOT built yet:** `drafthistory` is uncaptured in `-raw` (0 files) and
  needs a live stats.nba.com scrape off-droplet. The other 14 datasets are complete.
- The R scrapers above remain the **capture** path; the reshaper is the **build+publish**
  path from that captured raw.

### What the tree commits: parquet, every season (2026-09-30; model rule 2026-09-02)

**Tree rule (owner, 2026-09-30): every compiled dataset's PARQUET is committed
for every season** under `nba_stats/{key}/parquet/` (key = release tag minus
`nba_stats_`); releases carry all three formats, the tree carries parquet only —
no rds, no csv. This supersedes D36's release-only stance (2026-08-07) for
parquet. Writers: the daily processor (reshaped datasets, per season),
`nightly_nba_season_refresh.sh` (v3 families + leaguedash, current season),
`nightly_nba_impact.sh` (`nba_player_impact` parquet + `*_card.json` — the MERGED card: the
release card is canonical, the `impact` CLI overlays only the seasons it publishes onto it via
`builders.merge_model_card` before any upload and keeps the full-history gates unless the
publish covers every season; `python -m nba_model_publish card-merge` for manual uploads;
`nba_player_impact_spm_coefficients.json` likewise -- `merge_spm_coefficients` / `spm-merge`
keeps one record per PUBLISHED season, never a build dir's sidecar as-is;
twin of the WNBA card-merge). A new
dataset lands its committed parquet in the same change;
`/mnt/sdv_repos/bin/stats_release_audit.py` flags any released parquet with no
committed copy (NO-COMMIT). Every file in `nba_stats/{key}/parquet/` is an asset of
`nba_stats_{key}`. The one committed-only family, the R-era v2 play-by-play the v3 gate
compares against, lives OUTSIDE that tree at `archive/nba_stats_pbp_v2/play_by_play_v2_{E}`
(END-named; moved out of `pbp/parquet/` 2026-09-30) because no release tag carries it.

**Schedule master (stage 99, spec D34).** `python/nba_stats_99_schedule_master_creation.py`
builds `nba_stats_schedule_master` / `nba_stats_games_in_data_repo` /
`nba_stats_schedule_coverage` (all committed) from the raw store's
`scheduleleaguev2/{E}.json` for EVERY season present (1997..next season; every season type incl.
preseason, play-in, NBA Cup), `season` = END-year Int. The `in_*` flags are read off the
committed tree -- game id present in `nba_stats/{key}/parquet/{stem}_{E}.parquet`, with `in_pbp`
on the v3 `nba_play_by_play_{E}` and the map explicit in `master.FLAG_SOURCES` (not the
registry); a missing file is False. The daily processor runs it once at the end with
`--raw-root "${RAW_ROOT}"` (the URL in CI). The R-era per-season
`schedules/parquet/schedule_{E}` family (the old "D34 schedule family": missing seasons and
playoff/play-in games, span-string `season`, the R-only `PBP` column) was **retired
2026-09-30**, and the R twin no longer writes it or an R master.

The pre-cutover `*_v3` strays (`pbpv3/`, `schedule_v3/`, a v3 lineups file misfiled
under `lineups/`) and the schedule csv copies were removed; `pipeline_cli.py`, which still
targeted them, was deleted 2026-09-30. The R twin writes the same END names, parquet only
(plus the archive-only `play_by_play_v2_{E}`, never uploaded). The twin follows the same rule in
`wehoop-wnba-stats-data/wnba_stats/`.

**Per-game coverage (2026-09-30).** The reshape per-game datasets (player/team boxscores,
game_rosters, officials, game_matchups, shots) compile `raw.season_game_ids`: leaguegamelog
regular season + playoffs PLUS the play-in (type 5) and NBA Cup final (type 6) from
`scheduleleaguev2` (owner rule; preseason, All-Star and international stay pbp-only), and every
row carries `season_type_id` (game_id's 3rd char). game_rosters (InactivePlayers) and officials
read `boxscoresummaryv3` when -raw captured it (floor 2025), else v2: v2 has returned blank
Officials/InactivePlayers shells for most games since mid-2024-25. Upstream floors, NOT capture
gaps (v2 and v3 both empty, probed): officials before 2003-04 (END 2004), inactives before
2005-06 (END 2006). Do not chase them.

## Model registry

A row here is mandatory for every new published model/artifact family; "frozen"
is a valid cadence but must be stated explicitly.

| model | artifact(s) | release tag | training data (seasons/source) | fitting script | gates at publish | last retrain | cadence |
|---|---|---|---|---|---|---|---|
| `nba_player_impact` (RAPM / adj-RAPM / SPM / BPM / BOBAN / WAR; one row per player-season-season_type, Regular Season + Playoffs, PlayIn excluded) | `nba_player_impact_{season}.parquet` + `.csv` + `.rds` per season, plus `nba_player_impact_card.json` model card | `nba_player_impact` on `sportsdataverse/sportsdataverse-data` | 1997–2026 END-years (30 seasons): stats.nba.com possessions + player game logs, built offline from the committed `hoopR-nba-stats-raw` store (`--raw-store-dir`, PRs #19/#21); lineup source `auto` (rotation-first, quarter_box fallback) since 2026-10-12, was `quarter_box` -- the nightly pins the same | `python/nba_model_publish/builders.py` (`build_nba_player_impact`) via `python -m nba_model_publish impact` (**publishing is opt-in — `--publish`, else it builds only**); launcher `scripts/run_impact_backfill.sh` (forwards `--publish`; the droplet cron passes it) | TODO — no formal in-repo gate; the model card attests seasons/rows actually built (upstream validation lives in sdv-py's model zoo) | 2026-12-23 (29 of the 31 seasons, after the possessions repost of that morning; 2013 joined that evening, once its schedule was corrected, and 2014-2026 were fit again on it; 1997 and 2004 keep their 2026-12-22 fit, because the coverage guard refuses their reposted files: `nba_stats/player_impact/blocked_seasons.json`) | nightly for the current season (`scripts/nightly_nba_impact.sh`); any range, the full history included, by `nba_models.yml`, which reads the published possession files and commits what it publishes: by hand (`dry_run` defaults true), and by itself when a finished season's possessions no longer match the hash on the model card (owner, 2026-12-23: after every possessions repost; checked each morning on `nba_raw_refreshed` and several times a day, `refit_check.py`). A season the coverage guard refuses keeps its published ratings, is listed in `nba_stats/player_impact/blocked_seasons.json` with the games at fault, and is tried again once its possessions or its schedule change. `scripts/run_impact_backfill.sh` recompiles the possessions game by game instead (hours) |

## Runbook scripts (not dead code)

- `scripts/leaguedash_backfill.sh` — multi-hour resumable full-history leaguedash
  backfill. **Build-only: it has no upload path.** `.done_<mode>_<season>`
  sentinels are keyed by mode so a build pass is never mistaken for a published
  one; `-n` plans uploads without performing them. Run directly from a
  residential terminal. Referenced by nothing in-repo by design — it is a
  user-executed runbook, not pipeline wiring.
- `scripts/hydrate_raw_store.sh` — clone-free raw-store hydrate from the
  `nba-stats-raw-json` per-season release bundles (~30 tarballs instead of ~120k
  per-file URL reads); the CI-friendly way to run a FULL-history impact build.
  Idempotent + resumable (already-extracted seasons skip). Landed with #19/#20.
- `python/nba_data_build/warm_possession_cache.py` — pre-backfill runbook stage despite the
  one-off-looking name: `scripts/P0_DROPLET_RUNBOOK.md` §4a "Parallel cache warm"
  runs it to warm the per-game possession cache so the sequential impact build
  (§4b) is CPU-only.
- `scripts/run_v3_backfill.sh` — Program V (design §9) v3 dataset backfill:
  builds `schedule`/`pbp`/`possessions`/`lineups` per season from the committed
  raw store into `v3_staging/` (which never clobbers the live tree). Resumable —
  a season whose outputs exist is skipped unless `--rebuild`. Operator-run, not
  wired to a workflow: it is a multi-hour job and its output is gated before
  adoption. Verify a run with the §9.3 diff gate, which reconciles v3 against
  legacy where both exist and against the raw store where they don't:

  **Game universe = every season type.** `leaguegamelog` was only ever captured
  at `regular-season` + `playoffs`, so it stays the metadata source where it has
  the game and `scheduleleaguev2/{season}.json` supplies the ids it never covered:
  preseason (`001`), All-Star (`003`), play-in (`005`) and the NBA Cup final
  (`006`). `season_type` is derived from the game-id type digit
  (`v3_backfill.SEASON_TYPE_OF_PREFIX`); digit `9` is an arena hold, not a game,
  and is dropped. Per-era absence is expected, not a failure — no play-in before
  2020-21, no NBA Cup before 2023-24. The gate diffs **core-to-core** (`{2,4}`)
  — both the id-set diff and the score reconciliation — and counts non-core
  staged games as `staged_noncore`, never as a `DIFF`. Points and `W`/`L` are
  filled only from a scored, decided final: an absent `score` stays null, and a
  0-0 "Final" (cancellation, unscored exhibition) gets no fabricated winner.

  **`games_no_pbp` is not `games_failed` — and is not a re-scrape target.**
  Publishing every season type means the schedule carries games upstream served
  no play-by-play for: 1,602 of 40,961 as of 2026-08-12/13, with
  `games_failed=0`. `games_failed` is a game the build could not process and is
  exit-code-worthy; `games_no_pbp` is a *valid* `playbyplayv3` response with
  `actions: []` and is the expected steady state. **Preseason play-by-play
  begins with the 2010-11 season** (END-year 2010 is 0 of 119, 2011 is 119 of
  119); the rest are All-Star exhibitions (30), never-played 2005 Finals
  placeholders (2), and the 2013-04-16 Boston Marathon cancellation (1). Each
  was re-probed live against a same-session positive control. Re-running the
  backfill will not move `games_no_pbp`; a re-capture only ever answers
  `games_uncaptured`. Full accounting: `docs/nba-v3-coverage.md`.

  ```sh
  bash scripts/run_v3_backfill.sh -s 1997 -e 2026    # prints its own tail -f watch command
  PYTHONPATH=python .venv/Scripts/python.exe -m nba_data_build.v3_gate -s 1997 -e 2026
  ```

  The D26d tag swap (retiring the `_v3` tags) is a separate post-gate decision.

  **G League (`--league 20`).** The same build over hoopR-nba-stats-raw's `nbagl_stats/json`
  (its stage 07), 2010 on, written as `nbagl_{family}_{season}.parquet`. The gate and the cutover
  read `nba_*` only, so it cannot be published by accident. Games come from `scheduleleaguev2`
  alone; id digit 5 is the cup there, not a play-in. A game without a usable `gamerotation` takes
  its lineups from the starters and substitutions (`lineup_source` `"pbp"`), because its
  per-period boxes are never captured. Overtimes were 3:00, then 2:00, and nearly all have had no
  clock since 2022-23; `nbagl_release` checks all of them against the box score minutes. In 62
  games of 2013 and 2015 (END years) the box score leaves one player's minutes blank: the check
  then compares him with what the others leave of the team's own minutes.

- `scripts/run_v3_cutover.sh` — Program V (design §9, D26d) cutover publisher:
  moves the staged v3 parquets onto the **production** release tags. **A DRY RUN
  BY DEFAULT** — it re-runs the §9.3 gate, writes a REPLACE MANIFEST to `logs/`,
  and uploads nothing. Publishing needs an explicit `-x` (`--execute`), which is
  the least reversible action in the program: overwriting a release asset
  destroys the previous bytes and `hoopR::load_nba_*()` reads them.

  ```sh
  bash scripts/run_v3_cutover.sh -s 1997 -e 2026            # dry run; prints its own tail -f
  bash scripts/run_v3_cutover.sh -s 1997 -e 2026 -- --allow-diff-file ops/v3_cutover_allowlist.txt
  bash scripts/run_v3_cutover.sh -s 1997 -e 2026 -x         # PUBLISH (after reading the manifest)
  bash scripts/run_v3_cutover.sh -R -x                      # SEPARATE step: retire the _v3 tags
  bash scripts/run_v3_cutover.sh -L -x                      # SEPARATE step: retire the LEGACY assets
  ```

  **The gate allowlist is a reviewed file, not a flag you improvise.**
  `ops/v3_cutover_allowlist.txt` holds one `SEASON:FAMILY=REASON` line per
  explained §9.3 finding, each verified game-by-game against sources that are
  independent of the play-by-play (raw `leaguegamelog` PTS,
  `boxscoretraditionalv3` team totals cross-checked against the player-point
  sums, `boxscoresummaryv2` LineScore). The legacy schedule is **not** such a
  source — it inherits pbp-derived scores, so "legacy agrees with pbp" is one
  source, not two. The manifest renders every applied entry with its reason and
  marks a reason-less one `UNATTRIBUTED`. It is never applied implicitly: pass
  `--allow-diff-file`. Never allowlist a *capture* gap (a game absent from the
  raw store) — that needs a re-capture.

  **The CURRENT season is refreshed nightly** by
  `scripts/nightly_nba_season_refresh.sh` (droplet cron `15 10` ET over the NBA
  window): v3 backfill (fresh per-game cache) -> this cutover for one season with
  `--no-readme --execute` (no allowlist file: an in-season DIFF must page, not
  pass) -> `leaguedash_cli --publish --strict` (no proxy pool = exit 1 before any
  stats.nba.com call; a skipped table, or one that came back empty after an
  earlier run wrote it, = exit 3 after publishing what landed, so the cron alert
  fires; the nightly still copies the published files into the tree on 3). A variant
  stats.nba.com retires mid-season alerts nightly until its
  `build_out/leaguedash/nba_stats_leaguedash/<table>_<season>.parquet` is deleted on
  the droplet or the variant is dropped from `variants()`. A table that lost one
  `(season_type, group_quantity)` slice keeps that slice's rows from the previous
  `build_out/` file, publishes, and also exits 3, every night until the slice answers
  again or that file is deleted (NM-0377). The
  v3 half is a logged no-op until the raw store holds a `playbyplayv3/{season}/`
  capture, so it is inert while the
  `hoopR-nba-stats-raw` scrape cron stays disabled; leaguedash scrapes live
  through the proxy pool regardless. `--no-readme` keeps a one-season run from
  rewriting each tag's README season range; empty (0-row) staged families are
  never published. WNBA twin: `wehoop-wnba-stats-data`, where the same
  operator-only gap froze the 2026 assets for seven weeks.

  **Three formats, always.** Every artifact publishes as `parquet` + `rds` +
  `csv.gz` (`nba_data_build/v3_formats.py`). `hoopR::load_nba_*()` reads the
  `.rds`, so a parquet-only publish ships data hoopR cannot open; the rds comes
  from `sportsdataverse._rds.write_rds` (byte-parity, no R / no `Rscript`) and is
  **verified by reading it back** — shape, column names, and per-column R vector
  type against the source parquet — before it can be uploaded. The csv is gzipped
  per the `ncaa-wbb-hoops-data` convention (GitHub's 2 GiB per-asset limit).

  **The publish is ADDITIVE (decision B).** The END-year assets land *next to*
  the legacy START-year ones rather than replacing them, so an all-`NEW` /
  0-`REPLACE` manifest is the intended outcome, not a defect. That leaves each
  tag carrying two labelings of the same real season — published
  `play_by_play_1996.*` IS 1996-97 and staged `nba_play_by_play_1997.*` is ALSO
  1996-97 — which the manifest's **SEASON-LABEL COLLISION** section enumerates
  per tag, and which a generated per-tag `README.md` (uploaded on `-x`) explains
  to consumers. `-L` (`--retire-legacy-assets`) removes the legacy names once
  consumers have migrated; it refuses any season whose END-year replacement is
  not present and byte-verified on the tag **in every format**, and is never
  bundled with an upload or with `-R`.

  **The v3 per-game lineups publish to `nba_stats_game_lineups`** (decision 3),
  not `nba_stats_lineups` — the latter carries the season-level
  `leaguedashlineups` dataset from stage 04, a different dataset rather than an
  older version, and is left untouched.

  Read the manifest's **WOULD BE DESTROYED** and **SURVIVES UN-REPLACED**
  sections before ever passing `-x`. The gate hard-aborts on any unexplained
  `DIFF`; each explained case needs its own `--allow-diff SEASON:FAMILY` (families:
  `schedule`, `play_by_play`, `build`, and `build_empty` for a season that built no
  game, kept apart so explaining it never waives failed games or a stale engine), which
  is echoed into the manifest — there is no blanket ignore switch. Uploads are
  one asset at a time with a size re-check after each, and stop on the first
  mismatch (`gh release upload` with many files has silently dropped large
  assets). Verified uploads are recorded in `v3_staging/.cutover_receipts.json`,
  so a re-run skips them: the publish is resumable and idempotent.

## Gotchas — NBA Stats headers / rate-limit / proxy

- `R/utils.R` `rate_limit()` is a **trailing-window token bucket** over the shared
  stats.nba.com budget (empirically ~200-300 req / 10 min of *any* type). Tunable via env
  (CI sets them in `daily_nba_stats.yml`): `STATS_RATE_MAX`=250, `STATS_RATE_WINDOW`=600s,
  `STATS_RATE_HITS`=3 (each pbp game budgeted as ~3 endpoint hits). It sleeps until a
  request fits, then records it. Called before every pbp game.
- **Fetch loop must stay sequential** — the comment explicitly forbids `furrr`/`future_map`:
  parallel workers fire simultaneous requests that blow the shared budget, and the limiter
  state lives only in the main process. (The `furrr` parallel path was removed.)
- Proxies pulled from a private endpoint by `get_proxy_ips()` (`PROXY_KEY`, `PROXY_PKG`,
  `PROXY_ENDPOINT` — GitHub secrets, wired via Actions env only; **never commit them**).
  pbp uses `next_proxy()` (round-robin, random start permutation); schedules use
  `select_proxy()` (random pick). `httr::RETRY` is used only inside `get_proxy_ips()`,
  not the data fetch. Without secrets, calls go direct and eventually 429.
- Workflow `.github/workflows/daily_nba_stats.yml`: cron `0 7 UTC` gated to in-season
  windows (Oct 18-31, Nov-Dec, Jan-Jun, full-July tail); `workflow_dispatch` takes
  `start_year`/`end_year` and `datasets` (keys separated by spaces; default every dataset, so name
  the key when publishing one table's past seasons). Invokes `scripts/daily_nba_stats_python_processor.sh` (the R scraper driver was deleted at the Python cutover).
- `R/utils.R` top wipes globals then `library()`s everything — keep scripts as separate
  `Rscript` invocations, never `source()` one from another in a live session.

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
| [`python/nba_stats_32_game_rotations_creation.py`](python/nba_stats_32_game_rotations_creation.py) | [`game_rotations`](docs/datasets/game_rotations.md) | [`nba_stats_game_rotations`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_rotations) | — |
| [`python/nba_stats_33_l2m_creation.py`](python/nba_stats_33_l2m_creation.py) | [`l2m`](docs/datasets/l2m.md) | [`nba_stats_l2m`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_l2m) | — |
| [`python/nba_stats_34_referee_assignments_creation.py`](python/nba_stats_34_referee_assignments_creation.py) | [`referee_assignments`](docs/datasets/referee_assignments.md) | [`nba_stats_referee_assignments`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_referee_assignments) | — |
| [`python/nba_stats_99_schedule_master_creation.py`](python/nba_stats_99_schedule_master_creation.py) | [`schedule_master`](docs/datasets/schedule_master.md) | `nba_stats/nba_stats_schedule_master.parquet` (committed) | — |
| [`python/nba_stats_99_schedule_master_creation.py`](python/nba_stats_99_schedule_master_creation.py) | [`games_in_data_repo`](docs/datasets/games_in_data_repo.md) | `nba_stats/nba_stats_games_in_data_repo.parquet` (committed) | — |
<!-- END GENERATED: datasets -->
