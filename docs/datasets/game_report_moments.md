# `game_report_moments`

NBA Stats Game Report Moments from hoopR data repository — `blueprint` (game-level).

From nba.com's Inside the Game game reports (www.nba.com/inside-the-game/blueprint/{game_id}, the page's server-rendered report), one report per finished game, preseason included, parsed by sportsdataverse-py's `parse_nba_game_report`. One row per defining moment (five per game): rank, title, summary, the play-by-play `event_num`, the player, and the clip in three sizes (`large_*`, `medium_*`, `small_*` URLs, HLS streams, thumbnails, durations). `game_id` is the zero-padded text id; player and team ids are stats.nba.com ids (Int64). Span 2026-27-present (no earlier game has a report). Seasons are END years (2027 = 2026-27). Refreshed daily from the Windows capture in hoopR-nba-stats-raw.

| | |
|---|---|
| **Builder** | [`python/nba_stats_29_game_report_moments_creation.py`](../../python/nba_stats_29_game_report_moments_creation.py) |
| **Release tag** | [`nba_stats_game_report_moments`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_report_moments) |
| **File stem** | `game_report_moments_{season}.{parquet,csv,rds}` |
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
| `season` | Int64 | Season the row belongs to, as the season's ENDING year Int (2024 = the 2023-24 season), matching the asset filename -- on the reshaped RELEASE assets (the 2026-08-13 republish moved every `nba_stats_*` asset onto END-year names) and on the stage-99 master artifacts committed to `nba_stats/` (`schedule_master`, `games_in_data_repo`; the span STRING "1996-97" they carried until 2026-09-30 is gone). `draft` and `draft_combine` are an Int in a second sense: the four-digit draft year (2003 = the June 2003 draft, which precedes the 2003-04 season). |
| `rank` | Int64 | game_report_moments: the moment's order in the report, 1-5. |
| `guid` | String | game_report_moments: nba.com's video id of the clip. |
| `title` | String | game_report_moments: the clip's headline. |
| `summary` | String | game_report_spotlights / game_report_moments: nba.com's one-sentence write-up of the spotlight or the moment. |
| `category` | String | Category column of the early report format; last printed 2019-11-14, null after. In `game_report_moments`: nba.com's label for the defining moment ("Scoring", "Highlight", ...). |
| `event_num` | Int64 | Play-by-play event number of the dunk in the game. In `game_report_moments`: the play- by-play event number of the clip's play. |
| `player_id` | Int64 | stats.nba.com person id of the player (Int64); joins rosters, boxscores, game logs and pbp (`person_id`). |
| `play_list_url` | String | game_report_moments: nba.com's playlist URL for the clip. |
| `large_url` | String | Clip video URL, large size (`medium_*` / `small_*` the other sizes). |
| `large_hls` | String | Clip HLS stream URL, large size. |
| `large_thumbnail` | String | Clip thumbnail image URL, large size. |
| `large_duration` | Int64 | Clip duration in milliseconds, large size. |
| `medium_url` | String | Clip video URL, medium size. |
| `medium_hls` | String | Clip HLS stream URL, medium size. |
| `medium_thumbnail` | String | Clip thumbnail image URL, medium size. |
| `medium_duration` | Int64 | Clip duration in milliseconds, medium size. |
| `small_url` | String | Clip video URL, small size. |
| `small_hls` | String | Clip HLS stream URL, small size. |
| `small_thumbnail` | String | Clip thumbnail image URL, small size. |
| `small_duration` | Int64 | Clip duration in milliseconds, small size. |

## Coverage

_Coverage is tracked per release asset on [`nba_stats_game_report_moments`](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/nba_stats_game_report_moments)._
