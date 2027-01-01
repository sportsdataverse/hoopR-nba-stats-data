# boban_repair

Three real seasons of the `nba_player_impact` release (`impact_<season>.parquet`, `league_averages_<season>.parquet`)
as published before BOBAN's repair, downloaded December 31, 2026, and the players' ages the build reads for them
(`ages.parquet`, from `leaguedashplayerbiostats` in the committed raw store).

`possessions_<season>.parquet`: every sixth regular-season game of the `nba_stats_possessions` release, the points and
the ten players of each possession, downloaded December 31, 2026. The new BOBAN is fitted to these, so its values here
are not the published ones.
