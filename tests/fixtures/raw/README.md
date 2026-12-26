# `tests/fixtures/raw/` -- offline processor oracle

Verbatim raw-store layout (`nba_stats/json/{kind}/{game_id}.json`, matching
`nba_data_build.scrape.raw_store`) used by `tests/test_process_from_raw.py` to
exercise `nba_data_build.process.from_raw.process_game` with zero network
access.

## `leaguegamelog/2025/regular-season.json` -- neutral-site pivot regression

Real `leaguegamelog` rows (2024-25, `SEASON_ID` 22024) sliced verbatim out of
`hoopR-nba-stats-raw/nba_stats/json/leaguegamelog/2024/regular-season.json`
(captured 2026-08; headers and `parameters` preserved; moved to the END-year dir
`2025/` with the store's 2026-09-30 re-key) for three games:

- `0022400147` -- Mexico City Game 2024 (`WAS @ MIA` / `MIA @ WAS`).
- `0022401230` -- NBA Cup final, Las Vegas (`OKC @ HOU` / `HOU @ OKC`).
- `0022400001` -- ordinary home game (`BOS vs. ATL`), the control.

Neutral-site games get `@` on BOTH rows, so `MATCHUP` alone cannot name the
host and `schedule_from_gamelog` falls back to the boxscore. Paired slices:

- `boxv3/0022400147.json`, `boxv3/0022401230.json` -- the real
  `boxscoretraditionalv3` payload with the `players` / `statistics` arrays
  dropped. `boxscore_home_away` reads only `homeTeamId` / `awayTeamId`, and the
  full captures are ~300 KB apiece.

Exercised by `tests/test_v3_backfill.py::test_schedule_from_gamelog_neutral_site_*`.

## `0022300001`

- `pbpv3/0022300001.json` -- verbatim copy of sdv-py's
  `tests/fixtures/nba_engine/0022300001/playbyplayv3.json` (real
  `playbyplayv3` capture).
- `boxv3/0022300001.json` -- verbatim copy of sdv-py's
  `tests/fixtures/nba_engine/0022300001/boxscoretraditionalv3.json` (real
  whole-game `boxscoretraditionalv3` capture).
- `boxv3_periods/0022300001.json` -- **fabricated placeholder**: a
  `{"1": <box>, "2": <box>, "3": <box>, "4": <box>}` dict built by repeating
  the same whole-game `boxscoretraditionalv3` payload above for each of the
  game's 4 regulation periods. Real per-period-scoped captures (via
  `RangeType=2` custom-range queries, see
  `nba_data_build/scrape/client.py::fetch_box_periods`) don't exist as a
  committed sdv-py fixture yet -- `players_on_court_from_quarter_boxscores`
  is a Tasks 1-3 sdv-py-side deliverable not on the pinned rev at the time
  this fixture was created (see `from_raw.py`'s module docstring for the
  fallback seam this unblocks). This placeholder is only exercised for its
  *shape* (int-castable keys -> per-period boxscore dict) by the current
  fallback path; it is NOT asserted for period-scoped lineup accuracy. Replace
  with real per-period captures once upstream ships the quarter-box function
  and re-validate `test_process_uses_quarter_box_source` accordingly.

## `0022500175` -- a game with a `gamerotation` capture

NYK vs MIN, 2025-26 regular season. Verbatim copies, in the shared store layout, of the
hoopR-nba-stats-raw captures (copied 2026-11-14):

- `playbyplayv3/2026/0022500175.json`
- `boxscoretraditionalv3/2026/0022500175.json`
- `boxscoretraditionalv3_period/2026/0022500175.json`
- `gamerotation/2026/0022500175.json` (captured 2026-07-22)

Used by `tests/test_process_from_raw.py` for the rotation-first lineup source: with the rotation
present `process_game` stamps `lineup_source="rotation"`; without it, or with a degraded one, it
falls back to `quarter_box`.

## `0022600384` -- a rejected `gamerotation`, and a substitute who records nothing

OKC at CHA, 2026-27 regular season. Verbatim copies of the hoopR-nba-stats-raw captures (copied 2026-12-26):

- `playbyplayv3/2027/0022600384.json`
- `boxscoretraditionalv3/2027/0022600384.json`
- `boxscoretraditionalv3_period/2027/0022600384.json`
- `gamerotation/2027/0022600384.json` (malformed at the source, so it is rejected)

Used by `tests/test_process_from_raw.py`: Barnhizer enters with 1:13 left and records nothing, so only the
full-game box score names him.

## `nbagl_stats/` -- the G League (league 20), in its own store

- `2022400003` (2024-25): `playbyplayv3`, `boxscoretraditionalv3` and `gamerotation`, verbatim copies of sdv-py's
  `tests/fixtures/nbagl_engine/2022400003/` (captured 2026-06-29). Final score 125-113.
- `scheduleleaguev2/2024.json`: verbatim copy of hoopR-nba-stats-raw's `tests/fixtures/gleague/scheduleleaguev2.json`,
  the 2023-24 answer cut to its first game days: preseason games and three cup games.
