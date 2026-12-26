# Data kept with the code

`nba_head_coach_runs.csv`: which head coach had each NBA team over which regular-season dates, 1996-97 to
2025-26. One row per season, team and unbroken run of games. `season` is the END year. `coach_id` is the
league's person id as text, or the name for a coach the league's lists never carry. `is_interim` is empty
where it is not known. `games` counts the regular-season games in the run.

A coach keeps the games a stand-in ran, as the league's records do.

Built from the coaches' records and season articles on [Wikipedia](https://en.wikipedia.org/), used under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). This file, and the coach names and dates in
any table made from it, are shared under the same license. Changes made: records were laid over the league's
schedule to date each run.

Add the season's rows before `timeout-habits` runs for a new season. It stops when a game has no coach.
