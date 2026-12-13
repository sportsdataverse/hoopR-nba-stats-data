# `tests/fixtures/value_stages/` -- offline inputs for stages 10-13

Real 2024-25 (END year 2025) data, trimmed for size. Exercised by
`tests/test_value_stages.py`.

- `shots/shots_2025.parquet` -- rows of this repo's committed
  `nba_stats/shots/parquet/shots_2025.parquet` for 12 players with 60-140
  regular-season attempts (lowest person ids), every season type kept.
- `raw/nba_stats/json/leaguedashptstats/2025/regular-season_{measure}_totals.json`
  -- the seven `hoopR-nba-stats-raw` captures (ec07b487) the tracking stage reads,
  rows kept for the 60 lowest player ids present in all seven; headers and
  `parameters` verbatim. `playerindex/2025.json` holds those 60 players' rows.
- `raw/nba_stats/json/synergyplaytypes/2025/*` -- all 22 regular-season totals
  captures, the three largest-`POSS` player rows per team kept.
- `raw/nba_stats/json/leaguegamelog/2025/regular-season.json` -- the full team
  game log (2,460 rows), columns cut to the eight the schedule, team abbreviation and points check read.
- `raw_2027_early/nba_stats/json/` -- the 2026-27 (END year 2027) captures as of
  2026-11-01 (`hoopR-nba-stats-raw` 774444066b, 88 games): `leaguegamelog/2027/regular-season.json`
  cut to the same eight columns, and the 22 regular-season Synergy totals captures
  summed to one row per (team, play type) with headers cut to `SEASON_ID, TEAM_ID,
  TEAM_ABBREVIATION, PLAY_TYPE, TYPE_GROUPING, POSS, PTS` (the stage sums player rows to
  that grain, so the ratios are the capture's own: 25 of 30 teams under the points band).

Play context (stage 13) reuses `tests/fixtures/raw/nba_stats/json/` game
`0022500175` (play-by-play, rotation and box captures already there).

Rebuild: trim script kept out of the repo; the selection rules above are the spec.
