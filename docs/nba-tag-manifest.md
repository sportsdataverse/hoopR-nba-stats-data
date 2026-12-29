# NBA Stats v3 reshaper — tag manifest (Phase 0, Task 0.1)

Cross-checks the 15 target `nba_stats_*` release tags against what is live on
`sportsdataverse/sportsdataverse-data` today, and records the one retirement.

- **Source of truth:** `gh release list --repo sportsdataverse/sportsdataverse-data --limit 300`
  (run 2026-07-23; `gh` authed as `saiemgilani`).
- Season labels are start-year throughout (matches the existing `nba_stats_leaguedash`
  asset filenames, which use start years, e.g. `standings_2013.parquet`).

## Live `nba_stats_*` tags today (8)

| tag | created | in target 15? | disposition |
|---|---|---|---|
| `nba_stats_schedules` | 2023-03-30 | yes | **REBUILD** |
| `nba_stats_pbp` | 2023-03-30 | yes | **REBUILD** |
| `nba_stats_player_boxscores` | 2023-03-30 | yes | **REBUILD** |
| `nba_stats_team_boxscores` | 2023-03-30 | yes | **REBUILD** |
| `nba_stats_pbpv3` | 2026-07-03 | no | **RETIRE** (after `nba_stats_pbp` rebuilt + verified) |
| `nba_stats_leaguedash` | 2026-06-24 | no (legacy combined) | **LEAVE** (not fully superseded — see below) |
| `nba_stats_possessions_v3` | 2026-07-03 | no | **LEAVE** (no classic twin) |
| `nba_stats_lineups_v3` | 2026-07-03 | no | **LEAVE** (no classic twin; ≠ `nba_stats_lineups`) |

## The 15 target tags → action

| # | dataset key | tag | source endpoint | action |
|---|---|---|---|---|
| 1 | standings | `nba_stats_standings` | leaguestandingsv3 | **CREATE** |
| 2 | player_season_stats | `nba_stats_player_season_stats` | leaguedashplayerstats | **CREATE** |
| 3 | team_season_stats | `nba_stats_team_season_stats` | leaguedashteamstats | **CREATE** |
| 4 | lineups | `nba_stats_lineups` | leaguedashlineups | **CREATE** |
| 5 | rosters | `nba_stats_rosters` | commonteamroster | **CREATE** |
| 6 | coaches | `nba_stats_coaches` | commonteamroster | **CREATE** |
| 7 | draft | `nba_stats_draft` | drafthistory | **CREATE** (blocked on Phase 3 capture) |
| 8 | schedules | `nba_stats_schedules` | leaguegamelog | **REBUILD** |
| 9 | player_game_logs | `nba_stats_player_game_logs` | leaguegamelog | **CREATE** |
| 10 | pbp | `nba_stats_pbp` | playbyplayv3 | **REBUILD** |
| 11 | game_rosters | `nba_stats_game_rosters` | boxscoresummaryv2 | **CREATE** |
| 12 | officials | `nba_stats_officials` | boxscoresummaryv2 | **CREATE** |
| 13 | player_boxscores | `nba_stats_player_boxscores` | boxscoretraditionalv3 | **REBUILD** |
| 14 | team_boxscores | `nba_stats_team_boxscores` | boxscoretraditionalv3 | **REBUILD** |
| 15 | shots | `nba_stats_shots` | derived from playbyplayv3 | **CREATE** |

**Tally:** 11 CREATE, 4 REBUILD (schedules, pbp, player_boxscores, team_boxscores), 0
decision-needed. `upload_artifacts` in `publish.py` already `--clobber`s and creates missing
releases, so CREATE vs REBUILD is the same publish call — the distinction is only about what
existing content is overwritten.

## `nba_stats_leaguedash` disposition — LEAVE (do not fold/delete)

`gh release view nba_stats_leaguedash --json assets`: **794 assets**, created 2026-06-24,
start-year filenames. It is a broad *combined legacy dump* spanning these families (one
`{family}_{startyear}.{ext}` set each):

```text
standings                                            <- overlaps new nba_stats_standings
player_stats_{base,advanced,defense,misc,scoring,usage}   <- overlaps new nba_stats_player_season_stats
team_stats_{base,advanced,defense,fourfactors,misc,opponent,scoring}  <- overlaps new nba_stats_team_season_stats
lineups_{base,advanced,fourfactors,misc,opponent,scoring,master}      <- overlaps new nba_stats_lineups
player_bio                                           <- NOT covered by the 15 (leaguedashplayerbiostats)
player_tracking_{catchshoot,defense,drives,efficiency,elbowtouch,painttouch,
                 passing,possessions,posttouch,pullupshot,rebounding,speeddistance}  <- NOT covered (leaguedashptstats)
{player,team}_master                                 <- rollup convenience files, NOT covered
```

**Decision: LEAVE it in place.** The three new split datasets
(`player_season_stats` / `team_season_stats` / `lineups`) plus `standings` supersede only
the `player_stats_*` / `team_stats_*` / `lineups_*` / `standings` families. `leaguedash`
additionally carries `player_bio`, the twelve `player_tracking_*` families, and the
`*_master` rollups, none of which are in the target 15 — so the split datasets do **not**
fully replace it. Folding/deleting would drop live content. The new tags coexist with it.
(Revisiting `nba_stats_leaguedash` — porting player_bio / player_tracking / masters — is
out of scope for this port; note it as future work if those families are still wanted.)

## Retirement — `nba_stats_pbpv3`

- `nba_stats_pbpv3` (created 2026-07-03) is the redundant v3 pbp tag folded into
  `nba_stats_pbp` by this port.
- **Retire only after** `nba_stats_pbp` is rebuilt from `playbyplayv3` and verified
  (Phase 5.3): `gh release delete nba_stats_pbpv3 --repo sportsdataverse/sportsdataverse-data`.
- Do **not** touch `nba_stats_possessions_v3` or `nba_stats_lineups_v3` — they have no
  classic twin. In particular `nba_stats_lineups_v3` (on-court possession lineups) is a
  different dataset from the new `nba_stats_lineups` (leaguedash lineups); do not conflate.

## Added after the original 15 — captured-but-never-compiled families

The Phase-0 manifest above scoped the v3 reshaper. Families that the raw store
had already captured but no builder read were compiled later; they are listed
here so the manifest keeps matching what this repo publishes.

| dataset key | tag | source endpoint(s) | driver | assets | rows | seasons (published, END-year) |
|---|---|---|---|---|---|---|
| — | `nba_stats_synergy` | `synergyplaytypes` | `nba_data_build.synergy_cli` | 792 | 177,046 | 2015–2025 (start-year names) |
| — | `nba_stats_matchups` | `leagueseasonmatchups`, `matchupsrollup` | `nba_data_build.matchups_cli` | 54 | 2,505,460 | 2017–2025 (start-year names) |
| — | `nba_stats_draft_combine` | the five `draftcombine*` | `nba_data_build.combine_cli` | 135 | 9,365 | 2000–2026 (draft class) |
| `game_matchups` (stage 16) | `nba_stats_game_matchups` | `boxscorematchupsv3` | `nba_data_build.reshape` | 27 | 2,160,589 | 2018–2026 |
| — | `nba_stats_shooting` | `leaguedashplayershotlocations`, `leaguedashteamshotlocations`, `leaguedashplayerptshot`, `leaguedashteamptshot`, `leaguedashoppptshot`, `leaguedashptdefend`, `leaguedashptteamdefend` | `nba_data_build.shooting_cli` | 194, one per table and season; refreshed daily by `nba_shooting.yml` | 240,732 | 1997–2027 (END-year names; tracked shots and shot defense from 2014) |
| `rolling_windows` (stage 17) | `nba_stats_rolling_windows` | derived from the committed `shots` + schedule master (sdv-py `shot_events` + `rolling_windows`) | `nba_data_build.reshape` | — | — | 1997–2026 once backfilled (F3b-T2) |
| `metric_curves` (stage 18) | `nba_stats_metric_curves` | derived from the committed `shots` (sdv-py `metric_curves`) | `nba_data_build.reshape` | — | — | 1997–2026 once backfilled (F4-T4) |
| `team_strength` (stage 30) | `nba_stats_team_strength` | derived from the committed v3 `possessions` + `schedules` (sdv-py `nba_team_strength`) | `nba_data_build.reshape` | — | — | 1997–2027 once backfilled |
| `shot_quality` (stage 21) | `nba_stats_shot_quality` | `shotqualityleaders` (Inside the Game) | `nba_data_build.reshape` | — | — | 2026–present once captured |
| `gravity` (stage 22) | `nba_stats_gravity` | `gravityleaders` (Inside the Game) | `nba_data_build.reshape` | — | — | 2026–present once captured |
| `leverage` (stage 23) | `nba_stats_leverage` | `leverageleaders` (Inside the Game) | `nba_data_build.reshape` | — | — | 2026–present once captured |
| `zone_defense` (stage 24) | `nba_stats_zone_defense` | `zonedefenseteamleaders` (Inside the Game) | `nba_data_build.reshape` | — | — | 2026–present once captured |
| `handle_scores` (stage 25) | `nba_stats_handle_scores` | `handlescore` (Inside the Game) | `nba_data_build.reshape` | — | — | 2026–present once captured |
| `dunk_scores` (stage 26) | `nba_stats_dunk_scores` | `dunkscoreleaders` (Inside the Game) | `nba_data_build.reshape` | — | — | 2025–present once captured |
| `l2m` (stage 33) | `nba_stats_l2m` | official.nba.com Last Two Minute reports (`official_nba_l2m`) | `nba_data_build.reshape` | — | — | 2019–present |
| `referee_assignments` (stage 34) | `nba_stats_referee_assignments` | official.nba.com daily crews (`official_nba_referee_assignments`) | `nba_data_build.reshape` | — | — | 2016–present |

The first three are season-level compiles on `raw_compile.py`: parquet only,
asset names carrying the **START** year, no `Dataset` registry row. `game_matchups`
is per-game and therefore goes through the reshaper instead, which means the
reshaper's conventions apply to it and not to the other three — a registry row, a
numbered stage shim, parquet + rds + csv, and **END-year** asset names
(`game_matchups_2024.parquet` is the 2023-24 season). Do not read the two naming
conventions as a bug in either: they follow the pipeline that builds them.

Measured 2026-09-02 against the committed raw store, offline:

- `nba_stats_matchups` — `leagueseasonmatchups` regular season 1,224,973 rows per
  per-mode; `matchupsrollup` 20,022 regular / 7,735 playoffs per per-mode. The
  **playoff variant of `leagueseasonmatchups` is empty in all nine seasons** (18
  well-formed zero-row payloads), so no playoff asset exists for it — an upstream
  absence, correctly skipped rather than shipped.
- `nba_stats_draft_combine` — 1,873 rows per endpoint across 2000–2026. The
  stamp overwrites `draftcombinestats`' own `SEASON` column (a string, `"2000"`)
  with the identical year as `Int64`, which is what makes the five endpoints
  share one dtype; no other endpoint carries its own season column.
- `nba_stats_game_matchups` — 2,160,589 rows over 11,481 games, 49 columns, zero
  nulls in any of the four id columns (`off_person_id`, `def_person_id`,
  `off_team_id`, `def_team_id`).

### Hustle (uncaptured when this was written)

_Since then: the season totals publish to `nba_stats_hustle` (`hustle_cli`) and the games to
`nba_stats_game_hustle` (reshape stage 31)._

### Rotations

`gamerotation` landed by game for 2016-2027 (END) and is reshape stage 32, tag
`nba_stats_game_rotations`.

`leaguehustlestatsplayer` / `leaguehustlestatsteam` / `hustlestatsboxscore` have
**no raw directory at all** — they are a scrape, not a compile, and are the one
NBA family in this bucket that cannot be built from what we hold. See the design
in `ClaudeCowork/ledgers/2026-09-01-writeup-improvements/reports/st-nba-compiles.md`.
