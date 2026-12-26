# game_stints fixture

Four NBA games of 2025-26, every row, cut from the release files on 2026-12-25. Real rows, no edits.

| file | release |
|---|---|
| `play_by_play`, `lineups`, `possessions`, `schedule` | what `nba_model_publish.game_stints.load_inputs(2026)` reads |
| `player_box` | `nba_stats_player_boxscores`: the official box score, 15 stat columns |

- `0012500020`: preseason (the player box release has no preseason games)
- `0022500001`: opening night, two overtimes
- `0022500400`: an ordinary game
- `0022500576`: its lineups do not add up to the final score: the play-by-play never names player 1642359, who played 2:34

`no_clock_play_by_play` and `no_clock_schedule` (cut 2026-12-26 from the same two releases, every row, no edits) are two
Rising Stars games played to a target score: `0032400004` (2025) never leaves 0:00, `0032300004` (2024) counts down from 99:00.

`odd_periods_play_by_play` and `odd_periods_schedule` (cut 2026-12-26 the same way) are `0021500916` (2016), where the feed
starts an overtime nobody played, and `0031900001`, the 2020 All-Star Game: a target score, so every play of its 4th period
is at 0:00.
