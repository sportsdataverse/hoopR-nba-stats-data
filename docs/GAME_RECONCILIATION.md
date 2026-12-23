# NBA game coverage exceptions

Use the historical archive alongside the possession and schedule releases.
The report isolates capture disagreements. It never rewrites a possession,
changes the impact gate or uploads data.

```sh
PYTHONPATH=python uv run --frozen python -m nba_model_publish.reconcile snapshot 1997 2004 2013 --archive nba_stats
```

The release folder contains the flat `nba_schedule_YEAR.parquet` and
`nba_possessions_YEAR.parquet` files. Use the matching archive revision with
play-by-play and team and player game logs. For missing or score-incomplete
regular games the report compares three layers by team and game ID.

1. The compiled possession total.
2. The running play-by-play score, attributed to the scoring player and checked against each team's running score.
3. The schedule, team log and summed player log. All three must agree.

A nonzero `events_minus_possessions` indicates a discrepancy between the
play and possession sources. `official_minus_events_by_player` shows each
player's game-log points less their play-by-play points. Null means no
corresponding source rows. Reconciliation explains the difference and
does not authorize a release. Run the coverage and alignment checks separately.

## December 22, 2026 snapshot

Scores below list the home team first. The four played games all have zero
difference between the event and possession totals on both sides.

| Game | Plays | Game logs | Events | Game log minus events |
|---|---:|---|---|---|
| 0029600070 | 442 | CLE 108, DEN 79 | CLE 101, DEN 86 | Player 36, Marciulionis, is on CLE in the log and DEN in the plays. The same seven points move sides. |
| 0029600332 | 492 | SEA 123, GSW 83 | SEA 123, GSW 81 | Fuller (957) has two more points in the log. The last captured play is at 19.1 seconds. |
| 0029600370 | 461 | SEA 93, DAL 79 | SEA 91, DAL 76 | Scheffler (88) has two more, McCloud (45) three more. |
| 0020300778 | 448 | NOH 120, WAS 98 | NOH 120, WAS 101 | The plays credit Jeffries (2407) with a three at 0:00 of Q4 that the log omits. |
| 0021201214 | 0 | BOS 0, IND 0 | No rows | [The NBA canceled the game](https://pr.nba.com/pacers-celtics-game-canceled/). The two team rows have no result. |

The committed 2013 schedule keeps the canceled fixture with null points, as
the builder writes it. Those two cells are its only difference from the
August 13, 2026 release file, and it passes coverage for all 1,229 played games.
It was published on December 23, 2026 with `republish_schedule.yml` (see below),
and the 2013 to 2026 ratings were refit the same evening.
For the four conflicting games, the logs alone do not identify a trustworthy
replacement play and lineup. Retain the rejection for both 1997 and 2004.
They were downloaded again from stats.nba.com on December 23, 2026
(`playbyplayv3`, the traditional box scores and the summaries, v2 and v3). The
play counts, last scores and box scores are the same as the captures here, so
another download will not settle them. What the NBA's own files say:

- **0029600070:** the quarter scores add up to CLE 101, DEN 86, which matches the plays. The totals beside them say 108 and 79.
- **0029600332 and 0029600370:** the quarter scores match the game logs. The final baskets are missing from the plays, so there is nothing to rebuild from.
- **0020300778:** the quarter scores and both box scores give WAS 98. Only the plays and the v3 summary count the three at 0:00.

Obtain corrected game captures, rebuild the affected games, then compare
every player against a fresh fit and verify the 2025–27 controls.

## Publish a corrected schedule

Commit the corrected `nba_stats/schedules/parquet/nba_schedule_YEAR.parquet`
in a reviewed pull request, then run the *Republish NBA schedule* workflow with
the season and the game IDs the correction changes. It stops unless exactly
those games differ from the release, with the same columns, games and order.
`dry_run` is on by default and only prints the plan. Replacing a published file
is the owner's call each time.

## Capture provenance

`tests/fixtures/game_disputes` contains only rows for those five IDs and
only the columns needed for replay. Schedule and possessions came from
`sportsdataverse/sportsdataverse-data` tags `nba_stats_schedules` and
`nba_stats_possessions` on December 22, 2026. The play, team and player
logs are projections of the corresponding `nba_stats` parquet files at
`f8c2bed537a4`. The 2013 raw fixture selects the two rows for 0021201214
from `hoopR-nba-stats-raw/nba_stats/json/leaguegamelog/2013/regular-season.json`.
