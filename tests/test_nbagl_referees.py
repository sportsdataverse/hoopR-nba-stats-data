"""``nbagl_referees_cli`` on rows of real official.nba.com days (season 2019-20)."""

from __future__ import annotations

import json

from nba_data_build import nbagl_referees_cli as cli
from nba_data_build.models import check_frame


def _game(game_id: str, day: str, fourth: str = " ") -> dict:
    row = {
        "game_id": game_id,
        "game_date": day,
        "season": "22019",
        "game_code": f"{day[6:]}{day[:2]}{day[3:5]}/SBLERI",
        "home_team_id": 1612709913,
        "home_team": "BayHawks",
        "home_team_abbr": "ERI",
        "away_team_id": 1612709905,
        "away_team": "Lakers",
        "away_team_abbr": "SBL",
    }
    officials = [("Ray Acosta", 1626300), ("Pat O'Connell", None), ("Chris Merlo", 1628162)]
    for i, (name, code) in enumerate([*officials, (fourth, None)], start=1):
        row |= {f"official{i}": name, f"official{i}_code": code, f"official{i}_JNum": "45"}
    return row


def _store(tmp_path, days):
    folder = tmp_path / cli.ASSIGNMENTS_ENDPOINT / "2020"
    folder.mkdir(parents=True)
    for day, games in days.items():
        block = {"Table": {"rows": games}}
        (folder / f"{day}.json").write_text(
            json.dumps({"nba": {"Table": {"rows": []}}, "gl": block})
        )
    return tmp_path


def test_crews_are_kept_on_the_last_listed_day_and_called_off_games_left_out(tmp_path):
    root = _store(
        tmp_path,
        {
            "2019-11-11": [_game("2021900026", "11/11/2019")],  # called off
            "2019-12-01": [_game("2021900100", "12/01/2019"), _game("2021900101", "12/01/2019")],
            "2019-12-09": [_game("2021900100", "12/09/2019")],  # postponed to here
            "2020-03-13": [_game("2021900577", "03/13/2020")],  # the season had stopped
        },
    )
    df = cli.build_season(root, 2020)
    assert check_frame("referee_assignments", df) == []
    dates = dict(df.select("game_id", "game_date").unique().iter_rows())
    assert {g: str(d) for g, d in dates.items()} == {
        "2021900101": "2019-12-01",
        "2021900100": "2019-12-09",
    }
    # three named officials: the blank fourth is dropped, the one without an id is kept
    assert df.group_by("game_id").len()["len"].to_list() == [3, 3]
    assert df.filter(official_name="Pat O'Connell")["official_id"].null_count() == 2


def test_a_season_without_games_builds_nothing(tmp_path, capsys):
    root = _store(tmp_path, {"2019-11-01": []})
    out = tmp_path / "out"
    assert cli.main(["--seasons", "2020", "--raw-root", str(root), "--out", str(out)]) == 0
    assert "no games" in capsys.readouterr().out and not out.exists()
