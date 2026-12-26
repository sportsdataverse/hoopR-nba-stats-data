# timeout_habits fixture

Five real games, cut from the published `nba_stats_pbp`, `nba_stats_possessions` and `nba_stats_schedules`
releases on 2026-12-26, with only the columns the builder reads. One file per input and season.

| season | game | why |
|---|---|---|
| 1997 | 0029600332, SEA and GSW | every charged timeout carries the id 8 or 24, so neither team has one on record |
| 2000 | 0029900476, GSW and SEA | one timeout is in the feed twice |
| 2001 | 0020000004, ATL and CHH | Charlotte's timeouts carry the id New Orleans uses now |
| 2018 | 0021700053, NOP and POR | the feed's own count of timeouts used stays at 0 all game |
| 2026 | 0022500001, HOU at OKC | each team is charged one timeout for a challenge; two overtimes; two uncharged `Coach Challenge` rows |
