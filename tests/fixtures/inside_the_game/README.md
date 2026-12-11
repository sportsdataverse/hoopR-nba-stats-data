# Inside the Game fixtures

Real stats.nba.com answers for `tests/test_inside_the_game.py`, fetched 2026-12-07
(`LeagueID=00`, `Season=2025-26`, `SeasonType=Regular Season` / `Playoffs`; zone defense
also `type=defense` / `type=offense`). They sit where the raw store files them: the
shared engine's season sweep (`sportsdataverse.scrape.stats`) writes
`{endpoint}/{END year}/{season_type slug}[_{type}].json`, so 2025-26 is `2026/`.

- `shotqualityleaders`, `gravityleaders`, `leverageleaders`, `zonedefenseteamleaders`:
  whole payloads (125 / 234 / 234 / 30 regular-season rows).
- `handlescore` and `dunkscoreleaders`: the envelope with only the first 5 rows of
  `handleScores` / `dunks` (the whole season is 6.7 MB and 13.8 MB).

No capture of these endpoints exists in `hoopR-nba-stats-raw` yet; when one lands, the
stages read it unchanged.
