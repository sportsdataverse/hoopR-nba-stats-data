# official_nba fixture

Real official.nba.com payloads for `tests/test_official_nba.py`, copied whole from
`hoopR-nba-stats-raw` (captured December 26 and 27, 2026). `make_fixture.py` regenerates them.

- `raw/official_nba_l2m/2026/0022500510.json`: carries a note on the whole report.
- `raw/official_nba_l2m/2026/0022501218.json`: one play has a blank grade.
- `raw/official_nba_l2m/2026/0052500131.json`: a play-in game.
- `raw/official_nba_l2m/2027/0022600433.json`: spells the possession id `posId`, as the feed does in 2026-27.
- `raw/official_nba_referee_assignments/2026/2025-10-02.json`: a preseason day.
- `raw/official_nba_referee_assignments/2026/2026-01-08.json` and `2026-01-29.json`: both list
  0022500529, postponed on the first day and played on the second.
- `nba_stats/`: the schedule master and the player box scores, cut to these games.
