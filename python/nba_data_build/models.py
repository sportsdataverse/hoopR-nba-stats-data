"""Typed schema declarations for every published NBA stats dataset (spec D39).

These declare the SCHEMA, not the rows. ``polars_schema()`` converts a model to
a ``pl.Schema`` asserted frame-level at the write chokepoint
(``nba_data_build.io.write_release_formats``); row-level pydantic validation over
a multi-million-row pbp frame is a performance trap and is not the build path.

Generated from the real published parquets (latest season per release tag) plus
the committed schedule-master artifacts, then kept by hand.

``game_id`` is ``str`` everywhere: NBA stats game ids carry the
"00" league prefix ("0022300001") and an int round-trip drops the padding, so the id is
pinned Utf8 at every boundary (see ``master.py``). Numeric entity ids
(``team_id``, ``person_id``/``player_id``) are ``int`` (Int64).

Strict mode is deliberate: without it pydantic coerces "1610612737" to int and
5 to 5.0, which is exactly the id-dtype bug class these repos exist to avoid.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

import polars as pl
from pydantic import BaseModel, ConfigDict

_PL_TYPES: dict[type, pl.DataType] = {
    str: pl.Utf8,
    int: pl.Int64,
    float: pl.Float64,
    bool: pl.Boolean,
    date: pl.Date,
    datetime: pl.Datetime("us"),
}


class NbaStatsDataset(BaseModel):
    """Base for every dataset model: strict (no silent type coercion)."""

    model_config = ConfigDict(strict=True)


class Standings(NbaStatsDataset):
    """`standings` — declared from the latest published/committed parquet."""

    league_id: Optional[str] = None
    season_id: Optional[str] = None
    team_id: Optional[int] = None
    team_city: Optional[str] = None
    team_name: Optional[str] = None
    team_slug: Optional[str] = None
    conference: Optional[str] = None
    conference_record: Optional[str] = None
    playoff_rank: Optional[int] = None
    clinch_indicator: Optional[str] = None
    division: Optional[str] = None
    division_record: Optional[str] = None
    division_rank: Optional[int] = None
    wins: Optional[int] = None
    losses: Optional[int] = None
    win_pct: Optional[float] = None
    league_rank: Optional[int] = None
    record: Optional[str] = None
    home: Optional[str] = None
    road: Optional[str] = None
    l10: Optional[str] = None
    last10_home: Optional[str] = None
    last10_road: Optional[str] = None
    ot: Optional[str] = None
    three_pts_or_less: Optional[str] = None
    ten_pts_or_more: Optional[str] = None
    long_home_streak: Optional[int] = None
    str_long_home_streak: Optional[str] = None
    long_road_streak: Optional[int] = None
    str_long_road_streak: Optional[str] = None
    long_win_streak: Optional[int] = None
    long_loss_streak: Optional[int] = None
    current_home_streak: Optional[int] = None
    str_current_home_streak: Optional[str] = None
    current_road_streak: Optional[int] = None
    str_current_road_streak: Optional[str] = None
    current_streak: Optional[int] = None
    str_current_streak: Optional[str] = None
    conference_games_back: Optional[float] = None
    division_games_back: Optional[float] = None
    clinched_conference_title: Optional[int] = None
    clinched_division_title: Optional[int] = None
    clinched_playoff_birth: Optional[int] = None
    clinched_play_in: Optional[int] = None
    eliminated_conference: Optional[int] = None
    eliminated_division: Optional[int] = None
    ahead_at_half: Optional[str] = None
    behind_at_half: Optional[str] = None
    tied_at_half: Optional[str] = None
    ahead_at_third: Optional[str] = None
    behind_at_third: Optional[str] = None
    tied_at_third: Optional[str] = None
    score100_pts: Optional[str] = None
    opp_score100_pts: Optional[str] = None
    opp_over500: Optional[str] = None
    lead_in_fgpct: Optional[str] = None
    lead_in_reb: Optional[str] = None
    fewer_turnovers: Optional[str] = None
    points_pg: Optional[float] = None
    opp_points_pg: Optional[float] = None
    diff_points_pg: Optional[float] = None
    vs_east: Optional[str] = None
    vs_atlantic: Optional[str] = None
    vs_central: Optional[str] = None
    vs_southeast: Optional[str] = None
    vs_west: Optional[str] = None
    vs_northwest: Optional[str] = None
    vs_pacific: Optional[str] = None
    vs_southwest: Optional[str] = None
    jan: Optional[str] = None
    feb: Optional[str] = None
    mar: Optional[str] = None
    apr: Optional[str] = None
    may: Optional[str] = None
    jun: Optional[str] = None
    jul: Optional[str] = None
    aug: Optional[str] = None
    sep: Optional[str] = None
    oct: Optional[str] = None
    nov: Optional[str] = None
    dec: Optional[str] = None
    score_80_plus: Optional[str] = None
    opp_score_80_plus: Optional[str] = None
    score_below_80: Optional[str] = None
    opp_score_below_80: Optional[str] = None
    total_points: Optional[int] = None
    opp_total_points: Optional[int] = None
    diff_total_points: Optional[int] = None
    league_games_back: Optional[float] = None
    playoff_seeding: Optional[int] = None
    clinched_post_season: Optional[int] = None
    neutral: Optional[str] = None
    season: Optional[int] = None
    season_type: Optional[str] = None


class PlayerSeasonStats(NbaStatsDataset):
    """`player_season_stats` — declared from the latest published/committed parquet."""

    player_id: Optional[int] = None
    player_name: Optional[str] = None
    nickname: Optional[str] = None
    team_id: Optional[int] = None
    team_abbreviation: Optional[str] = None
    age: Optional[float] = None
    gp: Optional[int] = None
    w: Optional[int] = None
    l: Optional[int] = None
    w_pct: Optional[float] = None
    min: Optional[float] = None
    e_off_rating: Optional[float] = None
    off_rating: Optional[float] = None
    sp_work_off_rating: Optional[float] = None
    e_def_rating: Optional[float] = None
    def_rating: Optional[float] = None
    sp_work_def_rating: Optional[float] = None
    e_net_rating: Optional[float] = None
    net_rating: Optional[float] = None
    sp_work_net_rating: Optional[float] = None
    ast_pct: Optional[float] = None
    ast_to: Optional[float] = None
    ast_ratio: Optional[float] = None
    oreb_pct: Optional[float] = None
    dreb_pct: Optional[float] = None
    reb_pct: Optional[float] = None
    tm_tov_pct: Optional[float] = None
    e_tov_pct: Optional[float] = None
    efg_pct: Optional[float] = None
    ts_pct: Optional[float] = None
    usg_pct: Optional[float] = None
    e_usg_pct: Optional[float] = None
    e_pace: Optional[float] = None
    pace: Optional[float] = None
    pace_per40: Optional[float] = None
    sp_work_pace: Optional[float] = None
    pie: Optional[float] = None
    poss: Optional[int] = None
    fgm: Optional[float] = None
    fga: Optional[float] = None
    fgm_pg: Optional[float] = None
    fga_pg: Optional[float] = None
    fg_pct: Optional[float] = None
    gp_rank: Optional[int] = None
    w_rank: Optional[int] = None
    l_rank: Optional[int] = None
    w_pct_rank: Optional[int] = None
    min_rank: Optional[int] = None
    e_off_rating_rank: Optional[int] = None
    off_rating_rank: Optional[int] = None
    sp_work_off_rating_rank: Optional[int] = None
    e_def_rating_rank: Optional[int] = None
    def_rating_rank: Optional[int] = None
    sp_work_def_rating_rank: Optional[int] = None
    e_net_rating_rank: Optional[int] = None
    net_rating_rank: Optional[int] = None
    sp_work_net_rating_rank: Optional[int] = None
    ast_pct_rank: Optional[int] = None
    ast_to_rank: Optional[int] = None
    ast_ratio_rank: Optional[int] = None
    oreb_pct_rank: Optional[int] = None
    dreb_pct_rank: Optional[int] = None
    reb_pct_rank: Optional[int] = None
    tm_tov_pct_rank: Optional[int] = None
    e_tov_pct_rank: Optional[int] = None
    efg_pct_rank: Optional[int] = None
    ts_pct_rank: Optional[int] = None
    usg_pct_rank: Optional[int] = None
    e_usg_pct_rank: Optional[int] = None
    e_pace_rank: Optional[int] = None
    pace_rank: Optional[int] = None
    sp_work_pace_rank: Optional[int] = None
    pie_rank: Optional[int] = None
    fgm_rank: Optional[int] = None
    fga_rank: Optional[int] = None
    fgm_pg_rank: Optional[int] = None
    fga_pg_rank: Optional[int] = None
    fg_pct_rank: Optional[int] = None
    team_count: Optional[int] = None
    season: Optional[int] = None
    season_type: Optional[str] = None
    measure_type: Optional[str] = None
    per_mode: Optional[str] = None
    fg3m: Optional[float] = None
    fg3a: Optional[float] = None
    fg3_pct: Optional[float] = None
    ftm: Optional[float] = None
    fta: Optional[float] = None
    ft_pct: Optional[float] = None
    oreb: Optional[float] = None
    dreb: Optional[float] = None
    reb: Optional[float] = None
    ast: Optional[float] = None
    tov: Optional[float] = None
    stl: Optional[float] = None
    blk: Optional[float] = None
    blka: Optional[float] = None
    pf: Optional[float] = None
    pfd: Optional[float] = None
    pts: Optional[float] = None
    plus_minus: Optional[float] = None
    nba_fantasy_pts: Optional[float] = None
    dd2: Optional[int] = None
    td3: Optional[int] = None
    wnba_fantasy_pts: Optional[float] = None
    fg3m_rank: Optional[int] = None
    fg3a_rank: Optional[int] = None
    fg3_pct_rank: Optional[int] = None
    ftm_rank: Optional[int] = None
    fta_rank: Optional[int] = None
    ft_pct_rank: Optional[int] = None
    oreb_rank: Optional[int] = None
    dreb_rank: Optional[int] = None
    reb_rank: Optional[int] = None
    ast_rank: Optional[int] = None
    tov_rank: Optional[int] = None
    stl_rank: Optional[int] = None
    blk_rank: Optional[int] = None
    blka_rank: Optional[int] = None
    pf_rank: Optional[int] = None
    pfd_rank: Optional[int] = None
    pts_rank: Optional[int] = None
    plus_minus_rank: Optional[int] = None
    nba_fantasy_pts_rank: Optional[int] = None
    dd2_rank: Optional[int] = None
    td3_rank: Optional[int] = None
    wnba_fantasy_pts_rank: Optional[int] = None
    pct_dreb: Optional[float] = None
    pct_stl: Optional[float] = None
    pct_blk: Optional[float] = None
    opp_pts_off_tov: Optional[float] = None
    opp_pts_2nd_chance: Optional[float] = None
    opp_pts_fb: Optional[float] = None
    opp_pts_paint: Optional[float] = None
    def_ws: Optional[float] = None
    def_ws_raw: Optional[float] = None
    pct_dreb_rank: Optional[int] = None
    pct_stl_rank: Optional[int] = None
    pct_blk_rank: Optional[int] = None
    opp_pts_off_tov_rank: Optional[int] = None
    opp_pts_2nd_chance_rank: Optional[int] = None
    opp_pts_fb_rank: Optional[int] = None
    opp_pts_paint_rank: Optional[int] = None
    def_ws_rank: Optional[int] = None
    pts_off_tov: Optional[float] = None
    pts_2nd_chance: Optional[float] = None
    pts_fb: Optional[float] = None
    pts_paint: Optional[float] = None
    pts_off_tov_rank: Optional[int] = None
    pts_2nd_chance_rank: Optional[int] = None
    pts_fb_rank: Optional[int] = None
    pts_paint_rank: Optional[int] = None
    pct_fga_2pt: Optional[float] = None
    pct_fga_3pt: Optional[float] = None
    pct_pts_2pt: Optional[float] = None
    pct_pts_2pt_mr: Optional[float] = None
    pct_pts_3pt: Optional[float] = None
    pct_pts_fb: Optional[float] = None
    pct_pts_ft: Optional[float] = None
    pct_pts_off_tov: Optional[float] = None
    pct_pts_paint: Optional[float] = None
    pct_ast_2pm: Optional[float] = None
    pct_uast_2pm: Optional[float] = None
    pct_ast_3pm: Optional[float] = None
    pct_uast_3pm: Optional[float] = None
    pct_ast_fgm: Optional[float] = None
    pct_uast_fgm: Optional[float] = None
    pct_fga_2pt_rank: Optional[int] = None
    pct_fga_3pt_rank: Optional[int] = None
    pct_pts_2pt_rank: Optional[int] = None
    pct_pts_2pt_mr_rank: Optional[int] = None
    pct_pts_3pt_rank: Optional[int] = None
    pct_pts_fb_rank: Optional[int] = None
    pct_pts_ft_rank: Optional[int] = None
    pct_pts_off_tov_rank: Optional[int] = None
    pct_pts_paint_rank: Optional[int] = None
    pct_ast_2pm_rank: Optional[int] = None
    pct_uast_2pm_rank: Optional[int] = None
    pct_ast_3pm_rank: Optional[int] = None
    pct_uast_3pm_rank: Optional[int] = None
    pct_ast_fgm_rank: Optional[int] = None
    pct_uast_fgm_rank: Optional[int] = None
    pct_fgm: Optional[float] = None
    pct_fga: Optional[float] = None
    pct_fg3m: Optional[float] = None
    pct_fg3a: Optional[float] = None
    pct_ftm: Optional[float] = None
    pct_fta: Optional[float] = None
    pct_oreb: Optional[float] = None
    pct_reb: Optional[float] = None
    pct_ast: Optional[float] = None
    pct_tov: Optional[float] = None
    pct_blka: Optional[float] = None
    pct_pf: Optional[float] = None
    pct_pfd: Optional[float] = None
    pct_pts: Optional[float] = None
    pct_fgm_rank: Optional[int] = None
    pct_fga_rank: Optional[int] = None
    pct_fg3m_rank: Optional[int] = None
    pct_fg3a_rank: Optional[int] = None
    pct_ftm_rank: Optional[int] = None
    pct_fta_rank: Optional[int] = None
    pct_oreb_rank: Optional[int] = None
    pct_reb_rank: Optional[int] = None
    pct_ast_rank: Optional[int] = None
    pct_tov_rank: Optional[int] = None
    pct_blka_rank: Optional[int] = None
    pct_pf_rank: Optional[int] = None
    pct_pfd_rank: Optional[int] = None
    pct_pts_rank: Optional[int] = None


class TeamSeasonStats(NbaStatsDataset):
    """`team_season_stats` — declared from the latest published/committed parquet."""

    team_id: Optional[int] = None
    team_name: Optional[str] = None
    gp: Optional[int] = None
    w: Optional[int] = None
    l: Optional[int] = None
    w_pct: Optional[float] = None
    min: Optional[float] = None
    e_off_rating: Optional[float] = None
    off_rating: Optional[float] = None
    e_def_rating: Optional[float] = None
    def_rating: Optional[float] = None
    e_net_rating: Optional[float] = None
    net_rating: Optional[float] = None
    ast_pct: Optional[float] = None
    ast_to: Optional[float] = None
    ast_ratio: Optional[float] = None
    oreb_pct: Optional[float] = None
    dreb_pct: Optional[float] = None
    reb_pct: Optional[float] = None
    tm_tov_pct: Optional[float] = None
    efg_pct: Optional[float] = None
    ts_pct: Optional[float] = None
    e_pace: Optional[float] = None
    pace: Optional[float] = None
    pace_per40: Optional[float] = None
    poss: Optional[int] = None
    pie: Optional[float] = None
    gp_rank: Optional[int] = None
    w_rank: Optional[int] = None
    l_rank: Optional[int] = None
    w_pct_rank: Optional[int] = None
    min_rank: Optional[int] = None
    off_rating_rank: Optional[int] = None
    def_rating_rank: Optional[int] = None
    net_rating_rank: Optional[int] = None
    ast_pct_rank: Optional[int] = None
    ast_to_rank: Optional[int] = None
    ast_ratio_rank: Optional[int] = None
    oreb_pct_rank: Optional[int] = None
    dreb_pct_rank: Optional[int] = None
    reb_pct_rank: Optional[int] = None
    tm_tov_pct_rank: Optional[int] = None
    efg_pct_rank: Optional[int] = None
    ts_pct_rank: Optional[int] = None
    pace_rank: Optional[int] = None
    pie_rank: Optional[int] = None
    season: Optional[int] = None
    season_type: Optional[str] = None
    measure_type: Optional[str] = None
    per_mode: Optional[str] = None
    fgm: Optional[float] = None
    fga: Optional[float] = None
    fg_pct: Optional[float] = None
    fg3m: Optional[float] = None
    fg3a: Optional[float] = None
    fg3_pct: Optional[float] = None
    ftm: Optional[float] = None
    fta: Optional[float] = None
    ft_pct: Optional[float] = None
    oreb: Optional[float] = None
    dreb: Optional[float] = None
    reb: Optional[float] = None
    ast: Optional[float] = None
    tov: Optional[float] = None
    stl: Optional[float] = None
    blk: Optional[float] = None
    blka: Optional[float] = None
    pf: Optional[float] = None
    pfd: Optional[float] = None
    pts: Optional[float] = None
    plus_minus: Optional[float] = None
    fgm_rank: Optional[int] = None
    fga_rank: Optional[int] = None
    fg_pct_rank: Optional[int] = None
    fg3m_rank: Optional[int] = None
    fg3a_rank: Optional[int] = None
    fg3_pct_rank: Optional[int] = None
    ftm_rank: Optional[int] = None
    fta_rank: Optional[int] = None
    ft_pct_rank: Optional[int] = None
    oreb_rank: Optional[int] = None
    dreb_rank: Optional[int] = None
    reb_rank: Optional[int] = None
    ast_rank: Optional[int] = None
    tov_rank: Optional[int] = None
    stl_rank: Optional[int] = None
    blk_rank: Optional[int] = None
    blka_rank: Optional[int] = None
    pf_rank: Optional[int] = None
    pfd_rank: Optional[int] = None
    pts_rank: Optional[int] = None
    plus_minus_rank: Optional[int] = None
    opp_pts_off_tov: Optional[float] = None
    opp_pts_2nd_chance: Optional[float] = None
    opp_pts_fb: Optional[float] = None
    opp_pts_paint: Optional[float] = None
    opp_pts_off_tov_rank: Optional[int] = None
    opp_pts_2nd_chance_rank: Optional[int] = None
    opp_pts_fb_rank: Optional[int] = None
    opp_pts_paint_rank: Optional[int] = None
    pts_off_tov: Optional[float] = None
    pts_2nd_chance: Optional[float] = None
    pts_fb: Optional[float] = None
    pts_paint: Optional[float] = None
    pts_off_tov_rank: Optional[int] = None
    pts_2nd_chance_rank: Optional[int] = None
    pts_fb_rank: Optional[int] = None
    pts_paint_rank: Optional[int] = None
    opp_fgm: Optional[float] = None
    opp_fga: Optional[float] = None
    opp_fg_pct: Optional[float] = None
    opp_fg3m: Optional[float] = None
    opp_fg3a: Optional[float] = None
    opp_fg3_pct: Optional[float] = None
    opp_ftm: Optional[float] = None
    opp_fta: Optional[float] = None
    opp_ft_pct: Optional[float] = None
    opp_oreb: Optional[float] = None
    opp_dreb: Optional[float] = None
    opp_reb: Optional[float] = None
    opp_ast: Optional[float] = None
    opp_tov: Optional[float] = None
    opp_stl: Optional[float] = None
    opp_blk: Optional[float] = None
    opp_blka: Optional[float] = None
    opp_pf: Optional[float] = None
    opp_pfd: Optional[float] = None
    opp_pts: Optional[float] = None
    opp_fgm_rank: Optional[int] = None
    opp_fga_rank: Optional[int] = None
    opp_fg_pct_rank: Optional[int] = None
    opp_fg3m_rank: Optional[int] = None
    opp_fg3a_rank: Optional[int] = None
    opp_fg3_pct_rank: Optional[int] = None
    opp_ftm_rank: Optional[int] = None
    opp_fta_rank: Optional[int] = None
    opp_ft_pct_rank: Optional[int] = None
    opp_oreb_rank: Optional[int] = None
    opp_dreb_rank: Optional[int] = None
    opp_reb_rank: Optional[int] = None
    opp_ast_rank: Optional[int] = None
    opp_tov_rank: Optional[int] = None
    opp_stl_rank: Optional[int] = None
    opp_blk_rank: Optional[int] = None
    opp_blka_rank: Optional[int] = None
    opp_pf_rank: Optional[int] = None
    opp_pfd_rank: Optional[int] = None
    opp_pts_rank: Optional[int] = None
    pct_fga_2pt: Optional[float] = None
    pct_fga_3pt: Optional[float] = None
    pct_pts_2pt: Optional[float] = None
    pct_pts_2pt_mr: Optional[float] = None
    pct_pts_3pt: Optional[float] = None
    pct_pts_fb: Optional[float] = None
    pct_pts_ft: Optional[float] = None
    pct_pts_off_tov: Optional[float] = None
    pct_pts_paint: Optional[float] = None
    pct_ast_2pm: Optional[float] = None
    pct_uast_2pm: Optional[float] = None
    pct_ast_3pm: Optional[float] = None
    pct_uast_3pm: Optional[float] = None
    pct_ast_fgm: Optional[float] = None
    pct_uast_fgm: Optional[float] = None
    pct_fga_2pt_rank: Optional[int] = None
    pct_fga_3pt_rank: Optional[int] = None
    pct_pts_2pt_rank: Optional[int] = None
    pct_pts_2pt_mr_rank: Optional[int] = None
    pct_pts_3pt_rank: Optional[int] = None
    pct_pts_fb_rank: Optional[int] = None
    pct_pts_ft_rank: Optional[int] = None
    pct_pts_off_tov_rank: Optional[int] = None
    pct_pts_paint_rank: Optional[int] = None
    pct_ast_2pm_rank: Optional[int] = None
    pct_uast_2pm_rank: Optional[int] = None
    pct_ast_3pm_rank: Optional[int] = None
    pct_uast_3pm_rank: Optional[int] = None
    pct_ast_fgm_rank: Optional[int] = None
    pct_uast_fgm_rank: Optional[int] = None


class Lineups(NbaStatsDataset):
    """`lineups` — declared from the latest published/committed parquet."""

    group_set: Optional[str] = None
    group_id: Optional[str] = None
    group_name: Optional[str] = None
    team_id: Optional[int] = None
    team_abbreviation: Optional[str] = None
    gp: Optional[int] = None
    w: Optional[int] = None
    l: Optional[int] = None
    w_pct: Optional[float] = None
    min: Optional[float] = None
    e_off_rating: Optional[float] = None
    off_rating: Optional[float] = None
    e_def_rating: Optional[float] = None
    def_rating: Optional[float] = None
    e_net_rating: Optional[float] = None
    net_rating: Optional[float] = None
    ast_pct: Optional[float] = None
    ast_to: Optional[float] = None
    ast_ratio: Optional[float] = None
    oreb_pct: Optional[float] = None
    dreb_pct: Optional[float] = None
    reb_pct: Optional[float] = None
    tm_tov_pct: Optional[float] = None
    efg_pct: Optional[float] = None
    ts_pct: Optional[float] = None
    e_pace: Optional[float] = None
    pace: Optional[float] = None
    pace_per40: Optional[float] = None
    poss: Optional[int] = None
    pie: Optional[float] = None
    gp_rank: Optional[int] = None
    w_rank: Optional[int] = None
    l_rank: Optional[int] = None
    w_pct_rank: Optional[int] = None
    min_rank: Optional[int] = None
    off_rating_rank: Optional[int] = None
    def_rating_rank: Optional[int] = None
    net_rating_rank: Optional[int] = None
    ast_pct_rank: Optional[int] = None
    ast_to_rank: Optional[int] = None
    ast_ratio_rank: Optional[int] = None
    oreb_pct_rank: Optional[int] = None
    dreb_pct_rank: Optional[int] = None
    reb_pct_rank: Optional[int] = None
    tm_tov_pct_rank: Optional[int] = None
    efg_pct_rank: Optional[int] = None
    ts_pct_rank: Optional[int] = None
    pace_rank: Optional[int] = None
    pie_rank: Optional[int] = None
    sum_time_played: Optional[int] = None
    season: Optional[int] = None
    season_type: Optional[str] = None
    measure_type: Optional[str] = None
    per_mode: Optional[str] = None
    fgm: Optional[float] = None
    fga: Optional[float] = None
    fg_pct: Optional[float] = None
    fg3m: Optional[float] = None
    fg3a: Optional[float] = None
    fg3_pct: Optional[float] = None
    ftm: Optional[float] = None
    fta: Optional[float] = None
    ft_pct: Optional[float] = None
    oreb: Optional[float] = None
    dreb: Optional[float] = None
    reb: Optional[float] = None
    ast: Optional[float] = None
    tov: Optional[float] = None
    stl: Optional[float] = None
    blk: Optional[float] = None
    blka: Optional[float] = None
    pf: Optional[float] = None
    pfd: Optional[float] = None
    pts: Optional[float] = None
    plus_minus: Optional[float] = None
    fgm_rank: Optional[int] = None
    fga_rank: Optional[int] = None
    fg_pct_rank: Optional[int] = None
    fg3m_rank: Optional[int] = None
    fg3a_rank: Optional[int] = None
    fg3_pct_rank: Optional[int] = None
    ftm_rank: Optional[int] = None
    fta_rank: Optional[int] = None
    ft_pct_rank: Optional[int] = None
    oreb_rank: Optional[int] = None
    dreb_rank: Optional[int] = None
    reb_rank: Optional[int] = None
    ast_rank: Optional[int] = None
    tov_rank: Optional[int] = None
    stl_rank: Optional[int] = None
    blk_rank: Optional[int] = None
    blka_rank: Optional[int] = None
    pf_rank: Optional[int] = None
    pfd_rank: Optional[int] = None
    pts_rank: Optional[int] = None
    plus_minus_rank: Optional[int] = None
    pts_off_tov: Optional[float] = None
    pts_2nd_chance: Optional[float] = None
    pts_fb: Optional[float] = None
    pts_paint: Optional[float] = None
    opp_pts_off_tov: Optional[float] = None
    opp_pts_2nd_chance: Optional[float] = None
    opp_pts_fb: Optional[float] = None
    opp_pts_paint: Optional[float] = None
    pts_off_tov_rank: Optional[int] = None
    pts_2nd_chance_rank: Optional[int] = None
    pts_fb_rank: Optional[int] = None
    pts_paint_rank: Optional[int] = None
    opp_pts_off_tov_rank: Optional[int] = None
    opp_pts_2nd_chance_rank: Optional[int] = None
    opp_pts_fb_rank: Optional[int] = None
    opp_pts_paint_rank: Optional[int] = None
    opp_fgm: Optional[float] = None
    opp_fga: Optional[float] = None
    opp_fg_pct: Optional[float] = None
    opp_fg3m: Optional[float] = None
    opp_fg3a: Optional[float] = None
    opp_fg3_pct: Optional[float] = None
    opp_ftm: Optional[float] = None
    opp_fta: Optional[float] = None
    opp_ft_pct: Optional[float] = None
    opp_oreb: Optional[float] = None
    opp_dreb: Optional[float] = None
    opp_reb: Optional[float] = None
    opp_ast: Optional[float] = None
    opp_tov: Optional[float] = None
    opp_stl: Optional[float] = None
    opp_blk: Optional[float] = None
    opp_blka: Optional[float] = None
    opp_pf: Optional[float] = None
    opp_pfd: Optional[float] = None
    opp_pts: Optional[float] = None
    opp_fgm_rank: Optional[int] = None
    opp_fga_rank: Optional[int] = None
    opp_fg_pct_rank: Optional[int] = None
    opp_fg3m_rank: Optional[int] = None
    opp_fg3a_rank: Optional[int] = None
    opp_fg3_pct_rank: Optional[int] = None
    opp_ftm_rank: Optional[int] = None
    opp_fta_rank: Optional[int] = None
    opp_ft_pct_rank: Optional[int] = None
    opp_oreb_rank: Optional[int] = None
    opp_dreb_rank: Optional[int] = None
    opp_reb_rank: Optional[int] = None
    opp_ast_rank: Optional[int] = None
    opp_tov_rank: Optional[int] = None
    opp_stl_rank: Optional[int] = None
    opp_blk_rank: Optional[int] = None
    opp_blka_rank: Optional[int] = None
    opp_pf_rank: Optional[int] = None
    opp_pfd_rank: Optional[int] = None
    opp_pts_rank: Optional[int] = None
    pct_fga_2pt: Optional[float] = None
    pct_fga_3pt: Optional[float] = None
    pct_pts_2pt: Optional[float] = None
    pct_pts_2pt_mr: Optional[float] = None
    pct_pts_3pt: Optional[float] = None
    pct_pts_fb: Optional[float] = None
    pct_pts_ft: Optional[float] = None
    pct_pts_off_tov: Optional[float] = None
    pct_pts_paint: Optional[float] = None
    pct_ast_2pm: Optional[float] = None
    pct_uast_2pm: Optional[float] = None
    pct_ast_3pm: Optional[float] = None
    pct_uast_3pm: Optional[float] = None
    pct_ast_fgm: Optional[float] = None
    pct_uast_fgm: Optional[float] = None
    pct_fga_2pt_rank: Optional[int] = None
    pct_fga_3pt_rank: Optional[int] = None
    pct_pts_2pt_rank: Optional[int] = None
    pct_pts_2pt_mr_rank: Optional[int] = None
    pct_pts_3pt_rank: Optional[int] = None
    pct_pts_fb_rank: Optional[int] = None
    pct_pts_ft_rank: Optional[int] = None
    pct_pts_off_tov_rank: Optional[int] = None
    pct_pts_paint_rank: Optional[int] = None
    pct_ast_2pm_rank: Optional[int] = None
    pct_uast_2pm_rank: Optional[int] = None
    pct_ast_3pm_rank: Optional[int] = None
    pct_uast_3pm_rank: Optional[int] = None
    pct_ast_fgm_rank: Optional[int] = None
    pct_uast_fgm_rank: Optional[int] = None


class Rosters(NbaStatsDataset):
    """`rosters` — declared from the latest published/committed parquet."""

    team_id: Optional[int] = None
    season: Optional[int] = None
    league_id: Optional[str] = None
    player: Optional[str] = None
    nickname: Optional[str] = None
    player_slug: Optional[str] = None
    num: Optional[str] = None
    position: Optional[str] = None
    height: Optional[str] = None
    weight: Optional[str] = None
    birth_date: Optional[str] = None
    age: Optional[float] = None
    exp: Optional[str] = None
    school: Optional[str] = None
    player_id: Optional[int] = None
    how_acquired: Optional[str] = None
    season_type: Optional[str] = None


class Coaches(NbaStatsDataset):
    """`coaches` — declared from the latest published/committed parquet."""

    team_id: Optional[int] = None
    season: Optional[int] = None
    coach_id: Optional[int] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    coach_name: Optional[str] = None
    is_assistant: Optional[int] = None
    coach_type: Optional[str] = None
    sort_sequence: Optional[int] = None
    sub_sort_sequence: Optional[int] = None
    season_type: Optional[str] = None


class Draft(NbaStatsDataset):
    """`draft` — declared from the published draft_2025.parquet."""

    person_id: Optional[int] = None
    player_name: Optional[str] = None
    season: Optional[int] = None
    round_number: Optional[int] = None
    round_pick: Optional[int] = None
    overall_pick: Optional[int] = None
    draft_type: Optional[str] = None
    team_id: Optional[int] = None
    team_city: Optional[str] = None
    team_name: Optional[str] = None
    team_abbreviation: Optional[str] = None
    organization: Optional[str] = None
    organization_type: Optional[str] = None
    player_profile_flag: Optional[int] = None


class PlayerGameLogs(NbaStatsDataset):
    """`player_game_logs` -- one row per player-game (leaguegamelog PlayerOrTeam=P)."""

    season_id: Optional[str] = None
    player_id: Optional[int] = None
    player_name: Optional[str] = None
    team_id: Optional[int] = None
    team_abbreviation: Optional[str] = None
    team_name: Optional[str] = None
    game_id: Optional[str] = None
    game_date: Optional[str] = None
    matchup: Optional[str] = None
    wl: Optional[str] = None
    min: Optional[int] = None
    fgm: Optional[int] = None
    fga: Optional[int] = None
    fg_pct: Optional[float] = None
    fg3m: Optional[int] = None
    fg3a: Optional[int] = None
    fg3_pct: Optional[float] = None
    ftm: Optional[int] = None
    fta: Optional[int] = None
    ft_pct: Optional[float] = None
    oreb: Optional[int] = None
    dreb: Optional[int] = None
    reb: Optional[int] = None
    ast: Optional[int] = None
    stl: Optional[int] = None
    blk: Optional[int] = None
    tov: Optional[int] = None
    pf: Optional[int] = None
    pts: Optional[int] = None
    plus_minus: Optional[int] = None
    fantasy_pts: Optional[float] = None
    video_available: Optional[int] = None
    season: Optional[int] = None
    season_type: Optional[str] = None


class TeamGameLogs(NbaStatsDataset):
    """`team_game_logs` -- one row per team-game (leaguegamelog PlayerOrTeam=T)."""

    season_id: Optional[str] = None
    team_id: Optional[int] = None
    team_abbreviation: Optional[str] = None
    team_name: Optional[str] = None
    game_id: Optional[str] = None
    game_date: Optional[str] = None
    matchup: Optional[str] = None
    wl: Optional[str] = None
    min: Optional[int] = None
    fgm: Optional[int] = None
    fga: Optional[int] = None
    fg_pct: Optional[float] = None
    fg3m: Optional[int] = None
    fg3a: Optional[int] = None
    fg3_pct: Optional[float] = None
    ftm: Optional[int] = None
    fta: Optional[int] = None
    ft_pct: Optional[float] = None
    oreb: Optional[int] = None
    dreb: Optional[int] = None
    reb: Optional[int] = None
    ast: Optional[int] = None
    stl: Optional[int] = None
    blk: Optional[int] = None
    tov: Optional[int] = None
    pf: Optional[int] = None
    pts: Optional[int] = None
    plus_minus: Optional[int] = None
    video_available: Optional[int] = None
    season: Optional[int] = None
    season_type: Optional[str] = None


class GameRosters(NbaStatsDataset):
    """`game_rosters` — declared from the latest published/committed parquet."""

    player_id: Optional[int] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    jersey_num: Optional[str] = None
    team_id: Optional[int] = None
    team_city: Optional[str] = None
    team_name: Optional[str] = None
    team_abbreviation: Optional[str] = None
    season: Optional[int] = None
    game_id: Optional[str] = None
    season_type_id: Optional[str] = None


class Officials(NbaStatsDataset):
    """`officials` — declared from the latest published/committed parquet."""

    official_id: Optional[int] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    jersey_num: Optional[str] = None
    season: Optional[int] = None
    game_id: Optional[str] = None
    season_type_id: Optional[str] = None


class PlayerBoxscores(NbaStatsDataset):
    """`player_boxscores` — declared from the latest published/committed parquet."""

    team_id: Optional[int] = None
    team_city: Optional[str] = None
    team_name: Optional[str] = None
    team_tricode: Optional[str] = None
    team_slug: Optional[str] = None
    side: Optional[str] = None
    person_id: Optional[int] = None
    first_name: Optional[str] = None
    family_name: Optional[str] = None
    name_i: Optional[str] = None
    player_slug: Optional[str] = None
    position: Optional[str] = None
    comment: Optional[str] = None
    jersey_num: Optional[str] = None
    minutes: Optional[str] = None
    field_goals_made: Optional[int] = None
    field_goals_attempted: Optional[int] = None
    field_goals_percentage: Optional[float] = None
    three_pointers_made: Optional[int] = None
    three_pointers_attempted: Optional[int] = None
    three_pointers_percentage: Optional[float] = None
    free_throws_made: Optional[int] = None
    free_throws_attempted: Optional[int] = None
    free_throws_percentage: Optional[float] = None
    rebounds_offensive: Optional[int] = None
    rebounds_defensive: Optional[int] = None
    rebounds_total: Optional[int] = None
    assists: Optional[int] = None
    steals: Optional[int] = None
    blocks: Optional[int] = None
    turnovers: Optional[int] = None
    fouls_personal: Optional[int] = None
    points: Optional[int] = None
    plus_minus_points: Optional[float] = None
    game_id: Optional[str] = None
    season: Optional[int] = None
    season_type_id: Optional[str] = None


class TeamBoxscores(NbaStatsDataset):
    """`team_boxscores` — declared from the latest published/committed parquet."""

    team_id: Optional[int] = None
    team_city: Optional[str] = None
    team_name: Optional[str] = None
    team_tricode: Optional[str] = None
    team_slug: Optional[str] = None
    side: Optional[str] = None
    minutes: Optional[str] = None
    field_goals_made: Optional[int] = None
    field_goals_attempted: Optional[int] = None
    field_goals_percentage: Optional[float] = None
    three_pointers_made: Optional[int] = None
    three_pointers_attempted: Optional[int] = None
    three_pointers_percentage: Optional[float] = None
    free_throws_made: Optional[int] = None
    free_throws_attempted: Optional[int] = None
    free_throws_percentage: Optional[float] = None
    rebounds_offensive: Optional[int] = None
    rebounds_defensive: Optional[int] = None
    rebounds_total: Optional[int] = None
    assists: Optional[int] = None
    steals: Optional[int] = None
    blocks: Optional[int] = None
    turnovers: Optional[int] = None
    fouls_personal: Optional[int] = None
    points: Optional[int] = None
    plus_minus_points: Optional[float] = None
    game_id: Optional[str] = None
    season: Optional[int] = None
    season_type_id: Optional[str] = None


class Shots(NbaStatsDataset):
    """`shots` — declared from the latest published/committed parquet."""

    game_id: Optional[str] = None
    season: Optional[int] = None
    period: Optional[int] = None
    clock: Optional[str] = None
    team_id: Optional[int] = None
    team_tricode: Optional[str] = None
    person_id: Optional[int] = None
    player_name: Optional[str] = None
    action_type: Optional[str] = None
    sub_type: Optional[str] = None
    shot_result: Optional[str] = None
    shot_value: Optional[int] = None
    shot_distance: Optional[int] = None
    x_legacy: Optional[int] = None
    y_legacy: Optional[int] = None
    description: Optional[str] = None
    score_home: Optional[str] = None
    score_away: Optional[str] = None
    season_type_id: Optional[str] = None


class ScheduleMaster(NbaStatsDataset):
    """`schedule_master` — declared from the latest published/committed parquet."""

    arena_city: Optional[str] = None
    arena_name: Optional[str] = None
    arena_state: Optional[str] = None
    away_team_city: Optional[str] = None
    away_team_id: Optional[int] = None
    away_team_losses: Optional[int] = None
    away_team_name: Optional[str] = None
    away_team_score: Optional[int] = None
    away_team_seed: Optional[int] = None
    away_team_slug: Optional[str] = None
    away_team_time: Optional[str] = None
    away_team_tricode: Optional[str] = None
    away_team_wins: Optional[int] = None
    branch_link: Optional[str] = None
    day: Optional[str] = None
    game_code: Optional[str] = None
    game_date: Optional[str] = None
    game_date_est: Optional[str] = None
    game_date_time_est: Optional[str] = None
    game_date_time_utc: Optional[str] = None
    game_date_utc: Optional[str] = None
    game_id: Optional[str] = None
    game_label: Optional[str] = None
    game_sequence: Optional[int] = None
    game_status: Optional[int] = None
    game_status_text: Optional[str] = None
    game_sub_label: Optional[str] = None
    game_subtype: Optional[str] = None
    game_time_est: Optional[str] = None
    game_time_utc: Optional[str] = None
    home_team_city: Optional[str] = None
    home_team_id: Optional[int] = None
    home_team_losses: Optional[int] = None
    home_team_name: Optional[str] = None
    home_team_score: Optional[int] = None
    home_team_seed: Optional[int] = None
    home_team_slug: Optional[str] = None
    home_team_time: Optional[str] = None
    home_team_tricode: Optional[str] = None
    home_team_wins: Optional[int] = None
    if_necessary: Optional[str] = None
    in_game_rosters: Optional[bool] = None
    in_officials: Optional[bool] = None
    in_pbp: Optional[bool] = None
    in_player_boxscores: Optional[bool] = None
    in_team_boxscores: Optional[bool] = None
    is_neutral: Optional[bool] = None
    league_id: Optional[str] = None
    month_num: Optional[int] = None
    postponed_status: Optional[str] = None
    season: Optional[int] = None
    season_type_description: Optional[str] = None
    season_type_id: Optional[str] = None
    series_game_number: Optional[str] = None
    series_text: Optional[str] = None
    week_name: Optional[str] = None
    week_number: Optional[int] = None


class GamesInDataRepo(NbaStatsDataset):
    """`games_in_data_repo` — declared from the latest published/committed parquet."""

    arena_city: Optional[str] = None
    arena_name: Optional[str] = None
    arena_state: Optional[str] = None
    away_team_city: Optional[str] = None
    away_team_id: Optional[int] = None
    away_team_losses: Optional[int] = None
    away_team_name: Optional[str] = None
    away_team_score: Optional[int] = None
    away_team_seed: Optional[int] = None
    away_team_slug: Optional[str] = None
    away_team_time: Optional[str] = None
    away_team_tricode: Optional[str] = None
    away_team_wins: Optional[int] = None
    branch_link: Optional[str] = None
    day: Optional[str] = None
    game_code: Optional[str] = None
    game_date: Optional[str] = None
    game_date_est: Optional[str] = None
    game_date_time_est: Optional[str] = None
    game_date_time_utc: Optional[str] = None
    game_date_utc: Optional[str] = None
    game_id: Optional[str] = None
    game_label: Optional[str] = None
    game_sequence: Optional[int] = None
    game_status: Optional[int] = None
    game_status_text: Optional[str] = None
    game_sub_label: Optional[str] = None
    game_subtype: Optional[str] = None
    game_time_est: Optional[str] = None
    game_time_utc: Optional[str] = None
    home_team_city: Optional[str] = None
    home_team_id: Optional[int] = None
    home_team_losses: Optional[int] = None
    home_team_name: Optional[str] = None
    home_team_score: Optional[int] = None
    home_team_seed: Optional[int] = None
    home_team_slug: Optional[str] = None
    home_team_time: Optional[str] = None
    home_team_tricode: Optional[str] = None
    home_team_wins: Optional[int] = None
    if_necessary: Optional[str] = None
    in_game_rosters: Optional[bool] = None
    in_officials: Optional[bool] = None
    in_pbp: Optional[bool] = None
    in_player_boxscores: Optional[bool] = None
    in_team_boxscores: Optional[bool] = None
    is_neutral: Optional[bool] = None
    league_id: Optional[str] = None
    month_num: Optional[int] = None
    postponed_status: Optional[str] = None
    season: Optional[int] = None
    season_type_description: Optional[str] = None
    season_type_id: Optional[str] = None
    series_game_number: Optional[str] = None
    series_text: Optional[str] = None
    week_name: Optional[str] = None
    week_number: Optional[int] = None


class GameMatchups(NbaStatsDataset):
    """`game_matchups` — declared from the real compiled 2025-26 parquet.

    One row per (game, offensive player, defender). The ``off_``/``def_``
    prefixes are the payload's nesting, measured rather than assumed: the outer
    player is the scorer (see ``reshape/build.py::matchup_rows``). ``game_id``
    is Utf8 for the usual reason — "0022500001" loses its padding as an int —
    while both person ids and both team ids are Int64.
    """

    off_team_id: Optional[int] = None
    off_team_city: Optional[str] = None
    off_team_name: Optional[str] = None
    off_team_tricode: Optional[str] = None
    off_team_slug: Optional[str] = None
    def_team_id: Optional[int] = None
    side: Optional[str] = None
    off_person_id: Optional[int] = None
    off_first_name: Optional[str] = None
    off_family_name: Optional[str] = None
    off_name_i: Optional[str] = None
    off_player_slug: Optional[str] = None
    off_position: Optional[str] = None
    off_comment: Optional[str] = None
    off_jersey_num: Optional[str] = None
    def_person_id: Optional[int] = None
    def_first_name: Optional[str] = None
    def_family_name: Optional[str] = None
    def_name_i: Optional[str] = None
    def_player_slug: Optional[str] = None
    def_jersey_num: Optional[str] = None
    matchup_minutes: Optional[str] = None
    matchup_minutes_sort: Optional[float] = None
    partial_possessions: Optional[float] = None
    percentage_defender_total_time: Optional[float] = None
    percentage_offensive_total_time: Optional[float] = None
    percentage_total_time_both_on: Optional[float] = None
    switches_on: Optional[int] = None
    player_points: Optional[int] = None
    team_points: Optional[int] = None
    matchup_assists: Optional[int] = None
    matchup_potential_assists: Optional[int] = None
    matchup_turnovers: Optional[int] = None
    matchup_blocks: Optional[int] = None
    matchup_field_goals_made: Optional[int] = None
    matchup_field_goals_attempted: Optional[int] = None
    matchup_field_goals_percentage: Optional[float] = None
    matchup_three_pointers_made: Optional[int] = None
    matchup_three_pointers_attempted: Optional[int] = None
    matchup_three_pointers_percentage: Optional[float] = None
    help_blocks: Optional[int] = None
    help_field_goals_made: Optional[int] = None
    help_field_goals_attempted: Optional[int] = None
    help_field_goals_percentage: Optional[float] = None
    matchup_free_throws_made: Optional[int] = None
    matchup_free_throws_attempted: Optional[int] = None
    shooting_fouls: Optional[int] = None
    game_id: Optional[str] = None
    season: Optional[int] = None
    season_type_id: Optional[str] = None


class GameHustle(NbaStatsDataset):
    """`game_hustle` -- `hustlestatsboxscore` PlayerStats, one row per (game, player)."""

    game_id: Optional[str] = None
    team_id: Optional[int] = None
    team_abbreviation: Optional[str] = None
    team_city: Optional[str] = None
    player_id: Optional[int] = None
    player_name: Optional[str] = None
    start_position: Optional[str] = None
    comment: Optional[str] = None
    minutes: Optional[str] = None
    pts: Optional[int] = None
    contested_shots: Optional[int] = None
    contested_shots_2_pt: Optional[int] = None
    contested_shots_3_pt: Optional[int] = None
    deflections: Optional[int] = None
    charges_drawn: Optional[int] = None
    screen_assists: Optional[int] = None
    screen_ast_pts: Optional[int] = None
    off_loose_balls_recovered: Optional[int] = None
    def_loose_balls_recovered: Optional[int] = None
    loose_balls_recovered: Optional[int] = None
    off_boxouts: Optional[int] = None
    def_boxouts: Optional[int] = None
    box_out_player_team_rebs: Optional[int] = None
    box_out_player_rebs: Optional[int] = None
    box_outs: Optional[int] = None
    season: Optional[int] = None
    season_type_id: Optional[str] = None


class GameRotations(NbaStatsDataset):
    """`game_rotations` -- `gamerotation`, one row per (game, player, stint)."""

    game_id: Optional[str] = None
    team_id: Optional[int] = None
    team_city: Optional[str] = None
    team_name: Optional[str] = None
    person_id: Optional[int] = None
    player_first: Optional[str] = None
    player_last: Optional[str] = None
    in_time_real: Optional[int] = None
    out_time_real: Optional[int] = None
    player_pts: Optional[int] = None
    pt_diff: Optional[int] = None
    usg_pct: Optional[float] = None
    season: Optional[int] = None
    season_type_id: Optional[str] = None
    side: Optional[str] = None
    rotation_complete: Optional[bool] = None


class L2m(NbaStatsDataset):
    """`l2m` -- Last Two Minute reports, one row per graded play."""

    season: Optional[int] = None
    season_type_id: Optional[str] = None
    game_id: Optional[str] = None
    game_date: Optional[date] = None
    home_team_id: Optional[int] = None
    away_team_id: Optional[int] = None
    home_team_abbr: Optional[str] = None
    away_team_abbr: Optional[str] = None
    home_score: Optional[int] = None
    away_score: Optional[int] = None
    play_num: Optional[int] = None
    period: Optional[int] = None
    period_name: Optional[str] = None
    pc_time: Optional[str] = None
    seconds_remaining: Optional[float] = None
    call_type: Optional[str] = None
    call: Optional[str] = None
    type: Optional[str] = None
    committing: Optional[str] = None
    committing_player_id: Optional[int] = None
    disadvantaged: Optional[str] = None
    disadvantaged_player_id: Optional[int] = None
    decision: Optional[str] = None
    decision_raw: Optional[str] = None
    comment: Optional[str] = None
    difficulty: Optional[str] = None
    video_event_id: Optional[str] = None
    pos_id: Optional[int] = None
    pos_start: Optional[str] = None
    pos_end: Optional[str] = None
    pos_team_id: Optional[int] = None
    l2m_comments: Optional[str] = None


class RefereeAssignments(NbaStatsDataset):
    """`referee_assignments` -- the announced crew, one row per official per game."""

    season: Optional[int] = None
    season_type_id: Optional[str] = None
    game_id: Optional[str] = None
    game_date: Optional[date] = None
    home_team_id: Optional[int] = None
    away_team_id: Optional[int] = None
    home_team_abbr: Optional[str] = None
    away_team_abbr: Optional[str] = None
    crew_position: Optional[int] = None
    official_id: Optional[int] = None
    official_name: Optional[str] = None
    jersey_num: Optional[str] = None


class TeamStrength(NbaStatsDataset):
    """`team_strength` -- `sportsdataverse.nba.nba_team_strength` over the v3 possessions + schedule."""

    season: Optional[int] = None
    team_id: Optional[int] = None
    games: Optional[int] = None
    wins: Optional[int] = None
    losses: Optional[int] = None
    poss: Optional[int] = None
    opp_poss: Optional[int] = None
    pts: Optional[int] = None
    opp_pts: Optional[int] = None
    adj_off_rtg: Optional[float] = None
    adj_def_rtg: Optional[float] = None
    adj_net_rtg: Optional[float] = None
    sos: Optional[float] = None
    sov: Optional[float] = None
    off_rtg: Optional[float] = None
    def_rtg: Optional[float] = None
    net_rtg: Optional[float] = None
    pace: Optional[float] = None
    efg_pct: Optional[float] = None
    tov_pct: Optional[float] = None
    orb_pct: Optional[float] = None
    ft_rate: Optional[float] = None
    opp_efg_pct: Optional[float] = None
    opp_tov_pct: Optional[float] = None
    opp_orb_pct: Optional[float] = None
    opp_ft_rate: Optional[float] = None
    adj_off_rtg_rank: Optional[float] = None
    adj_def_rtg_rank: Optional[float] = None
    adj_net_rtg_rank: Optional[float] = None
    sos_rank: Optional[float] = None
    sov_rank: Optional[float] = None
    off_rtg_rank: Optional[float] = None
    def_rtg_rank: Optional[float] = None
    net_rtg_rank: Optional[float] = None
    pace_rank: Optional[float] = None
    efg_pct_rank: Optional[float] = None
    tov_pct_rank: Optional[float] = None
    orb_pct_rank: Optional[float] = None
    ft_rate_rank: Optional[float] = None
    opp_efg_pct_rank: Optional[float] = None
    opp_tov_pct_rank: Optional[float] = None
    opp_orb_pct_rank: Optional[float] = None
    opp_ft_rate_rank: Optional[float] = None
    adj_off_rtg_pct: Optional[float] = None
    adj_def_rtg_pct: Optional[float] = None
    adj_net_rtg_pct: Optional[float] = None
    sos_pct: Optional[float] = None
    sov_pct: Optional[float] = None
    off_rtg_pct: Optional[float] = None
    def_rtg_pct: Optional[float] = None
    net_rtg_pct: Optional[float] = None
    pace_pct: Optional[float] = None
    efg_pct_pct: Optional[float] = None
    tov_pct_pct: Optional[float] = None
    orb_pct_pct: Optional[float] = None
    ft_rate_pct: Optional[float] = None
    opp_efg_pct_pct: Optional[float] = None
    opp_tov_pct_pct: Optional[float] = None
    opp_orb_pct_pct: Optional[float] = None
    opp_ft_rate_pct: Optional[float] = None
    adj_off_rtg_n: Optional[int] = None
    adj_def_rtg_n: Optional[int] = None
    adj_net_rtg_n: Optional[int] = None
    sos_n: Optional[int] = None
    sov_n: Optional[int] = None
    off_rtg_n: Optional[int] = None
    def_rtg_n: Optional[int] = None
    net_rtg_n: Optional[int] = None
    pace_n: Optional[int] = None
    efg_pct_n: Optional[int] = None
    tov_pct_n: Optional[int] = None
    orb_pct_n: Optional[int] = None
    ft_rate_n: Optional[int] = None
    opp_efg_pct_n: Optional[int] = None
    opp_tov_pct_n: Optional[int] = None
    opp_orb_pct_n: Optional[int] = None
    opp_ft_rate_n: Optional[int] = None


class MetricCurves(NbaStatsDataset):
    """`metric_curves` -- `sportsdataverse.analytics.metric_curves.OUTPUT_SCHEMA` (F4-T4).

    Ids are TEXT here, unlike the reshaped datasets: the sdv-py contract keys every
    league's entities as strings so the four leagues' curves share one table, and
    `id_source` ("nba_stats") names the namespace.
    """

    season: Optional[int] = None
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    entity_name: Optional[str] = None
    team_id: Optional[str] = None
    id_source: Optional[str] = None
    metric: Optional[str] = None
    down: Optional[int] = None
    x_lo: Optional[float] = None
    x_hi: Optional[float] = None
    attempts: Optional[int] = None
    successes: Optional[int] = None
    rate: Optional[float] = None
    epa_per_att: Optional[float] = None


class RollingWindows(NbaStatsDataset):
    """`rolling_windows` -- `sportsdataverse.analytics.rolling_windows.OUTPUT_SCHEMA` + `id_source` (F3b-T2).

    Ids are TEXT, as in `MetricCurves`: the cross-league contract keys every league's
    entities as strings, and `id_source` ("nba_stats") names the namespace.
    """

    season: Optional[int] = None
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    entity_name: Optional[str] = None
    team_id: Optional[str] = None
    metric: Optional[str] = None
    window_unit: Optional[str] = None
    window_n: Optional[int] = None
    cur: Optional[float] = None
    prev: Optional[float] = None
    season_start: Optional[float] = None
    career_baseline: Optional[float] = None
    delta_prev: Optional[float] = None
    delta_season: Optional[float] = None
    delta_career: Optional[float] = None
    delta_prev_rank: Optional[int] = None
    n: Optional[int] = None
    qualified: Optional[bool] = None
    last_event_date: Optional[date] = None
    as_of_date: Optional[date] = None
    id_source: Optional[str] = None


class InjuryReport(NbaStatsDataset):
    """`injury_report` -- the official injury report, one row per listing per version."""

    season: Optional[int] = None
    report_datetime: Optional[datetime] = None
    game_date: Optional[date] = None
    game_time: Optional[str] = None
    report_matchup: Optional[str] = None
    away_team_abbr: Optional[str] = None
    home_team_abbr: Optional[str] = None
    team: Optional[str] = None
    report_player_name: Optional[str] = None
    current_status: Optional[str] = None
    reason: Optional[str] = None
    category: Optional[str] = None
    previous_status: Optional[str] = None
    game_id: Optional[str] = None
    team_id: Optional[int] = None
    person_id: Optional[int] = None
    match_method: Optional[str] = None


class ShotQuality(NbaStatsDataset):
    """`shot_quality` -- `shotqualityleaders`, one row per qualified shooter per season type."""

    season: Optional[int] = None
    season_type: Optional[str] = None
    player_id: Optional[int] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    player_name: Optional[str] = None
    jersey_num: Optional[str] = None
    position: Optional[str] = None
    team_id: Optional[int] = None
    team_city: Optional[str] = None
    team_name: Optional[str] = None
    team_abbreviation: Optional[str] = None
    avg_shot_quality: Optional[float] = None
    avg_made_shot_quality: Optional[float] = None
    avg_missed_shot_quality: Optional[float] = None
    min_shot_quality_on_make: Optional[float] = None
    avg_shot_quality_2pt: Optional[float] = None
    avg_made_shot_quality_2pt: Optional[float] = None
    avg_missed_shot_quality_2pt: Optional[float] = None
    avg_shot_quality_3pt: Optional[float] = None
    avg_made_shot_quality_3pt: Optional[float] = None
    avg_missed_shot_quality_3pt: Optional[float] = None
    fg2m: Optional[int] = None
    fg2m_rank: Optional[int] = None
    fg2a: Optional[int] = None
    fg2a_rank: Optional[int] = None
    fg3m: Optional[int] = None
    fg3m_rank: Optional[int] = None
    fg3a: Optional[int] = None
    fg3a_rank: Optional[int] = None
    fgm: Optional[int] = None
    fgm_rank: Optional[int] = None
    fga: Optional[int] = None
    fga_rank: Optional[int] = None
    fg_pct: Optional[float] = None
    fg_pct_above_expected: Optional[float] = None
    fg3_pct: Optional[float] = None
    fg3_pct_above_expected: Optional[float] = None
    avg_defensive_hand_height: Optional[float] = None
    avg_defender_ball_distance: Optional[float] = None
    avg_shooter_speed: Optional[float] = None
    avg_rotation_degrees: Optional[float] = None
    avg_defender_pressure_score: Optional[float] = None
    avg_shot_quality_rank: Optional[int] = None
    avg_made_shot_quality_rank: Optional[int] = None
    avg_missed_shot_quality_rank: Optional[int] = None
    min_shot_quality_on_make_rank: Optional[int] = None
    avg_shot_quality_2pt_rank: Optional[int] = None
    avg_made_shot_quality_2pt_rank: Optional[int] = None
    avg_missed_shot_quality_2pt_rank: Optional[int] = None
    avg_shot_quality_3pt_rank: Optional[int] = None
    avg_made_shot_quality_3pt_rank: Optional[int] = None
    avg_missed_shot_quality_3pt_rank: Optional[int] = None
    fg_pct_rank: Optional[int] = None
    fg_pct_above_expected_rank: Optional[int] = None
    fg3_pct_rank: Optional[int] = None
    fg3_pct_above_expected_rank: Optional[int] = None
    avg_defensive_hand_height_rank: Optional[int] = None
    avg_defender_ball_distance_rank: Optional[int] = None
    avg_shooter_speed_rank: Optional[int] = None
    avg_rotation_degrees_rank: Optional[int] = None
    avg_defender_pressure_score_rank: Optional[int] = None


class Gravity(NbaStatsDataset):
    """`gravity` -- `gravityleaders`, one row per qualified player per season type."""

    season: Optional[int] = None
    season_type: Optional[str] = None
    player_id: Optional[int] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    jersey_num: Optional[str] = None
    team_id: Optional[int] = None
    team_abbreviation: Optional[str] = None
    team_name: Optional[str] = None
    team_city: Optional[str] = None
    frames: Optional[int] = None
    gravity_score: Optional[float] = None
    avg_gravity_score: Optional[float] = None
    on_ball_perimeter_frames: Optional[int] = None
    on_ball_perimeter_gravity_score: Optional[float] = None
    avg_on_ball_perimeter_gravity_score: Optional[float] = None
    off_ball_perimeter_frames: Optional[int] = None
    off_ball_perimeter_gravity_score: Optional[float] = None
    avg_off_ball_perimeter_gravity_score: Optional[float] = None
    on_ball_interior_frames: Optional[int] = None
    on_ball_interior_gravity_score: Optional[float] = None
    avg_on_ball_interior_gravity_score: Optional[float] = None
    off_ball_interior_frames: Optional[int] = None
    off_ball_interior_gravity_score: Optional[float] = None
    avg_off_ball_interior_gravity_score: Optional[float] = None
    games_played: Optional[int] = None
    minutes: Optional[float] = None
    pts: Optional[float] = None
    reb: Optional[float] = None
    ast: Optional[float] = None


class Leverage(NbaStatsDataset):
    """`leverage` -- `leverageleaders`, one row per qualified player per season type."""

    season: Optional[int] = None
    season_type: Optional[str] = None
    player_id: Optional[int] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    team_id: Optional[int] = None
    team_abbreviation: Optional[str] = None
    team_name: Optional[str] = None
    team_city: Optional[str] = None
    offense: Optional[float] = None
    defense: Optional[float] = None
    full: Optional[float] = None
    shooting: Optional[float] = None
    turnovers: Optional[float] = None
    rebounds: Optional[float] = None
    creation: Optional[float] = None
    on_ball_def: Optional[float] = None
    games_played: Optional[int] = None
    minutes: Optional[float] = None
    pts: Optional[float] = None
    reb: Optional[float] = None
    ast: Optional[float] = None


class ZoneDefense(NbaStatsDataset):
    """`zone_defense` -- `zonedefenseteamleaders`, one row per team per season type per `type` (defense/offense)."""

    season: Optional[int] = None
    season_type: Optional[str] = None
    type: Optional[str] = None
    team_id: Optional[int] = None
    team_city: Optional[str] = None
    team_name: Optional[str] = None
    team_abbreviation: Optional[str] = None
    gp: Optional[int] = None
    poss: Optional[int] = None
    poss_zone: Optional[int] = None
    pct_poss_zone: Optional[float] = None
    poss_zone_pts: Optional[int] = None
    pts_per_poss_zone: Optional[float] = None
    pct_fga_2pt_zone: Optional[float] = None
    pct_fga_3pt_zone: Optional[float] = None
    pct_tov_zone: Optional[float] = None
    dreb_pct_zone: Optional[float] = None
    oreb_pct_zone: Optional[float] = None
    fg_pct_zone: Optional[float] = None
    fg3_pct_zone: Optional[float] = None
    pct_poss_no_zone: Optional[float] = None
    pts_per_poss_no_zone: Optional[float] = None
    pct_fga_2pt_no_zone: Optional[float] = None
    pct_fga_3pt_no_zone: Optional[float] = None
    pct_tov_no_zone: Optional[float] = None
    dreb_pct_no_zone: Optional[float] = None
    oreb_pct_no_zone: Optional[float] = None
    fg_pct_no_zone: Optional[float] = None
    fg3_pct_no_zone: Optional[float] = None
    gp_rank: Optional[int] = None
    pct_poss_zone_rank: Optional[int] = None
    pts_per_poss_zone_rank: Optional[int] = None
    pct_fga_2pt_zone_rank: Optional[int] = None
    pct_fga_3pt_zone_rank: Optional[int] = None
    pct_tov_zone_rank: Optional[int] = None
    dreb_pct_zone_rank: Optional[int] = None
    oreb_pct_zone_rank: Optional[int] = None
    fg_pct_zone_rank: Optional[int] = None
    fg3_pct_zone_rank: Optional[int] = None
    pct_poss_no_zone_rank: Optional[int] = None
    pts_per_poss_no_zone_rank: Optional[int] = None
    pct_fga_2pt_no_zone_rank: Optional[int] = None
    pct_fga_3pt_no_zone_rank: Optional[int] = None
    pct_tov_no_zone_rank: Optional[int] = None
    dreb_pct_no_zone_rank: Optional[int] = None
    oreb_pct_no_zone_rank: Optional[int] = None
    fg_pct_no_zone_rank: Optional[int] = None
    fg3_pct_no_zone_rank: Optional[int] = None


class HandleScores(NbaStatsDataset):
    """`handle_scores` -- `handlescore`, one row per handle (possession segment) scoring 60+, clip as `video_*`."""

    season: Optional[int] = None
    season_type: Optional[str] = None
    game_id: Optional[str] = None
    game_date: Optional[date] = None
    home_team_id: Optional[int] = None
    home_team_city: Optional[str] = None
    home_team_name: Optional[str] = None
    home_team_abbreviation: Optional[str] = None
    away_team_id: Optional[int] = None
    away_team_city: Optional[str] = None
    away_team_name: Optional[str] = None
    away_team_abbreviation: Optional[str] = None
    period: Optional[int] = None
    possession: Optional[int] = None
    start_game_clock: Optional[str] = None
    end_game_clock: Optional[str] = None
    player_id: Optional[int] = None
    player_name: Optional[str] = None
    team_id: Optional[int] = None
    team_city: Optional[str] = None
    team_name: Optional[str] = None
    team_abbreviation: Optional[str] = None
    handle_score: Optional[float] = None
    dribbles: Optional[int] = None
    through_legs_count: Optional[int] = None
    behind_back_count: Optional[int] = None
    hand_switch_count: Optional[int] = None
    total_maneuvers: Optional[int] = None
    spin_count: Optional[int] = None
    total_distance: Optional[float] = None
    max_speed: Optional[float] = None
    start_distance_to_basket: Optional[float] = None
    end_distance_to_basket: Optional[float] = None
    net_distance_change: Optional[float] = None
    avg_primary_defender_distance: Optional[float] = None
    defender_on_ground: Optional[bool] = None
    video_guid: Optional[str] = None
    video_small_url: Optional[str] = None
    video_med_url: Optional[str] = None
    video_large_url: Optional[str] = None
    video_duration: Optional[int] = None
    video_small_thumb: Optional[str] = None
    video_med_thumb: Optional[str] = None
    video_large_thumb: Optional[str] = None
    video_vtt: Optional[str] = None
    video_scc: Optional[str] = None
    video_srt: Optional[str] = None
    video_small_hls_url: Optional[str] = None
    video_med_hls_url: Optional[str] = None
    video_large_hls_url: Optional[str] = None
    video_playlist: Optional[str] = None


class DunkScores(NbaStatsDataset):
    """`dunk_scores` -- `dunkscoreleaders`, one row per dunk."""

    season: Optional[int] = None
    season_type: Optional[str] = None
    game_id: Optional[str] = None
    game_date: Optional[date] = None
    matchup: Optional[str] = None
    period: Optional[int] = None
    game_clock_time: Optional[str] = None
    event_num: Optional[int] = None
    player_id: Optional[int] = None
    player_name: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    team_id: Optional[int] = None
    team_name: Optional[str] = None
    team_city: Optional[str] = None
    team_abbreviation: Optional[str] = None
    dunk_score: Optional[float] = None
    jump_subscore: Optional[float] = None
    power_subscore: Optional[float] = None
    style_subscore: Optional[float] = None
    defensive_contest_subscore: Optional[float] = None
    max_ball_height: Optional[float] = None
    ball_speed_through_rim: Optional[float] = None
    player_vertical: Optional[float] = None
    hang_time: Optional[float] = None
    takeoff_distance: Optional[float] = None
    reverse_dunk: Optional[bool] = None
    dunk360: Optional[bool] = None
    through_the_legs: Optional[bool] = None
    alley_oop: Optional[bool] = None
    tip_in: Optional[bool] = None
    self_oop: Optional[bool] = None
    player_rotation: Optional[float] = None
    player_lateral_speed: Optional[float] = None
    ball_distance_traveled: Optional[float] = None
    ball_reach_back: Optional[float] = None
    total_ball_acceleration: Optional[float] = None
    dunking_hand: Optional[str] = None
    jumping_foot: Optional[str] = None
    pass_length: Optional[float] = None
    catching_hand: Optional[str] = None
    catch_distance: Optional[float] = None
    lateral_catch_distance: Optional[float] = None
    passer_id: Optional[int] = None
    passer_name: Optional[str] = None
    passer_first_name: Optional[str] = None
    passer_last_name: Optional[str] = None
    pass_release_point: Optional[str] = None
    shooter_id: Optional[int] = None
    shooter_name: Optional[str] = None
    shooter_first_name: Optional[str] = None
    shooter_last_name: Optional[str] = None
    shot_release_point: Optional[str] = None
    shot_length: Optional[float] = None
    defensive_contest_level: Optional[float] = None
    possible_attempted_charge: Optional[bool] = None
    video_available: Optional[bool] = None


class GameReportShots(NbaStatsDataset):
    """`game_report_shots` -- www.nba.com blueprint `shot_difficulty`, one row per shot."""

    game_id: Optional[str] = None
    season: Optional[int] = None
    period: Optional[int] = None
    game_clock: Optional[str] = None
    shot_clock: Optional[float] = None
    shot_type: Optional[str] = None
    home_score: Optional[int] = None
    away_score: Optional[int] = None
    shot_made: Optional[bool] = None
    featured: Optional[bool] = None
    shooter_player_id: Optional[int] = None
    shooter_first_name: Optional[str] = None
    shooter_last_name: Optional[str] = None
    shooter_name_i: Optional[str] = None
    shooter_team_id: Optional[int] = None
    shooter_team_city: Optional[str] = None
    shooter_team_name: Optional[str] = None
    shooter_team_abbreviation: Optional[str] = None
    defender_player_id: Optional[int] = None
    defender_first_name: Optional[str] = None
    defender_last_name: Optional[str] = None
    defender_name_i: Optional[str] = None
    defender_team_id: Optional[int] = None
    defender_team_city: Optional[str] = None
    defender_team_name: Optional[str] = None
    defender_team_abbreviation: Optional[str] = None
    contest_distance: Optional[float] = None
    contest_height: Optional[float] = None
    shot_vertical: Optional[float] = None
    shooter_speed: Optional[float] = None
    shot_distance: Optional[float] = None
    release_time: Optional[float] = None
    shot_result: Optional[str] = None
    exp_fg_pct: Optional[float] = None
    ngss_event_id: Optional[int] = None
    x: Optional[float] = None
    y: Optional[float] = None


class GameReportSpotlights(NbaStatsDataset):
    """`game_report_spotlights` -- blueprint gravity / leverage / defensive spotlights, one row per game x team x module."""

    game_id: Optional[str] = None
    season: Optional[int] = None
    module: Optional[str] = None
    side: Optional[str] = None
    team_id: Optional[int] = None
    player_id: Optional[int] = None
    player_first_name: Optional[str] = None
    player_last_name: Optional[str] = None
    player_jersey: Optional[str] = None
    player_position: Optional[str] = None
    summary: Optional[str] = None
    gravity_overall: Optional[float] = None
    gravity_on_ball_perimeter: Optional[float] = None
    gravity_off_ball_perimeter: Optional[float] = None
    gravity_on_ball_interior: Optional[float] = None
    gravity_off_ball_interior: Optional[float] = None
    gravity_frames_total: Optional[int] = None
    gravity_frames_on_ball: Optional[int] = None
    gravity_heat_maps: Optional[str] = None
    leverage_overall: Optional[float] = None
    leverage_shooting: Optional[float] = None
    leverage_creation: Optional[float] = None
    leverage_on_ball_defense: Optional[float] = None
    leverage_rebounding: Optional[float] = None
    leverage_turnovers: Optional[float] = None
    matchup_player_id: Optional[int] = None
    matchup_player_first_name: Optional[str] = None
    matchup_player_last_name: Optional[str] = None
    matchup_team_id: Optional[int] = None
    matchup_time: Optional[str] = None
    total_defense_time: Optional[str] = None
    matchup_player_points: Optional[int] = None
    matchup_team_points: Optional[int] = None
    matchup_fgm: Optional[int] = None
    matchup_fga: Optional[int] = None
    matchup_fg_pct: Optional[float] = None
    matchup_fg3m: Optional[int] = None
    matchup_fg3a: Optional[int] = None
    matchup_fg3_pct: Optional[float] = None
    matchup_assists: Optional[int] = None


class GameReportMoments(NbaStatsDataset):
    """`game_report_moments` -- blueprint `defining_moments`, one row per clip (five per game)."""

    game_id: Optional[str] = None
    season: Optional[int] = None
    rank: Optional[int] = None
    guid: Optional[str] = None
    title: Optional[str] = None
    summary: Optional[str] = None
    category: Optional[str] = None
    event_num: Optional[int] = None
    player_id: Optional[int] = None
    play_list_url: Optional[str] = None
    large_url: Optional[str] = None
    large_hls: Optional[str] = None
    large_thumbnail: Optional[str] = None
    large_duration: Optional[int] = None
    medium_url: Optional[str] = None
    medium_hls: Optional[str] = None
    medium_thumbnail: Optional[str] = None
    medium_duration: Optional[int] = None
    small_url: Optional[str] = None
    small_hls: Optional[str] = None
    small_thumbnail: Optional[str] = None
    small_duration: Optional[int] = None


MODELS: dict[str, type[NbaStatsDataset]] = {
    "standings": Standings,
    "player_season_stats": PlayerSeasonStats,
    "team_season_stats": TeamSeasonStats,
    "lineups": Lineups,
    "rosters": Rosters,
    "coaches": Coaches,
    "draft": Draft,
    "player_game_logs": PlayerGameLogs,
    "team_game_logs": TeamGameLogs,
    "game_rosters": GameRosters,
    "officials": Officials,
    "player_boxscores": PlayerBoxscores,
    "team_boxscores": TeamBoxscores,
    "shots": Shots,
    "game_matchups": GameMatchups,
    "rolling_windows": RollingWindows,
    "metric_curves": MetricCurves,
    "team_strength": TeamStrength,
    "game_hustle": GameHustle,
    "game_rotations": GameRotations,
    "l2m": L2m,
    "referee_assignments": RefereeAssignments,
    "injury_report": InjuryReport,
    "shot_quality": ShotQuality,
    "gravity": Gravity,
    "leverage": Leverage,
    "zone_defense": ZoneDefense,
    "handle_scores": HandleScores,
    "dunk_scores": DunkScores,
    "game_report_shots": GameReportShots,
    "game_report_spotlights": GameReportSpotlights,
    "game_report_moments": GameReportMoments,
    "schedule_master": ScheduleMaster,
    "games_in_data_repo": GamesInDataRepo,
}


def polars_schema(dataset: str) -> pl.Schema:
    """The dataset's declared columns and dtypes as a polars Schema."""
    model = MODELS[dataset]
    fields: dict[str, pl.DataType] = {}
    for name, info in model.model_fields.items():
        annotation = info.annotation
        args = getattr(annotation, "__args__", None)
        base = next((a for a in args if a is not type(None)), str) if args else annotation
        fields[name] = _PL_TYPES.get(base, pl.Utf8)
    return pl.Schema(fields)


#: Dtypes losslessly readable as the declared wider type.
_WIDENABLE_INT = {pl.Int8, pl.Int16, pl.Int32, pl.UInt8, pl.UInt16, pl.UInt32}


def check_frame(dataset: str, frame: pl.DataFrame) -> list[str]:
    """Frame-level schema check. Returns problems; empty means it matches.

    Widening is tolerated (an Int32 id read back from an older asset is
    losslessly an Int64, a Float32 a Float64); narrowing and type changes are
    not.
    """
    declared = polars_schema(dataset)
    problems: list[str] = []
    for name, dtype in declared.items():
        if name not in frame.columns:
            problems.append(f"{dataset}: missing column {name!r}")
            continue
        actual = frame.schema[name]
        if actual == dtype:
            continue
        if dtype == pl.Int64 and actual in _WIDENABLE_INT:
            continue
        if dtype == pl.Float64 and actual == pl.Float32:
            continue
        if actual == pl.Null:
            # An all-null column matches any declared dtype.
            continue
        problems.append(f"{dataset}: {name!r} is {actual}, declared {dtype}")
    return problems


def check_stem(stem: str, frame: pl.DataFrame) -> list[str]:
    """Resolve the dataset behind a release write stem and check the frame.

    Write stems carry the season suffix (``standings_2025``); the registry stem
    is the prefix. A stem no dataset claims returns no problems, as does a
    registered dataset that has never published an asset to derive a schema
    from (there are none today -- ``draft``, the last one, published 2026-08-12).
    """
    from nba_data_build.reshape.datasets import DATASETS

    for spec in DATASETS:
        if stem == spec.stem or stem.startswith(f"{spec.stem}_"):
            if spec.key in MODELS:
                return check_frame(spec.key, frame)
            return []
    return []
