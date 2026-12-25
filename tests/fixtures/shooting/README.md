# `nba_stats_shooting` fixture

`regular_season_2023.json` holds the 38 real 2022-23 regular-season payloads behind the
nine tables, keyed by their path under `nba_stats/json/` in `hoopR-nba-stats-raw`.
Each payload is as captured except that `rowSet` keeps three players
(201572 Brook Lopez, 203999 Nikola Jokić, 1628969 Mikal Bridges) or three teams
(Atlanta, Brooklyn, Phoenix). Bridges was traded that February and is the one player the
shot-defense endpoint lists twice. Copied from `main` on 2026-12-25.
