"""Registry tests — the 16 NBA datasets, their tags, and the NBA-specific fields."""

from __future__ import annotations

from nba_data_build.reshape import datasets
from nba_data_build.reshape.datasets import BY_KEY, DATASETS, RELEASE_TAGS


def test_exactly_thirty_two_datasets() -> None:
    # 15 through the v3 reshape spec + game_matchups (2026-09-02), minus the
    # legacy pbp + schedules reshapes retired 2026-09-30, plus metric_curves
    # (stage 18, 2026-10-01) and rolling_windows (stage 17, F3b-T2), both derived
    # from the committed shots, plus injury_report (stage 19), read from the raw
    # store's own per-date format, plus team_game_logs (stage 20, 2026-11-13), split
    # from player_game_logs: the team leaguegamelog capture, plus the six nba.com
    # Inside the Game datasets (stages 21-26, 2026-12-07), plus the three www.nba.com
    # blueprint game reports (stages 27-29, 2026-12-12), plus team_strength (stage 30), derived
    # from the committed v3 possessions + schedules, plus game_hustle (stage 31, 2026-12-24)
    # and game_rotations (stage 32, 2026-12-25), plus the two official.nba.com datasets
    # (stages 33-34, 2026-12-28).
    assert len(DATASETS) == 32
    assert "pbp" not in BY_KEY and "schedules" not in BY_KEY
    assert DATASETS[-17].key == "metric_curves" and BY_KEY["metric_curves"].level == "derived"
    assert DATASETS[-16].key == "injury_report" and BY_KEY["injury_report"].level == "derived"


def test_release_tags_are_nba_stats_and_unique() -> None:
    tags = [d.release_tag for d in DATASETS]
    assert all(t.startswith("nba_stats_") for t in tags)
    assert len(tags) == len(set(tags))
    assert RELEASE_TAGS == tuple(tags)


def test_lineups_maps_to_the_classic_tag_not_v3() -> None:
    d = BY_KEY["lineups"]
    assert d.release_tag == "nba_stats_lineups"  # NOT nba_stats_lineups_v3
    assert d.season_floor == 2008  # 2007-08, END year


def test_draft_endpoint_is_drafthistory() -> None:
    assert BY_KEY["draft"].endpoint == "drafthistory"


def test_the_floored_datasets_are_measured_absences() -> None:
    """A floor is a measured absence upstream, not a convenience.

    lineups: tracking-style lineup data begins 2007-08. game_matchups: matchup
    tracking begins 2017-18 (2016-17 holds 21 of 1,414 games, everything earlier
    is a well-formed empty envelope). injury_report: the league's report archive
    starts 2018-12-17, inside 2018-19. Inside the Game: every season before 2025-26
    answers HTTP 500 (dunk score: before 2024-25); no game before 2026-27 has a blueprint
    report. l2m: earlier reports are PDFs. referee_assignments: the feed starts 2015-12-02.
    Floors are END years.
    """
    floored = {d.key: d.season_floor for d in DATASETS if d.season_floor is not None}
    assert floored == {
        "lineups": 2008,
        "game_matchups": 2018,
        "injury_report": 2019,
        "shot_quality": 2026,
        "gravity": 2026,
        "leverage": 2026,
        "zone_defense": 2026,
        "handle_scores": 2026,
        "dunk_scores": 2025,
        "game_report_shots": 2027,
        "game_report_spotlights": 2027,
        "game_report_moments": 2027,
        "game_hustle": 2016,
        "game_rotations": 2016,
        "l2m": 2019,
        "referee_assignments": 2016,
    }


def test_nba_type_strings_describe_the_repo() -> None:
    for d in DATASETS:
        assert d.nba_type.startswith("NBA Stats ")
        assert d.nba_type.endswith("from hoopR data repository")


def test_by_key_covers_every_dataset() -> None:
    assert set(BY_KEY) == {d.key for d in DATASETS}
    assert "possessions" not in BY_KEY
    assert "leaguedash" not in BY_KEY


def test_dataset_has_season_floor_field() -> None:
    assert "season_floor" in datasets.Dataset._fields


def test_game_logs_split_player_and_team_captures(tmp_path) -> None:
    import json

    from nba_data_build.reshape.build import build_season_dataset

    def env(headers, rows):
        return {"resultSets": [{"name": "LeagueGameLog", "headers": headers, "rowSet": rows}]}

    d = tmp_path / "leaguegamelog" / "2005"
    d.mkdir(parents=True)
    team = env(["TEAM_ID", "GAME_ID", "PTS"], [[1, "0020400001", 100]])
    player = env(["PLAYER_ID", "TEAM_ID", "GAME_ID", "PTS"], [[7, 1, "0020400001", 60], [8, 1, "0020400001", 40]])
    (d / "regular-season.json").write_text(json.dumps(team))
    (d / "regular-season_p.json").write_text(json.dumps(player))

    p = build_season_dataset(tmp_path, BY_KEY["player_game_logs"], 2005)
    t = build_season_dataset(tmp_path, BY_KEY["team_game_logs"], 2005)
    assert p.height == 2 and p["player_id"].null_count() == 0
    assert p["season_type"].unique().to_list() == ["regular-season"] and "measure_type" not in p.columns
    assert t.height == 1 and "player_id" not in t.columns
