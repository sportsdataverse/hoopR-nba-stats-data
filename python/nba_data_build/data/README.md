# Data kept with the code

`coaches_2000.csv`: every NBA head coach of 1999-2000, one row per team and coach, in the order they coached. The
`coaches` build uses it for season 2000 because stats.nba.com answers that season with the 2010-11 staffs (Larry Drew
in Atlanta, Doc Rivers in Boston). `games`, `wins` and `losses` are the regular season's, and match the league's game
logs for all 35 rows. `coach_id` is the league's person id from its nearest season's coach list; it is empty for Rick
Pitino, Dan Issel, Garry St. Jean and Rudy Tomjanovich, whom those lists never carry. Assistants are not listed.

The coaches come from the season articles on [Wikipedia](https://en.wikipedia.org/), used under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). This file and the published `coaches_2000` files are
shared under the same license. Changes made: the coaches' records were laid over the league's schedule.
