# `game_hustle`

NBA Stats Game Hustle from hoopR data repository — `hustlestatsboxscore` (game-level).

Hustle box score by game, from stats.nba.com `hustlestatsboxscore`: contested shots, deflections, charges drawn, screen assists, loose balls recovered and box outs. One row per (game, player), regular season, playoffs, play-in and NBA Cup final (`season_type_id`). `game_id` is the zero-padded text id; player and team ids are stats.nba.com ids (Int64). The season totals are in `nba_stats_hustle`. Span 2015-16-present (END-year seasons: 2016 = 2015-16); 2015-16 holds the playoffs only, because the league served hustle numbers for just a few of that regular season's games. A count the league did not track is null, not 0: box outs and the offensive and defensive loose-ball split before 2017-18, and contested shots, screen assists and box outs in nine 2018-19 games. Game 0021800928 looks only partly recorded and is left as served. Sums over a season can differ from the `nba_stats_hustle` totals: contested shots run up to 0.1% lower in most seasons, and the 2016 playoffs 3.6% lower, nearly all in four games (0041500213, 0041500222, 0041500225, 0041500235).

| | |
|---|---|
| **Builder** | [`python/nba_stats_31_game_hustle_creation.py`](../../python/nba_stats_31_game_hustle_creation.py) |
| **Release tag** | [`nba_stats_game_hustle`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_hustle) |
| **File stem** | `game_hustle_{season}.{parquet,csv,rds}` |
| **Seasons built** | — |
| **Last published** | — (newest release asset) |
| **Tag created** | — |
| **Release assets** | — |

## Automation

`.github/workflows/daily_nba_stats.yml` — nightly reshape + publish from the raw store (capture runs in `hoopR-nba-stats-raw`; this repo makes no stats.nba.com calls). Runs `scripts/daily_nba_stats_python_processor.sh`; the stage-99 schedule master is restamped at the end of every run.

## Columns

| col_name | type | description |
|---|---|---|
| `game_id` | String | stats.nba.com game id, zero-padded 10-char string ("0022300001"; the "00" prefix is the NBA league id, so the id must never round-trip through int). |
| `team_id` | Int64 | stats.nba.com team id (e.g. 1610612737 = Atlanta Hawks). |
| `team_abbreviation` | String | Three-letter team code ("ATL"). |
| `team_city` | String | Team city name. |
| `player_id` | Int64 | stats.nba.com person id of the player (Int64); joins rosters, boxscores, game logs and pbp (`person_id`). |
| `player_name` | String | Player display name as the stats API ships it ("LeBron James"). |
| `start_position` | String | Position the player started the game at (F, C or G); empty for reserves. |
| `comment` | String | Note the box score prints beside a player, such as a reason for not playing; empty otherwise. `l2m`: the league's explanation of its grade. |
| `minutes` | String | Minutes played: "MM:SS" text in the box scores and `game_hustle`; a number in `gravity` and `leverage`, per game. |
| `pts` | Int64 | Points. |
| `contested_shots` | Int64 | Opponent field-goal attempts the player contested. |
| `contested_shots_2_pt` | Int64 | Opponent two-point attempts contested. |
| `contested_shots_3_pt` | Int64 | Opponent three-point attempts contested. |
| `deflections` | Int64 | Passes, dribbles or other live balls the player got a hand on. |
| `charges_drawn` | Int64 | Offensive fouls drawn by taking a charge. |
| `screen_assists` | Int64 | Screens that led directly to a teammate's made field goal. |
| `screen_ast_pts` | Int64 | Points teammates scored directly off the player's screen assists. |
| `off_loose_balls_recovered` | Int64 | Loose balls recovered while on offense. |
| `def_loose_balls_recovered` | Int64 | Loose balls recovered while on defense. |
| `loose_balls_recovered` | Int64 | Total loose balls recovered. |
| `off_boxouts` | Int64 | Box-outs on the offensive glass. |
| `def_boxouts` | Int64 | Box-outs on the defensive glass. |
| `box_out_player_team_rebs` | Int64 | Rebounds the player's team secured on the player's box-outs. |
| `box_out_player_rebs` | Int64 | Rebounds the player secured off their own box-outs. |
| `box_outs` | Int64 | Total box-outs. |
| `season` | Int64 | Season the row belongs to, as the season's ENDING year Int (2024 = the 2023-24 season), matching the asset filename -- on the reshaped RELEASE assets (the 2026-08-13 republish moved every `nba_stats_*` asset onto END-year names) and on the stage-99 master artifacts committed to `nba_stats/` (`schedule_master`, `games_in_data_repo`; the span STRING "1996-97" they carried until 2026-09-30 is gone). `draft` and `draft_combine` are an Int in a second sense: the four-digit draft year (2003 = the June 2003 draft, which precedes the 2003-04 season). |
| `season_type_id` | String | Season-type digit: the 3rd character of game_id (and the leading digit of season_id). 1 = preseason, 2 = regular season, 3 = All-Star, 4 = playoffs, 5 = play-in, 6 = NBA Cup final, 9 = international. |

## Coverage

_Coverage is tracked per release asset on [`nba_stats_game_hustle`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_hustle)._
