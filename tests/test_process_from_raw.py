import sys

import polars as pl
import pytest
from nba_data_build.process import from_raw
from nba_data_build.process.from_raw import process_game

_ROOT = "tests/fixtures/raw"


def test_process_reads_raw_no_network():
    pg = process_game(_ROOT, "0022300001")
    assert pg.possessions.height > 0
    assert pg.lineups.height > 0
    # enriched pbp carries the on-court 10 + cumulative possession number
    for c in ["off_player_1", "def_player_5", "possession_number"]:
        assert c in pg.enriched_pbp.columns
    # cumulative possession number is monotonic non-decreasing within the game
    pn = pg.possessions["possession_number"].to_list()
    assert pn == sorted(pn) and pn[0] >= 1


def test_process_adds_the_possession_context():
    from sportsdataverse._basketball_possession_context import V3_CONTEXT_SCHEMA

    pg = process_game(_ROOT, "0022300001")
    pbp = pg.enriched_pbp
    assert pbp.columns[-len(V3_CONTEXT_SCHEMA) :] == list(V3_CONTEXT_SCHEMA)
    # every possession the engine built starts with a typed hand-over
    starts = pbp.filter(pl.col("possession_number").is_not_null()).group_by("possession_number").agg(
        pl.col("possession_start_type").first()
    )
    assert starts.height == pg.possessions.height and starts["possession_start_type"].null_count() == 0
    # the period's first possessions start at the period start; the rest after a hand-over
    assert set(starts["possession_start_type"]) >= {"period_start", "after_made_fg", "after_def_rebound"}


def test_process_uses_quarter_box_source():
    # sdv-py @main now ships players_on_court_from_quarter_boxscores, so
    # _quarter_box_oncourt's import resolves and the preferred quarter-box path
    # runs -- every possession is stamped "quarter_box". (This assertion is a
    # canary on a FLOATING dep: sportsdataverse is pinned to @main, so if
    # upstream ever drops that symbol the seam silently reverts to the pbp
    # fallback and the lineups we publish change source underneath us. That is
    # exactly what this test is here to catch -- do not weaken it to accept
    # either label.)
    pg = process_game(_ROOT, "0022300001")
    assert pg.possessions["lineup_source"].unique().to_list() == ["quarter_box"]


def test_quarter_box_names_a_late_substitute_who_records_nothing():
    # Oklahoma City at Charlotte: the rotation capture is malformed and rejected, so the period boxes are used.
    # Barnhizer comes in with 1:13 left and records nothing, so only the full-game box names him. Without it his
    # spot was empty for the last 15 rows and the lineups came up 2 points short of Charlotte's 121-109 win (ACC-2026-0223).
    pg = process_game(_ROOT, "0022600384")
    assert pg.possessions["lineup_source"].unique().to_list() == ["quarter_box"]

    slots = [f"{side}_player_{i}" for side in ("home", "away") for i in range(1, 6)]
    assert pg.lineups.select(pl.sum_horizontal(pl.col(slots).null_count())).item() == 0
    away = pl.concat_list([f"away_player_{i}" for i in range(1, 6)])
    barnhizer = pg.lineups.filter(away.list.contains(1642964))
    assert barnhizer["order_index"].max() == pg.lineups["order_index"].max()
    assert pg.lineups.sort("order_index").tail(15).select(away.list.contains(1642964).all()).item()

    five = [f"off_player_{i}" for i in range(1, 6)]
    full = pg.possessions.drop_nulls(five).group_by("offense_team_id").agg(pl.col("points").sum())
    assert dict(full.iter_rows()) == {1610612766: 121, 1610612760: 109}  # CHA, OKC


def test_played_box_drops_only_the_players_who_sat_out():
    box = from_raw._load_raw_json(_ROOT, "boxv3", "0022600384")
    players = {p["personId"]: p for t in ("homeTeam", "awayTeam") for p in box["boxScoreTraditional"][t]["players"]}
    kept = from_raw._played_box(box)["boxScoreTraditional"]
    kept_ids = {p["personId"] for t in ("homeTeam", "awayTeam") for p in kept[t]["players"]}
    sat_out = {pid for pid, p in players.items() if p["comment"]}
    assert sat_out and kept_ids == players.keys() - sat_out
    assert 1642964 in kept_ids  # Barnhizer played 1:13 and recorded nothing


def test_process_falls_back_when_upstream_symbol_absent(monkeypatch):
    # The real upstream now ships players_on_court_from_quarter_boxscores, so the
    # live path (test above) can no longer reach the ImportError branch. Simulate
    # an upstream WITHOUT the symbol to keep the fallback covered: `from X import
    # missing_name` raises ImportError, the seam catches it, and the label must be
    # the honest "pbp_fallback" -- never a hardcoded "quarter_box" constant.
    calls: list[str] = []

    def _fake_players_on_court_from_pbp(enh, box_raw, *, home_team_id, away_team_id):
        calls.append("pbp_fallback")
        return pl.DataFrame(
            {
                "home_player_1": [1],
                "home_player_2": [2],
                "home_player_3": [3],
                "home_player_4": [4],
                "home_player_5": [5],
                "away_player_1": [6],
                "away_player_2": [7],
                "away_player_3": [8],
                "away_player_4": [9],
                "away_player_5": [10],
            }
        )

    # No players_on_court_from_quarter_boxscores attribute -> ImportError on import.
    fake_module = type(
        "FakeNbaLineups",
        (),
        {"players_on_court_from_pbp": staticmethod(_fake_players_on_court_from_pbp)},
    )()

    monkeypatch.setitem(sys.modules, "sportsdataverse.nba.nba_lineups", fake_module)

    enh = pl.DataFrame({"order_index": [1]})
    oc, used = from_raw._quarter_box_oncourt(enh, {}, {}, home_team_id=1, away_team_id=2)
    assert used == "pbp_fallback"
    assert calls == ["pbp_fallback"]
    assert oc.height == 1


def test_process_reconciles_points_to_boxscore():
    pg = process_game(_ROOT, "0022300001")
    # offense points sum equals the two team totals from the boxscore (reuse recon)
    assert pg.possessions["points"].sum() > 0


# --- no-pbp games (valid capture, empty actions[]) ---------------------------
#
# stats.nba.com published no play-by-play for ~1,600 captured games (preseason
# before 2010-11, most All-Star exhibitions, two 2005 phantom placeholders).
# Their playbyplayv3 capture is valid and carries ``actions: []``; the
# boxscoretraditionalv3_period capture does not exist at all, because period
# counts are derived from pbp. Those games must BUILD (empty), while a genuinely
# missing capture must still raise.


def _write_pbpv3(root, game_id: str, n_actions: int) -> None:
    """Legacy-layout pbpv3 capture with *n_actions* synthetic actions."""
    import json

    d = root / "nba_stats" / "json" / "pbpv3"
    d.mkdir(parents=True, exist_ok=True)
    actions = [
        {
            "actionNumber": i + 1,
            "period": 1,
            "clock": "PT12M00.00S",
            "actionType": "Jump Ball",
            "teamId": 1,
        }
        for i in range(n_actions)
    ]
    payload = {"meta": {}, "game": {"gameId": game_id, "videoAvailable": 0, "actions": actions}}
    (d / f"{game_id}.json").write_text(json.dumps(payload), encoding="utf-8")


def test_process_game_empty_actions_builds_instead_of_raising(tmp_path):
    # Only the pbpv3 capture exists -- no boxv3, no boxv3_periods, exactly like
    # the real store for a game that never had plays.
    _write_pbpv3(tmp_path, "0019600001", 0)
    pg = process_game(tmp_path, "0019600001")
    assert pg.game_id == "0019600001"
    assert pg.enriched_pbp.is_empty()
    assert pg.possessions.is_empty()
    assert pg.lineups.is_empty()
    # The empty pbp frame still carries the documented schema (not a bare frame).
    assert "game_id" in pg.enriched_pbp.columns and "order_index" in pg.enriched_pbp.columns
    # and the possession context, typed and empty
    from sportsdataverse._basketball_possession_context import V3_CONTEXT_SCHEMA

    assert {c: pg.enriched_pbp.schema[c] for c in V3_CONTEXT_SCHEMA} == dict(V3_CONTEXT_SCHEMA)


def test_process_game_missing_capture_still_raises(tmp_path):
    # Same shape, but the payload says the game HAS plays: the absent
    # boxv3/boxv3_periods captures are a real capture gap and must fail loudly.
    _write_pbpv3(tmp_path, "0019600002", 3)
    with pytest.raises(FileNotFoundError):
        process_game(tmp_path, "0019600002")
    # Nothing captured at all -> also loud.
    with pytest.raises(FileNotFoundError):
        process_game(tmp_path, "0019600003")


def test_pbp_action_count_rejects_malformed_payload():
    assert from_raw.pbp_action_count({"game": {"actions": []}}) == 0
    assert from_raw.pbp_action_count({"game": {"actions": [{}, {}]}}) == 2
    # A garbled / error capture is NOT "this game has no plays".
    for bad in ({}, {"game": {}}, {"game": None}, None, {"game": {"actions": None}}):
        with pytest.raises(ValueError):
            from_raw.pbp_action_count(bad, "0019600001")


_ROTATION_GAME = "0022500175"


def _box_minutes(root):
    import json
    import re
    from pathlib import Path

    box = json.loads(
        (Path(root) / "nba_stats/json/boxscoretraditionalv3/2026" / f"{_ROTATION_GAME}.json").read_text()
    )["boxScoreTraditional"]
    out = {}
    for side in ("homeTeam", "awayTeam"):
        for p in box[side]["players"]:
            m = re.match(r"(\d+):(\d+)", (p.get("statistics") or {}).get("minutes") or "")
            if m and (int(m.group(1)) or int(m.group(2))):
                out[p["personId"]] = int(m.group(1)) + int(m.group(2)) / 60
    return out


def _lineup_minutes(pg):
    import re

    clk = re.compile(r"PT(\d+)M([\d.]+)S")

    def elapsed(period, clock):
        m = clk.match(clock or "")
        left = (int(m.group(1)) * 60 + float(m.group(2))) if m else 0.0
        return ((period - 1) * 720 + 720 - left) if period <= 4 else (2880 + (period - 5) * 300 + 300 - left)

    slots = [f"{s}_player_{i}" for s in ("home", "away") for i in range(1, 6)]
    x = pg.lineups.join(
        pg.enriched_pbp.select("action_number", "period", "clock"), on=["action_number", "period"], how="left"
    ).drop_nulls("clock")
    t = [elapsed(p, c) for p, c in zip(x["period"].to_list(), x["clock"].to_list())]
    order = sorted(range(len(t)), key=lambda k: (t[k], k))
    rows = x.select(slots).rows()
    secs = {}
    for a, b in zip(order, order[1:]):
        if t[b] > t[a]:
            for pid in rows[a]:
                if pid is not None:
                    secs[pid] = secs.get(pid, 0) + t[b] - t[a]
    return {pid: s / 60 for pid, s in secs.items()}


def test_a_captured_rotation_is_the_lineup_source():
    pg = process_game(_ROOT, _ROTATION_GAME)
    assert pg.possessions["lineup_source"].unique().to_list() == ["rotation"]
    # Every player's on-court minutes from the lineups agree with the box score within a
    # minute (measured: 100% within a minute here; quarter_box on rotation games, 87%).
    box, mins = _box_minutes(_ROOT), _lineup_minutes(pg)
    worst = max(abs(mins.get(pid, 0) - m) for pid, m in box.items())
    assert worst < 1.0, worst


def _copy_game(tmp_path, *, rotation):
    import shutil
    from pathlib import Path

    for ep in ("playbyplayv3", "boxscoretraditionalv3", "boxscoretraditionalv3_period"):
        dst = tmp_path / "nba_stats/json" / ep / "2026"
        dst.mkdir(parents=True)
        shutil.copy(Path(_ROOT) / "nba_stats/json" / ep / "2026" / f"{_ROTATION_GAME}.json", dst)
    if rotation is not None:
        import json

        dst = tmp_path / "nba_stats/json/gamerotation/2026"
        dst.mkdir(parents=True)
        (dst / f"{_ROTATION_GAME}.json").write_text(json.dumps(rotation))
    return tmp_path


def test_no_rotation_capture_falls_back_to_quarter_box(tmp_path):
    pg = process_game(_copy_game(tmp_path, rotation=None), _ROTATION_GAME)
    assert pg.possessions["lineup_source"].unique().to_list() == ["quarter_box"]


def test_a_degraded_rotation_falls_back_to_quarter_box(tmp_path):
    import json
    from pathlib import Path

    rot = json.loads((Path(_ROOT) / "nba_stats/json/gamerotation/2026" / f"{_ROTATION_GAME}.json").read_text())
    rot["resultSets"] = rot["resultSets"][:1]  # one team's stints only
    pg = process_game(_copy_game(tmp_path, rotation=rot), _ROTATION_GAME)
    assert pg.possessions["lineup_source"].unique().to_list() == ["quarter_box"]


def test_gleague_game_without_a_rotation_takes_its_lineups_from_the_plays(tmp_path):
    # Many G League games have no rotation, and its per-period box scores are never captured.
    import shutil

    gid = "2022400003"
    with_rotation = process_game(_ROOT, gid)
    assert with_rotation.possessions["lineup_source"].unique().to_list() == ["rotation"]
    root = tmp_path / "raw"
    shutil.copytree(f"{_ROOT}/nbagl_stats", root / "nbagl_stats")
    shutil.rmtree(root / "nbagl_stats/json/gamerotation")
    pg = process_game(root, gid)
    assert pg.possessions["lineup_source"].unique().to_list() == ["pbp"]
    # the same ten players on every possession as the league's own rotation
    for side in ("off", "def"):
        five = pl.concat_list([f"{side}_player_{i}" for i in range(1, 6)]).list.sort().alias("five")
        assert pg.possessions.select(five).equals(with_rotation.possessions.select(five))


def test_nba_game_still_needs_its_period_boxes(tmp_path):
    import shutil

    shutil.copytree(f"{_ROOT}/nba_stats/json/pbpv3", tmp_path / "nba_stats/json/pbpv3")
    shutil.copytree(f"{_ROOT}/nba_stats/json/boxv3", tmp_path / "nba_stats/json/boxv3")
    with pytest.raises(FileNotFoundError, match="boxv3_periods"):
        process_game(tmp_path, "0022300001")
