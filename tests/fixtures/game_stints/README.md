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
