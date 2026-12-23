# refit_check fixture

`release_20261223.json`, read 2026-12-23 19:55 UTC from `sportsdataverse/sportsdataverse-data`:

- `possessions` / `schedules`: asset id, GitHub's sha256 and upload time of every `nba_possessions_{E}.parquet`
  and `nba_schedule_{E}.parquet`, 1997 to 2027.
- `card_before`: the `season` and `alignment.sha256` of each record of `nba_player_impact_card.json` as published that
  morning, before the refit. Only 2027 records what it was fit on.

`blocked_seasons.json` in `nba_stats/player_impact/` was written by `refit_check --plan` against the same files.
