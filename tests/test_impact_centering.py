"""Centering the published ratings, on the published 1998 and 1999 season files."""

from pathlib import Path

import polars as pl
import pytest
from nba_model_publish import centering as ct
from nba_model_publish import impact_ranks as ir

FIXTURES = Path(__file__).parent / "fixtures" / "boban_repair"
BOTH = ("rapm", "adj_rapm", "spm")  # rated in the regular season and in the playoffs
REGULAR_ONLY = ("box_prior", "reml_rapm")
RATED = (*BOTH, *REGULAR_ONLY)


def _published(season: int) -> pl.DataFrame:
    """A season file as the build leaves it: the published rows, ranked on today's minimums."""
    return ir.impact_context(pl.read_parquet(FIXTURES / f"impact_{season}.parquet"))


@pytest.fixture(params=[1998, 1999])
def built(request):
    return _published(request.param)


def _average(frame: pl.DataFrame, col: str, weight: str, kind: str) -> float:
    rows = frame.filter(
        (pl.col("season_type") == kind) & pl.col(col).is_finite() & (pl.col(weight) > 0)
    )
    return float((rows[col] * rows[weight]).sum() / rows[weight].sum())


def test_the_published_file_is_not_centered_and_the_centered_one_is(built):
    assert not ct.is_centered(built)
    assert _average(built, "o_rapm", "off_poss", "Regular Season") > 0.2
    centered, _ = ct.center(built)
    assert ct.is_centered(centered)


def test_every_league_average_is_zero_afterwards_on_each_season_type_by_itself(built):
    centered, by = ct.center(built)
    assert set(by["rating"]) == set(RATED)
    assert by.height == 2 * len(BOTH) + len(REGULAR_ONLY)  # the playoffs have their own
    assert set(by.filter(pl.col("rating").is_in(REGULAR_ONLY))["season_type"]) == {"Regular Season"}
    for rating in RATED:
        o, d, total = ct.RATINGS[rating]
        for kind in ("Regular Season", "Playoffs") if rating in BOTH else ("Regular Season",):
            assert abs(_average(centered, o, "off_poss", kind)) < 1e-12, (rating, kind)
            assert abs(_average(centered, d, "def_poss", kind)) < 1e-12, (rating, kind)
            one = by.filter((pl.col("rating") == rating) & (pl.col("season_type") == kind)).row(
                0, named=True
            )
            assert one["o_shift"] == pytest.approx(_average(built, o, "off_poss", kind), abs=1e-12)
            assert one["d_shift"] == pytest.approx(_average(built, d, "def_poss", kind), abs=1e-12)
            assert one["shift"] == one["o_shift"] + one["d_shift"]
        assert (centered[total] - (centered[o] + centered[d])).abs().max() == 0.0
        assert centered[o].is_finite().sum() == built[o].is_finite().sum() > 0
    # The playoffs are not the regular season's average: centering them on it would leave this much.
    shift = {
        r["season_type"]: r["o_shift"]
        for r in by.filter(pl.col("rating") == "rapm").iter_rows(named=True)
    }
    assert abs(shift["Playoffs"] - shift["Regular Season"]) > 0.01


def test_only_the_rating_columns_change_and_war_stays(built):
    centered, _ = ct.center(built)
    assert centered.schema == built.schema
    assert centered.select("player_id", "season_type").equals(
        built.select("player_id", "season_type")
    )
    changed = [c for c in built.columns if not centered[c].equals(built[c])]
    assert set(changed) == {c for r in RATED for c in ct.RATINGS[r]}
    assert centered["war"].equals(built["war"])
    for c in ct.COLUMNS:  # a player with no rating gets none
        assert centered[c].is_null().equals(built[c].is_null()), c


def test_ranks_and_percentiles_are_the_same_before_and_after(built):
    centered, _ = ct.center(built)
    again = ir.impact_context(centered)
    ranked = [c for c in built.columns if c.endswith(("_rank", "_pct", "_n"))]
    assert ranked
    for c in ranked:
        assert again[c].equals(built[c]), c


def test_the_shift_gives_the_built_value_back(built):
    centered, by = ct.center(built)

    def load(season: int) -> pl.DataFrame:
        assert season == built["season"][0]
        return by

    back = ct.as_built(centered, load)
    assert back.schema == built.schema
    for c in built.columns:
        if c in ct.COLUMNS:
            assert (back[c] - built[c]).abs().max() in (None, pytest.approx(0.0, abs=1e-12)), c
        else:
            assert back[c].equals(built[c]), c


def test_a_file_that_was_never_centered_is_read_as_it_is(built):
    def load(season: int) -> pl.DataFrame:
        raise AssertionError("an uncentered file needs no shifts")

    assert ct.as_built(built, load) is built


def test_a_centered_file_without_its_shifts_cannot_be_read(built):
    centered, by = ct.center(built)

    def missing(season: int) -> pl.DataFrame:
        raise FileNotFoundError(f"nba_player_impact_shifts_{season}")

    with pytest.raises(FileNotFoundError):
        ct.as_built(centered, missing)
    with pytest.raises(ValueError, match="no rapm shift"):
        ct.as_built(centered, lambda season: by.filter(pl.col("rating") != "rapm"))
    with pytest.raises(ValueError, match=r"no rapm shift for \[\(\d+, 'Playoffs'\)\]"):
        ct.as_built(centered, lambda season: by.filter(pl.col("season_type") != "Playoffs"))


def test_seasons_are_centered_one_by_one():
    both = pl.concat([_published(1998), _published(1999)], how="vertical")
    centered, by = ct.center(both)
    for season in (1998, 1999):
        one, its = ct.center(_published(season))
        assert centered.filter(pl.col("season") == season).equals(one)
        assert by.filter(pl.col("season") == season).equals(its)
    with pytest.raises(ValueError, match="one season"):
        ct.as_built(centered, lambda season: by)
    half = pl.concat([centered.filter(pl.col("season") == 1998), _published(1999)], how="vertical")
    with pytest.raises(ValueError, match="some seasons"):
        ct.is_centered(half)


def test_the_carried_prior_is_the_same_from_a_centered_file(built):
    """What next season's adjusted RAPM takes from this file does not move with the centering."""
    from nba_model_publish import builders

    centered, by = ct.center(built)
    read = ct.as_built(centered, lambda season: by)
    for got, want in zip(
        builders.carry_forward(read.select(builders._CARRY_COLS)),
        builders.carry_forward(built.select(builders._CARRY_COLS)),
        strict=True,
    ):
        assert got.select("player_id").equals(want.select("player_id"))
        for c in got.columns:
            if got.schema[c].is_float():
                assert (got[c] - want[c]).abs().max() < 1e-12, c
    # Without the shift the prior would move by the league average.
    raw = builders.carry_forward(centered.select(builders._CARRY_COLS))[0]
    want = builders.carry_forward(built.select(builders._CARRY_COLS))[0]
    assert (raw["ospm"] - want["ospm"]).abs().max() > 0.05


# --- every reader of a written season file takes the values as built ----------------------------

REPLAY = Path(__file__).parent / "fixtures" / "impact_replay" / "nba_player_impact_2025.parquet"
GAMES = Path(__file__).parent / "fixtures" / "team_strength"


def _write(folder: Path, frame: pl.DataFrame, *, with_shifts: bool = True) -> Path:
    """One season centered and written as the build writes it; returns the season file."""
    (season,) = frame["season"].unique().to_list()
    centered, moved = ct.center(frame)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"nba_player_impact_{season}.parquet"
    centered.write_parquet(path)
    if with_shifts:
        moved.write_parquet(folder / f"{ct.SHIFTS_STEM}_{season}.parquet")
    return path


def _same(got: pl.DataFrame, want: pl.DataFrame) -> None:
    assert got.columns == want.columns and got.height == want.height
    for col in want.columns:
        if col in ct.COLUMNS:
            gap = (got[col] - want[col]).abs().max()
            assert gap is None or gap < 1e-12, col
            assert got[col].is_null().equals(want[col].is_null()), col
        else:
            assert got[col].equals(want[col]), col


def test_the_gates_measure_a_centered_folder_as_it_was_built(tmp_path):
    from nba_model_publish import gates

    want = {s: _published(s) for s in (1998, 1999)}
    for frame in want.values():
        _write(tmp_path, frame)
    got = gates.load_frames_from_dir(tmp_path, [1998, 1999])
    for season in want:
        _same(got[season], want[season])
    (tmp_path / f"{ct.SHIFTS_STEM}_1999.parquet").unlink()
    with pytest.raises(FileNotFoundError, match="shifts_1999"):
        gates.load_frames_from_dir(tmp_path, [1998, 1999])


def test_best_stretches_checks_its_windows_against_rapm_as_built(tmp_path):
    from nba_model_publish import best_stretches as bs

    want = pl.concat(_published(s) for s in (1998, 1999)).filter(
        pl.col("season_type") == "Regular Season"
    )
    files = [_write(tmp_path, _published(s)) for s in (1998, 1999)]
    names, impact = bs.published_rapm(files, ct.shifts_in(tmp_path))
    assert impact.columns == ["season", "player_id", "rapm"]
    assert impact.select("season", "player_id").equals(
        want.select(pl.col("season", "player_id").cast(pl.Int64))
    )
    assert (impact["rapm"] - want["rapm"]).abs().max() < 1e-12
    # Read without the shifts, every player would be off by the season's league average.
    raw = pl.concat(pl.read_parquet(f) for f in files).filter(
        pl.col("season_type") == "Regular Season"
    )
    assert (raw["rapm"] - want["rapm"]).abs().min() > 0.2
    assert names.height == want["player_id"].n_unique()


def test_college_to_pro_reads_careers_from_the_ratings_as_built(tmp_path, monkeypatch):
    from nba_model_publish import college_to_pro as cp

    fixture = Path(__file__).parent / "fixtures" / "college_to_pro"
    want = {s: _published(s) for s in (1998, 1999)}
    folder = tmp_path / "nba_player_impact"
    for frame in want.values():
        _write(folder, frame)

    def fetch(repo, tag, names, dest):
        if tag == "nba_player_impact":
            names = [n for n in names if (folder / n).is_file() or ct.SHIFTS_STEM in n]
            return [folder / n for n in names]
        return [fixture / f"{next(k for k, v in cp.INPUTS.items() if v[0] == tag)}.parquet"]

    monkeypatch.setattr(cp, "fetch", fetch)
    got = cp.load(tmp_path, "offline", 1999)["impact"]
    _same(got, pl.concat(want.values(), how="diagonal_relaxed"))


def test_the_coverage_guard_compares_the_fit_with_the_ratings_as_built():
    from nba_model_publish import alignment as A
    from sportsdataverse.nba.nba_player_factor_rapm import nba_factor_rapm_rows

    rows = nba_factor_rapm_rows(
        pl.read_parquet(GAMES / "possessions/parquet/nba_possessions_2025.parquet"),
        pl.read_parquet(GAMES / "schedules/parquet/nba_schedule_2025.parquet"),
        "regular-season",
    )
    published = pl.read_parquet(REPLAY)
    centered, moved = ct.center(published)
    want, got = A.compare(rows, published), A.compare(rows, centered, moved)
    assert want.keys() == got.keys()
    for key, value in want.items():
        if isinstance(value, (float, list, dict)):  # a shift added back can differ in the last bit
            assert got[key] == pytest.approx(value, abs=1e-9), key
        else:
            assert got[key] == value, key
    # Against the centered column itself every player's gap would grow by the league average.
    with pytest.raises(ValueError, match="its shifts file was not given"):
        A.compare(rows, centered)


def test_the_card_entry_of_a_centered_season_needs_its_shifts_file(tmp_path):
    from nba_model_publish import alignment as A

    p = (GAMES / "possessions/parquet/nba_possessions_2025.parquet").read_bytes()
    s = (GAMES / "schedules/parquet/nba_schedule_2025.parquet").read_bytes()
    impact = _write(tmp_path, pl.read_parquet(REPLAY)).read_bytes()
    shifts = (tmp_path / f"{ct.SHIFTS_STEM}_2025.parquet").read_bytes()
    kw = {"revision": "test", "lineup_source": "auto"}
    with pytest.raises(ValueError, match="its shifts file was not given"):
        A.manifest(2025, p, s, impact, **kw)
    # With it the season is compared as built: the 120 captured games are then the only mismatch,
    # the same one the published file itself gives.
    with pytest.raises(ValueError, match="release RAPM mismatch") as centered:
        A.manifest(2025, p, s, impact, shifts=shifts, **kw)
    with pytest.raises(ValueError, match="release RAPM mismatch") as published:
        A.manifest(2025, p, s, REPLAY.read_bytes(), **kw)
    assert str(centered.value)[:120] == str(published.value)[:120]
    other = ct.center(_published(1999))[1]
    other.write_parquet(tmp_path / "other.parquet")
    with pytest.raises(ValueError, match="wrong end year for 2025"):
        A.manifest(2025, p, s, impact, shifts=(tmp_path / "other.parquet").read_bytes(), **kw)


def test_the_release_guard_refuses_a_centered_season_whose_shifts_did_not_upload(
    tmp_path, monkeypatch
):
    import hashlib
    import json

    from nba_model_publish import release_guard as G

    p = GAMES / "possessions/parquet/nba_possessions_2025.parquet"
    s = GAMES / "schedules/parquet/nba_schedule_2025.parquet"
    impact = _write(tmp_path, pl.read_parquet(REPLAY))
    shifts = tmp_path / f"{ct.SHIFTS_STEM}_2025.parquet"
    digest = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in (p, s, impact, shifts)}
    (tmp_path / G.CARD_NAME).write_text(
        json.dumps({"seasons": [{"season": 2025, "alignment": {"sha256": digest}}]})
    )
    (tmp_path / G.SPM_SIDECAR_NAME).write_text("{}")
    remote = {
        "nba_stats_possessions": {p.name: "sha256:" + digest[p.name]},
        "nba_stats_schedules": {s.name: "sha256:" + digest[s.name]},
        "nba_player_impact": {},
    }
    monkeypatch.setattr(G, "_release_digests", lambda tag, repo, run: remote[tag].copy())
    guard = G.ReleaseGuard("offline", "nba_player_impact")
    guard.check(tmp_path, [2025], phase="data")
    remote["nba_player_impact"][impact.name] = "sha256:" + digest[impact.name]
    with pytest.raises(ValueError, match="sidecars: nba_player_impact_shifts_2025.parquet"):
        guard.check(tmp_path, [2025], phase="sidecars")
    remote["nba_player_impact"][shifts.name] = "sha256:" + digest[shifts.name]
    guard.check(tmp_path, [2025], phase="sidecars")


def test_the_old_column_append_refuses_a_centered_season(tmp_path, monkeypatch):
    import io
    import sys
    import types

    from nba_model_publish.cli import main

    published = _published(1999)
    centered = _write(tmp_path / "release", published)
    published.write_parquet(tmp_path / "nba_player_impact_1999.parquet")

    class Response:
        status_code = 200
        content = centered.read_bytes()

        def raise_for_status(self):
            return None

    assert pl.read_parquet(io.BytesIO(Response.content)).height == published.height
    stub = types.ModuleType("requests")
    stub.get = lambda url, **kw: Response()
    monkeypatch.setitem(sys.modules, "requests", stub)
    args = [
        "d38-append",
        "--seasons",
        "1999",
        "--built",
        str(tmp_path),
        "--out",
        str(tmp_path / "o"),
    ]
    with pytest.raises(SystemExit, match="season 1999 is centered"):
        main([*args, "--tag", "some_test_tag"])


def test_published_history_takes_centered_seasons_as_built(monkeypatch):
    """A one-season build is seeded from the release: its prior must not move with the centering."""
    import nba_model_publish.builders as B

    want = {s: _published(s) for s in (1998, 1999)}
    release = {}
    for season, frame in want.items():
        centered, moved = ct.center(frame)
        release[f"nba_player_impact_{season}"] = centered
        release[f"{ct.SHIFTS_STEM}_{season}"] = moved
    monkeypatch.setattr(B, "FIRST_SEASON", 1998)
    got = B.published_history(2000, repo="o/r", tag="t", read=lambda repo, tag, name: release[name])
    assert list(got) == [1998, 1999]
    for season, frame in want.items():
        _same(got[season], frame.select(B._HISTORY_COLS))
        assert B.carry_forward(got[season])[0].equals(
            B.carry_forward(frame.select(B._HISTORY_COLS))[0]
        ) or (
            (B.carry_forward(got[season])[0]["spm"] - B.carry_forward(frame)[0]["spm"]).abs().max()
            < 1e-12
        )
    del release[f"{ct.SHIFTS_STEM}_1999"]
    with pytest.raises(KeyError, match="shifts_1999"):
        B.published_history(2000, repo="o/r", tag="t", read=lambda repo, tag, name: release[name])
