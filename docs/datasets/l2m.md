# `l2m`

NBA Stats Last Two Minute Reports from hoopR data repository — `official_nba_l2m` (game-level).

The NBA's Last Two Minute reports from official.nba.com: one row per play the league reviewed in the last two minutes of the fourth quarter and of overtime, in the close games it reviews. `decision` is CC (correct call), CNC (correct non-call), IC (incorrect call) or INC (incorrect non-call), and null where the league gave no grade (`decision_raw` keeps its text). `play_num` is the row's place in the report. `committing` and `disadvantaged` are names as printed, a player's, a team's or a coach's; `committing_player_id` and `disadvantaged_player_id` are matched by full name to the game's box score, whatever the accents, and null for a team, a coach, a name spelled another way (about 1 player in 370) or a game whose box score is not saved yet. `comment` is the league's own text. The source prints ? for some accented letters and apostrophes (Jakob P?ltl). `game_id` is the zero-padded text id; player and team ids are stats.nba.com ids (Int64). The scores are the report's: 0022500392 says 119-114, the box score 119-116. Regular season, playoffs and play-in (`season_type_id`). Span 2018-19-present (END-year seasons: 2019 = 2018-19); earlier reports are PDFs and are not included.

| | |
|---|---|
| **Builder** | [`python/nba_stats_33_l2m_creation.py`](../../python/nba_stats_33_l2m_creation.py) |
| **Release tag** | [`nba_stats_l2m`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_l2m) |
| **File stem** | `l2m_{season}.{parquet,csv,rds}` |
| **Seasons built** | — |
| **Last published** | — (newest release asset) |
| **Tag created** | — |
| **Release assets** | — |

## Automation

`.github/workflows/daily_nba_stats.yml` — nightly reshape + publish from the raw store (capture runs in `hoopR-nba-stats-raw`; this repo makes no stats.nba.com calls). Runs `scripts/daily_nba_stats_python_processor.sh`; the stage-99 schedule master is restamped at the end of every run.

## Columns

| col_name | type | description |
|---|---|---|
| `season` | Int64 | Season the row belongs to, as the season's ENDING year Int (2024 = the 2023-24 season), matching the asset filename -- on the reshaped RELEASE assets (the 2026-08-13 republish moved every `nba_stats_*` asset onto END-year names) and on the stage-99 master artifacts committed to `nba_stats/` (`schedule_master`, `games_in_data_repo`; the span STRING "1996-97" they carried until 2026-09-30 is gone). `draft` and `draft_combine` are an Int in a second sense: the four-digit draft year (2003 = the June 2003 draft, which precedes the 2003-04 season). |
| `season_type_id` | String | Season-type digit: the 3rd character of game_id (and the leading digit of season_id). 1 = preseason, 2 = regular season, 3 = All-Star, 4 = playoffs, 5 = play-in, 6 = NBA Cup final, 9 = international. |
| `game_id` | String | stats.nba.com game id, zero-padded 10-char string ("0022300001"; the "00" prefix is the NBA league id, so the id must never round-trip through int). |
| `game_date` | Date | Game date as the source ships it (calendar date, US Eastern). |
| `home_team_id` | Int64 | stats.nba.com team id of the home team. |
| `away_team_id` | Int64 | stats.nba.com team id of the away team. |
| `home_team_abbr` | String | Home team tricode ("ATL"). |
| `away_team_abbr` | String | Away team tricode ("CLE"). |
| `home_score` | Int64 | Home team's score after the shot; in `l2m`, the final score. |
| `away_score` | Int64 | Away team's score after the shot; in `l2m`, the final score. |
| `play_num` | Int64 | Place of the play in the game's report, from 1. |
| `period` | Int64 | Period number (1-4; 5+ = overtime). |
| `period_name` | String | Period as the report prints it ("Q4"; "Q5" is the first overtime). |
| `pc_time` | String | Game clock at the play, as printed ("01:58.7"). |
| `seconds_remaining` | Float64 | Seconds left in the period at the play. |
| `call_type` | String | What was graded, as printed ("Foul: Loose Ball"). |
| `call` | String | FOUL, TURNOVER, VIOLATION, STOPPAGE or INSTANT REPLAY: the part of call_type before the colon. |
| `type` | String | zone_defense only: "defense" = the team playing zone defense, "offense" = the team on offense against a zone. Each participating team appears once per type (30 in the regular season, the playoff teams in the playoffs). `l2m`: the kind of foul, turnover or violation (SHOOTING, LOOSE BALL), the part of call_type after the colon. |
| `committing` | String | Who committed the foul or violation, or would have: a player, a team or a coach. |
| `committing_player_id` | Int64 | stats.nba.com player id of `committing`, matched by full name to the game's box score, whatever the accents. Null for a team or a coach, for a name the box score spells another way, and for a game whose box score is not saved yet. |
| `disadvantaged` | String | Who was fouled or hurt by the play, or would have been: a player or a team. |
| `disadvantaged_player_id` | Int64 | stats.nba.com player id of `disadvantaged`, matched the same way. |
| `decision` | String | The league's grade: CC (correct call), CNC (correct non-call), IC (incorrect call) or INC (incorrect non-call). Null where it gave none. |
| `decision_raw` | String | The grade as printed, null when blank. |
| `comment` | String | Note the box score prints beside a player, such as a reason for not playing; empty otherwise. `l2m`: the league's explanation of its grade. |
| `difficulty` | String | How visible the play was, as printed ("Observable", "Undetectable"). |
| `video_event_id` | String | The league's id for the clip of the play. |
| `pos_id` | Int64 | Id of the possession in the report's own numbering. |
| `pos_start` | String | Game clock when that possession began. |
| `pos_end` | String | Game clock when that possession ended. |
| `pos_team_id` | Int64 | stats.nba.com team id of the team in possession. |
| `l2m_comments` | String | The league's note on the whole report, repeated on each of its rows; null for most games. |

## Coverage

_Coverage is tracked per release asset on [`nba_stats_l2m`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_l2m)._
