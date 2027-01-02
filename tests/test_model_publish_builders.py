"""Hermetic tests for nba_model_publish.builders.build_nba_player_impact.

Every sportsdataverse model function is stubbed at the builders-module seam,
so these tests exercise the ORCHESTRATION contract (join discipline, prior
threading, season ordering, schema stability, card sidecar) with zero network
and zero model compute. The models' own correctness is validated in sdv-py.
"""

from __future__ import annotations

import json

import nba_model_publish.builders as B
import polars as pl
import pytest
from nba_model_publish.prior_informed import D38_COLUMNS
from sportsdataverse._common.league_context import LEAGUE_AVERAGES_SCHEMA
from sportsdataverse.nba.nba_player_impact import IMPACT_RANKED


class _Coef:
    """Stands in for ``SpmCoefficients`` — the stub must honour the interface the
    builder reads off it (the SPM coefficient sidecar reads feature_names/coefs)."""

    feature_names = ["pts", "ast"]
    o_coef = [0.10, 0.05]
    d_coef = [-0.02, 0.01]
    o_intercept = -2.0
    d_intercept = 0.5


def _poss(season: int) -> pl.DataFrame:
    """Minimal possession stint frame (only height matters to the stubs)."""
    return pl.DataFrame({"game_id": [f"00{season}"], "points": pl.Series([2], dtype=pl.Int64)})


def _rapm(players: list[int]) -> pl.DataFrame:
    n = len(players)
    return pl.DataFrame(
        {
            "player_id": pl.Series(players, dtype=pl.Int64),
            "o_rapm": [1.0] * n,
            "d_rapm": [0.5] * n,
            "rapm": [1.5] * n,
            "off_poss": pl.Series([100] * n, dtype=pl.Int64),
            "def_poss": pl.Series([100] * n, dtype=pl.Int64),
        }
    )


def _spm(players: list[int]) -> pl.DataFrame:
    n = len(players)
    return pl.DataFrame(
        {
            "player_id": pl.Series(players, dtype=pl.Int64),
            "ospm": [2.0] * n,
            "dspm": [1.0] * n,
            "spm": [3.0] * n,
            "min": [500.0] * n,
            "gp": pl.Series([50] * n, dtype=pl.Int64),
        }
    )


def _bpm(players: list[int]) -> pl.DataFrame:
    n = len(players)
    return pl.DataFrame(
        {
            "player_id": pl.Series(players, dtype=pl.Int64),
            "obpm": [1.0] * n,
            "dbpm": [0.0] * n,
            "bpm": [1.0] * n,
            "min": [500.0] * n,
            "gp": pl.Series([50] * n, dtype=pl.Int64),
        }
    )


def _adj(players: list[int]) -> pl.DataFrame:
    n = len(players)
    return pl.DataFrame(
        {
            "player_id": pl.Series(players, dtype=pl.Int64),
            "o_adj_rapm": [1.1] * n,
            "d_adj_rapm": [0.4] * n,
            "adj_rapm": [1.5] * n,
            "off_poss": pl.Series([100] * n, dtype=pl.Int64),
            "def_poss": pl.Series([100] * n, dtype=pl.Int64),
        }
    )


@pytest.fixture()
def stubbed(monkeypatch):
    """Stub the full model seam; record adj-RAPM priors + compile order."""
    players = [1, 2, 3]
    seen: dict = {"priors": [], "compile_order": [], "darko_panels": []}

    monkeypatch.setattr(
        B,
        "compile_nba_season",
        lambda season, **kw: (seen["compile_order"].append(season), _poss(season))[1],
    )
    monkeypatch.setattr(B, "nba_rapm", lambda poss, **kw: _rapm(players))
    monkeypatch.setattr(
        B,
        "nba_box_logs",
        lambda s, **kw: {
            "player": pl.DataFrame({"player_id": players}),
            "team": pl.DataFrame(
                {
                    "team_id": pl.Series([10, 11, 12], dtype=pl.Int64),
                    "plus_minus": [5, -3, 8],
                }
            ),
        },
    )
    monkeypatch.setattr(
        B,
        "box_features",
        lambda p, t, **kw: pl.DataFrame(
            {"player_id": players, "pts": [20.0] * len(players), "ast": [4.0] * len(players)}
        ),
    )
    monkeypatch.setattr(B, "train_spm", lambda bf, target, **kw: _Coef())
    monkeypatch.setattr(B, "nba_spm", lambda bf, coef, **kw: _spm(players))
    monkeypatch.setattr(
        B, "nba_player_positions", lambda s, **kw: pl.DataFrame({"player_id": players})
    )
    monkeypatch.setattr(B, "nba_bpm", lambda pl_, tl, pos, **kw: _bpm(players))
    monkeypatch.setattr(
        B,
        "nba_adj_rapm",
        lambda poss, prior, **kw: (seen["priors"].append(prior), _adj(players))[1],
    )
    monkeypatch.setattr(B, "calibrate_pts_per_win", lambda ts: 30.0)
    monkeypatch.setattr(
        B,
        "nba_war",
        lambda ratings, poss, **kw: pl.DataFrame(
            {
                "player_id": pl.Series(players, dtype=pl.Int64),
                "war": [2.0] * len(players),
            }
        ),
    )
    monkeypatch.setattr(
        B,
        "nba_player_ages",
        lambda s, **kw: pl.DataFrame(
            {
                "player_id": pl.Series(players, dtype=pl.Int64),
                "age": [25.0] * len(players),
            }
        ),
    )

    def fake_darko(panel, ages, **kw):
        seen["darko_panels"].append(panel)
        last = int(panel["season"].max())
        return pl.DataFrame(
            {
                "player_id": pl.Series(players, dtype=pl.Int64),
                "last_season": pl.Series([last] * len(players), dtype=pl.Int64),
                "forecast_season": pl.Series([last + 1] * len(players), dtype=pl.Int64),
                "filtered_skill": [1.0] * len(players),
                "projected_rating": [1.2] * len(players),
                "projected_sd": [0.3] * len(players),
            }
        )

    monkeypatch.setattr(B, "nba_darko", fake_darko)
    # No box prior models: the BB-D38 columns stay null (tests/test_prior_informed.py covers them).
    monkeypatch.setattr(B, "load_box_prior_models", lambda *a, **kw: {})
    return seen


EXPECTED_COLS = {
    "player_id",
    # Human-readable identity: without these the published table is a wall of
    # player_ids and every consumer has to rebuild the same crosswalk.
    "player_name",
    "team_id",
    "team_abbreviation",
    "team_name",
    "teams",
    "season",
    "season_type",
    "o_rapm",
    "d_rapm",
    "rapm",
    "off_poss",
    "def_poss",
    "o_adj_rapm",
    "d_adj_rapm",
    "adj_rapm",
    "ospm",
    "dspm",
    "spm",
    "min",
    "gp",
    "obpm",
    "dbpm",
    "bpm",
    "war",
    "boban_filtered_skill",
    "boban_projected_rating",
    "boban_projected_sd",
} | {f"{m}_{suffix}" for m in IMPACT_RANKED for suffix in ("n", "rank", "pct")} | set(D38_COLUMNS)


def test_impact_schema_and_outputs(stubbed, tmp_path):
    # RS-only: this test is about join/ordering/schema discipline, not the
    # season_type dimension (covered separately below).
    results = B.build_nba_player_impact([2024, 2023], tmp_path, season_types=["Regular Season"])

    # earliest -> latest regardless of input order. ``seasons`` is now the
    # END year on input too, so compile_nba_season (and the output "season")
    # receive the input values themselves, unchanged.
    assert stubbed["compile_order"] == [2023, 2024]
    # output "season" == input "season" (both END-year, 2023-24 / 2024-25);
    # the internal loop/join domain stays start-year (asserted elsewhere).
    assert [r["season"] for r in results] == [2023, 2024]

    for r in results:
        df = pl.read_parquet(r["path"])
        assert set(df.columns) == EXPECTED_COLS
        assert df.height == 3 == r["rows"]
        assert df.schema["player_id"] == pl.Int64
        assert df.schema["season"] == pl.Int64
        assert df["season"].unique().to_list() == [r["season"]]


def test_prior_threads_forward(stubbed, tmp_path):
    # RS-only: isolates the prior-chaining behavior from the season_type dimension.
    B.build_nba_player_impact([2023, 2024], tmp_path, season_types=["Regular Season"])
    # first season: empty prior; second: previous season's SPM via from_spm
    assert stubbed["priors"][0] == {}
    assert stubbed["priors"][1] == {1: (2.0, 1.0), 2: (2.0, 1.0), 3: (2.0, 1.0)}


def test_darko_null_until_two_seasons(stubbed, tmp_path):
    # Unpinned (both season_types, the default): nothing else asserts
    # darko-null-until-two-seasons under the default configuration, so this
    # coverage would be lost if pinned to Regular-Season-only.
    results = B.build_nba_player_impact([2023, 2024], tmp_path)
    first = pl.read_parquet(results[0]["path"])
    second = pl.read_parquet(results[1]["path"])
    assert first["boban_projected_rating"].null_count() == first.height
    assert second["boban_projected_rating"].null_count() == 0
    # the darko panel spans both seasons by the second iteration
    assert stubbed["darko_panels"][0]["season"].n_unique() == 2


def test_a_season_seeded_from_published_files_equals_the_full_build(stubbed, tmp_path):
    """The nightly builds one season: the earlier ones' files must stand in for building them."""
    chain = B.build_nba_player_impact([2022, 2023, 2024], tmp_path / "chain")
    past = {r["season"]: pl.read_parquet(r["path"]) for r in chain[:2]}
    want = {"prior": stubbed["priors"][-2:], "panel": stubbed["darko_panels"][-1]}
    stubbed["compile_order"].clear()

    seeded = B.build_nba_player_impact([2024], tmp_path / "seeded", history=past)

    assert [r["season"] for r in seeded] == [2024]
    assert set(stubbed["compile_order"]) == {2024}  # the history is read, not rebuilt
    assert stubbed["priors"][-2:] == want["prior"]
    assert stubbed["priors"][-2] != {}
    assert stubbed["darko_panels"][-1].equals(want["panel"])
    assert pl.read_parquet(seeded[0]["path"]).equals(pl.read_parquet(chain[2]["path"]))


def test_history_must_reach_the_first_season_built(stubbed, tmp_path):
    past = pl.read_parquet(B.build_nba_player_impact([2022], tmp_path)[0]["path"])
    with pytest.raises(ValueError, match="history ends in 2022, the build starts in 2024"):
        B.build_nba_player_impact([2024], tmp_path, history={2022: past})


def test_carry_forward_weights_the_playoffs_by_minutes_and_possessions():
    """One player with a playoff row, one without, and one with possessions but no box line."""
    rs, po = "Regular Season", "Playoffs"
    rows = [
        (1, rs, 2.0, 300, 300, 3.0, 1.0, 4.0, 900.0),
        (1, po, 6.0, 100, 100, 7.0, 5.0, 12.0, 300.0),
        (2, rs, -1.0, 50, 50, 0.5, 0.5, 1.0, 100.0),
        (3, rs, 0.5, 10, 10, None, None, None, None),
    ]
    spm, panel = B.carry_forward(pl.DataFrame(rows, schema=B._CARRY_COLS, orient="row"))
    assert spm.rows() == [(1, 4.0, 2.0, 6.0, 1200.0), (2, 0.5, 0.5, 1.0, 100.0)]
    assert panel.rows() == [(1, 3.0, 800), (2, -1.0, 100), (3, 0.5, 20)]


def test_published_history_reads_every_earlier_season_and_a_gap_raises():
    cols = {c: [1] for c in [*B._CARRY_COLS, "war"]}
    asked = []

    def read(repo, tag, name):
        asked.append((repo, tag, name))
        return pl.DataFrame(cols)

    got = B.published_history(2000, repo="o/r", tag="t", read=read)
    assert asked == [("o/r", "t", f"nba_player_impact_{s}") for s in (1997, 1998, 1999)]
    assert list(got) == [1997, 1998, 1999]
    assert got[1997].columns == B._CARRY_COLS

    def gap(repo, tag, name):
        raise OSError(name)

    with pytest.raises(OSError, match="nba_player_impact_1997"):
        B.published_history(2000, repo="o/r", tag="t", read=gap)


def test_model_card_written(stubbed, tmp_path):
    B.build_nba_player_impact([2023], tmp_path, season_types=["Regular Season"])
    card = json.loads((tmp_path / "nba_player_impact_card.json").read_text())
    assert card["dataset"] == "nba_player_impact"
    # card season is the output (end-year) season, which now equals the input.
    assert card["seasons"] == [{"season": 2023, "rows": 3}]
    assert "stats.nba.com" in card["source"]


def test_model_card_documents_grain_and_playin_exclusion(tmp_path, stubbed):
    B.build_nba_player_impact([2024], tmp_path)
    card = json.loads((tmp_path / "nba_player_impact_card.json").read_text())
    assert card["grain"] == ["player_id", "season", "season_type"]
    assert card["season_types"] == ["Regular Season", "Playoffs"]
    # the play-in exclusion must be explicit, not silent
    assert "PlayIn" in card["excluded"]
    assert "playoffs" in card["models"]["spm"].lower()


def test_empty_season_skipped_and_breaks_prior_chain(stubbed, monkeypatch, tmp_path):
    empty = pl.DataFrame({"game_id": [], "points": []})
    real_compile = B.compile_nba_season
    # compile_nba_season receives the (end-year) input value directly; the
    # gap season's end-year is 2024, so gate on that.
    monkeypatch.setattr(
        B,
        "compile_nba_season",
        lambda season, **kw: empty if season == 2024 else real_compile(season, **kw),
    )
    results = B.build_nba_player_impact(
        [2023, 2024, 2025], tmp_path, season_types=["Regular Season"]
    )
    # built (end-year, input) seasons 2023, 2025 -- 2024 is the gap
    assert [r["season"] for r in results] == [2023, 2025]
    # the 2023 gap resets the prior: 2024 gets an empty prior again
    assert stubbed["priors"] == [{}, {}]


def test_empty_regular_season_skips_season_even_when_playoffs_have_data(
    stubbed, monkeypatch, tmp_path
):
    """Reproduces a real bug: an empty RS pass used to `continue` the INNER
    season-type loop, falling through to the Playoffs pass with coef still
    None and hitting `AssertionError: playoff pass requires the
    regular-season coef` -- killing the entire multi-season run. With
    seasons [2022, 2023(RS empty), 2024], 2024 never built and the model
    card was never written. The fix must skip the whole 2023 season instead
    and let 2024 build normally.

    The stub returns empty ONLY for 2023's Regular Season pass; 2023's
    Playoffs pass gets normal (non-empty) possessions. RS-empty-but-PO-has-
    rows is the only shape that reaches the unset `coef` at all -- if both
    passes were empty, the Playoffs pass would short-circuit on its own
    `poss.height == 0` check and `continue` before ever touching `coef`,
    which would let this test pass whether or not the `break` fix (vs. the
    buggy `continue`) is present.
    """
    empty = pl.DataFrame({"game_id": [], "points": []})
    real_compile = B.compile_nba_season

    # compile_nba_season receives the (end-year) input value directly -- gate
    # on 2024, the end-year of the gap season.
    def fake_compile(season, **kw):
        if season == 2024 and kw.get("season_type") == "Regular Season":
            return empty
        return real_compile(season, **kw)

    monkeypatch.setattr(B, "compile_nba_season", fake_compile)
    results = B.build_nba_player_impact([2023, 2024, 2025], tmp_path)
    # built (end-year, input) seasons 2023, 2025 -- 2024 is the gap
    assert [r["season"] for r in results] == [2023, 2025]
    assert (tmp_path / "nba_player_impact_2025.parquet").exists()
    card = json.loads((tmp_path / "nba_player_impact_card.json").read_text())
    assert [s["season"] for s in card["seasons"]] == [2023, 2025]


def test_duplicate_player_id_join_guard(stubbed, monkeypatch, tmp_path):
    dup = _adj([1, 1, 2])
    monkeypatch.setattr(B, "nba_adj_rapm", lambda poss, prior, **kw: dup)
    with pytest.raises(AssertionError, match="duplicate player_id"):
        B.build_nba_player_impact([2023], tmp_path)


def test_join_key_dtype_guard(stubbed, monkeypatch, tmp_path):
    bad = _adj([1, 2, 3]).with_columns(pl.col("player_id").cast(pl.Utf8))
    monkeypatch.setattr(B, "nba_adj_rapm", lambda poss, prior, **kw: bad)
    with pytest.raises(AssertionError, match="player_id dtype"):
        B.build_nba_player_impact([2023], tmp_path)


# ---------------------------------------------------------------------------
# Proxy threading. stats.nba.com HANGS (does not error) on datacenter IPs, so a
# surface that quietly fetches unproxied stalls the whole run instead of failing.
# The builder touches FOUR network surfaces -- proxying only the compile is the
# bug this pins.
# ---------------------------------------------------------------------------


def test_proxied_injects_a_fresh_proxy_per_call():
    pool = iter(["http://p1:1", "http://p2:2"])
    seen = []

    def wrapper(season, *, proxy_url=None):
        seen.append((season, proxy_url))
        return "ok"

    f = B._proxied(wrapper, lambda: next(pool))
    f("2023-24")
    f("2024-25")
    # rotates -- a static proxy_url would burn one exit IP across a whole backfill
    assert seen == [("2023-24", "http://p1:1"), ("2024-25", "http://p2:2")]


def test_proxied_without_provider_returns_wrapper_untouched():
    def wrapper(season):
        return "ok"

    assert B._proxied(wrapper, None) is wrapper  # local/residential runs stay direct


def test_build_threads_proxy_to_all_four_network_surfaces(stubbed, tmp_path, monkeypatch):
    captured: dict = {}

    def _cap(name, orig, key):
        def _f(*a, **kw):
            captured[name] = kw.get(key)
            return orig(*a, **kw)

        return _f

    monkeypatch.setattr(
        B, "compile_nba_season", _cap("compile", B.compile_nba_season, "proxy_provider")
    )
    monkeypatch.setattr(B, "nba_box_logs", _cap("box_logs", B.nba_box_logs, "fetch"))
    monkeypatch.setattr(
        B, "nba_player_positions", _cap("positions", B.nba_player_positions, "fetch")
    )
    monkeypatch.setattr(B, "nba_player_ages", _cap("ages", B.nba_player_ages, "fetch"))

    def provider():
        return "http://p:1"

    B.build_nba_player_impact([2024], tmp_path, proxy_provider=provider)

    assert captured["compile"] is provider  # possession compile rotates per game
    # ...and the OTHER three (leaguegamelog / playerindex / leaguedashplayerbiostats)
    # each got a proxied fetch seam -- not left fetching from the host's real IP.
    for surface in ("box_logs", "positions", "ages"):
        assert captured[surface] is not None, f"{surface} would fetch UNPROXIED and hang"


def test_delay_s_threads_into_the_possession_compile(stubbed, monkeypatch, tmp_path):
    stub_compile = B.compile_nba_season  # the stubbed fake
    seen_kw: dict = {}
    monkeypatch.setattr(
        B,
        "compile_nba_season",
        lambda season, **kw: (seen_kw.update(kw), stub_compile(season, **kw))[1],
    )
    B.build_nba_player_impact([2024], tmp_path, delay_s=1.5)
    assert seen_kw["delay_s"] == 1.5


def test_blend_by_poss_weights_by_possessions():
    rs = pl.DataFrame({"player_id": [1], "rating": [2.0], "poss": [900]})
    po = pl.DataFrame({"player_id": [1], "rating": [6.0], "poss": [100]})
    out = B._blend_by_poss(rs, po, ["rating"], "poss")
    # 900/1000 * 2.0 + 100/1000 * 6.0 = 2.4 -- the thin PO sample must not dominate
    assert out["rating"].to_list() == [pytest.approx(2.4)]
    assert out["poss"].to_list() == [1000]


def test_blend_by_poss_player_in_one_frame_only():
    rs = pl.DataFrame({"player_id": [1, 2], "rating": [2.0, 5.0], "poss": [900, 800]})
    po = pl.DataFrame({"player_id": [1], "rating": [6.0], "poss": [100]})
    out = B._blend_by_poss(rs, po, ["rating"], "poss").sort("player_id")
    # player 2 missed the playoffs -> unchanged, NOT nulled
    assert out["rating"].to_list() == [pytest.approx(2.4), pytest.approx(5.0)]
    assert out["poss"].to_list() == [1000, 800]


def test_blend_by_poss_empty_playoffs_returns_rs_unchanged():
    rs = pl.DataFrame({"player_id": [1], "rating": [2.0], "poss": [900]})
    empty = pl.DataFrame(
        {"player_id": [], "rating": [], "poss": []},
        schema={"player_id": pl.Int64, "rating": pl.Float64, "poss": pl.Int64},
    )
    assert B._blend_by_poss(rs, empty, ["rating"], "poss")["rating"].to_list() == [2.0]
    assert B._blend_by_poss(rs, None, ["rating"], "poss")["rating"].to_list() == [2.0]


def test_blend_by_poss_player_in_po_frame_only():
    """Coverage gap: the existing tests only cover a player present in RS only.

    A player who only appears in the playoff frame (e.g. a late call-up who
    never logged regular-season possessions) must keep the PO values
    unchanged too -- not null, not halved.
    """
    rs = pl.DataFrame({"player_id": [1], "rating": [2.0], "poss": [900]})
    po = pl.DataFrame({"player_id": [1, 2], "rating": [6.0, 9.0], "poss": [100, 50]})
    out = B._blend_by_poss(rs, po, ["rating"], "poss").sort("player_id")
    assert out["rating"].to_list() == [pytest.approx(2.4), pytest.approx(9.0)]
    assert out["poss"].to_list() == [1000, 50]


# ---------------------------------------------------------------------------
# season_types: RS fits, PO reuses; DARKO panel stays season-granular; the
# forward carry is the possession-weighted blend. See
# docs/superpowers/specs/2026-07-17-nba-player-impact-playoffs-design.md.
# ---------------------------------------------------------------------------


def _darko(panel: pl.DataFrame) -> pl.DataFrame:
    """Same shape as the ``stubbed`` fixture's fake_darko, callable standalone
    so tests that replace ``nba_darko`` entirely can still produce a valid frame."""
    players = panel["player_id"].unique().to_list()
    n = len(players)
    last = int(panel["season"].max())
    return pl.DataFrame(
        {
            "player_id": pl.Series(players, dtype=pl.Int64),
            "last_season": pl.Series([last] * n, dtype=pl.Int64),
            "forecast_season": pl.Series([last + 1] * n, dtype=pl.Int64),
            "filtered_skill": [1.0] * n,
            "projected_rating": [1.2] * n,
            "projected_sd": [0.3] * n,
        }
    )


def test_impact_emits_a_row_per_season_type(tmp_path, stubbed):
    out = B.build_nba_player_impact([2024], tmp_path, season_types=["Regular Season", "Playoffs"])
    df = pl.read_parquet(out[0]["path"])
    assert sorted(df["season_type"].unique().to_list()) == [
        "Playoffs",
        "Regular Season",
    ]
    # grain is (player_id, season, season_type) -- no dupes
    assert df.select("player_id", "season", "season_type").is_duplicated().sum() == 0
    # EXPECTED_COLS equality was only ever checked on an RS-only build
    # (test_impact_schema_and_outputs); assert it exactly here too so a stray
    # column introduced by the Playoffs path can't slip through an
    # issubset-only check.
    assert set(df.columns) == EXPECTED_COLS


def test_playoffs_reuse_the_rs_fitted_coef_and_pts_per_win(tmp_path, monkeypatch, stubbed):
    """The fitted quantities must be fit ONCE on RS -- a ~15-game playoff sample
    would train noise on noise."""
    train_calls, ppw_calls, spm_coefs = [], [], []
    monkeypatch.setattr(
        B, "train_spm", lambda bf, target, **kw: (train_calls.append(1), _Coef())[1]
    )
    monkeypatch.setattr(B, "calibrate_pts_per_win", lambda ts: (ppw_calls.append(1), 33.0)[1])
    real_spm = B.nba_spm
    monkeypatch.setattr(
        B,
        "nba_spm",
        lambda bf, coef, **kw: (spm_coefs.append(coef), real_spm(bf, coef))[1],
    )

    B.build_nba_player_impact([2024], tmp_path, season_types=["Regular Season", "Playoffs"])

    assert len(train_calls) == 1, "SPM coef must be fitted once, on the regular season"
    assert len(ppw_calls) == 1, "pts_per_win must be calibrated once, on the regular season"
    assert len(spm_coefs) == 2 and spm_coefs[0] is spm_coefs[1], (
        "the PO pass must reuse the very same RS coef object, not refit one"
    )


def test_season_with_no_playoffs_emits_rs_only_and_does_not_raise(tmp_path, monkeypatch, stubbed):
    def _compile(season, **kw):
        if kw.get("season_type") == "Playoffs":
            return _poss(season).clear()  # empty, correct schema
        return _poss(season)

    monkeypatch.setattr(B, "compile_nba_season", _compile)
    out = B.build_nba_player_impact([2024], tmp_path)
    df = pl.read_parquet(out[0]["path"])
    assert df["season_type"].unique().to_list() == ["Regular Season"]


def _store_with_log(root, season_end, variant, payload):
    path = root / "leaguegamelog" / str(season_end) / f"{variant}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(root)


_EMPTY_LOG = {"resultSets": [{"name": "LeagueGameLog", "headers": ["GAME_ID"], "rowSet": []}]}


def _miss_on(stype):
    from sportsdataverse.errors import RawStoreMissError

    def _compile(season, **kw):
        if kw.get("season_type") == stype:
            raise RawStoreMissError(f"raw store read-only: no leaguegamelog for season {season} {stype!r}")
        return _poss(season)

    return _compile


def test_playoffs_miss_on_an_empty_capture_emits_rs_only(tmp_path, monkeypatch, stubbed, capsys):
    # sdv-py #1406: a read-only compile raises RawStoreMissError when the store's leaguegamelog yields no rows.
    # An in-progress season's Playoffs log is captured empty (hoopR-nba-stats-raw leaguegamelog/2027/playoffs.json).
    store = _store_with_log(tmp_path / "store", 2024, "playoffs", _EMPTY_LOG)
    monkeypatch.setattr(B, "compile_nba_season", _miss_on("Playoffs"))
    out = B.build_nba_player_impact([2024], tmp_path / "out", raw_store_dir=store)
    df = pl.read_parquet(out[0]["path"])
    assert df["season_type"].unique().to_list() == ["Regular Season"]
    out = capsys.readouterr().out
    assert "type='Playoffs' leaguegamelog/2024 captured with 0 rows" in out
    assert "no possessions; skipped" in out


def test_playoffs_miss_without_a_readable_capture_still_raises(tmp_path, monkeypatch, stubbed):
    # A missing (or unreadable / 5xx URL) capture is not "no games yet": skipping it would publish RS-only over
    # an asset that had playoff rows.
    from sportsdataverse.errors import RawStoreMissError

    store = tmp_path / "store"
    store.mkdir()
    monkeypatch.setattr(B, "compile_nba_season", _miss_on("Playoffs"))
    with pytest.raises(RawStoreMissError, match="Playoffs"):
        B.build_nba_player_impact([2024], tmp_path / "out", raw_store_dir=str(store))


def _pin_today(monkeypatch, iso):
    """Fix the date the stale-log rule reads, so a test does not depend on when it runs."""
    import datetime as dt

    real = B.stale_empty_log_warning
    fixed = dt.date.fromisoformat(iso)
    monkeypatch.setattr(
        B, "stale_empty_log_warning", lambda se, st, today=None: real(se, st, fixed)
    )


def test_regular_season_miss_on_an_empty_capture_skips_the_season(tmp_path, monkeypatch, stubbed, capsys):
    # A new season's Regular Season log is captured empty until its opener (the nightly moves to it on Oct 1).
    # That is the same "RS empty -> skip the season" case the empty live discovery used to produce.
    _pin_today(monkeypatch, "2023-10-20")
    store = _store_with_log(tmp_path / "store", 2024, "regular-season", _EMPTY_LOG)
    monkeypatch.setattr(B, "compile_nba_season", _miss_on("Regular Season"))
    assert B.build_nba_player_impact([2024], tmp_path / "out", raw_store_dir=store) == []
    out = capsys.readouterr().out
    assert "leaguegamelog/2024 captured with 0 rows" in out
    assert "REGULAR SEASON EMPTY -- skipping season" in out


def test_stale_empty_rs_capture_fails_the_run(tmp_path, monkeypatch, stubbed, capsys):
    """Past Nov 15 an empty Regular Season log is a data fault: the nightly fails instead of skipping."""
    from sportsdataverse.errors import RawStoreMissError

    _pin_today(monkeypatch, "2023-12-01")
    store = _store_with_log(tmp_path / "store", 2024, "regular-season", _EMPTY_LOG)
    monkeypatch.setattr(B, "compile_nba_season", _miss_on("Regular Season"))
    with pytest.raises(RawStoreMissError):
        B.build_nba_player_impact([2024], tmp_path / "out", raw_store_dir=store)
    assert "WARNING: leaguegamelog/2024 'Regular Season'" in capsys.readouterr().out


def test_regular_season_miss_without_a_readable_capture_still_raises(tmp_path, monkeypatch, stubbed):
    from sportsdataverse.errors import RawStoreMissError

    store = tmp_path / "store"
    store.mkdir()
    monkeypatch.setattr(B, "compile_nba_season", _miss_on("Regular Season"))
    with pytest.raises(RawStoreMissError, match="Regular Season"):
        B.build_nba_player_impact([2024], tmp_path / "out", raw_store_dir=str(store))


def test_empty_game_log_reads_a_url_store(monkeypatch):
    seen = []

    def _get(url, **kw):
        seen.append(url)
        return _EMPTY_LOG if url.endswith("/2027/playoffs.json") else None

    monkeypatch.setattr(B, "_http_get_json", _get)
    base = "https://raw.githubusercontent.com/sportsdataverse/hoopR-nba-stats-raw/main/nba_stats/json"
    assert B.empty_game_log(base, 2027, "Playoffs") is True
    assert seen == [base + "/leaguegamelog/2027/playoffs.json"]
    assert B.empty_game_log(base, 2026, "Playoffs") is False  # 404 / 5xx -> None


def test_empty_game_log_needs_every_result_set_empty(tmp_path):
    root = tmp_path / "store"
    two = {"resultSets": [{"name": "A", "rowSet": []}, {"name": "B", "rowSet": [["x"]]}]}
    assert B.empty_game_log(_store_with_log(root, 2027, "playoffs", two), 2027, "Playoffs") is False
    single = {"resultSet": {"name": "LeagueGameLog", "rowSet": []}}
    assert B.empty_game_log(_store_with_log(root, 2026, "playoffs", single), 2026, "Playoffs") is True
    assert B.empty_game_log(_store_with_log(root, 2025, "playoffs", {"resultSets": []}), 2025, "Playoffs") is False


def test_the_real_compile_raises_on_an_empty_capture_that_empty_game_log_accepts(tmp_path):
    # Unstubbed: sdv-py's own read-only discovery on the real capture shape (hoopR-nba-stats-raw
    # leaguegamelog/2027/playoffs.json) raises before any network call, and the guard recognises the same file.
    from sportsdataverse.errors import RawStoreMissError
    from sportsdataverse.nba import compile_nba_season

    store = _store_with_log(tmp_path / "store", 2027, "playoffs", _EMPTY_LOG)
    with pytest.raises(RawStoreMissError):
        compile_nba_season(2027, season_type="Playoffs", raw_store_dir=store, raw_store_readonly=True, delay_s=0.0)
    assert B.empty_game_log(store, 2027, "Playoffs") is True


def _raise_miss(season, **kw):
    from sportsdataverse.errors import RawStoreMissError

    raise RawStoreMissError(f"raw store read-only: no leaguegamelog for season {season}")


def test_skip_empty_capture_returns_none_only_for_a_readable_zero_row_capture(tmp_path, capsys):
    import datetime as dt

    from sportsdataverse.errors import RawStoreMissError

    root = tmp_path / "store"
    empty = _store_with_log(root, 2027, "regular-season", _EMPTY_LOG)
    early: list[int] = []
    october = B.skip_empty_capture(
        _raise_miss, empty, "Regular Season", label="ci", stale=early, today=dt.date(2026, 10, 20)
    )
    assert october(2027) is None
    out = capsys.readouterr().out
    assert out.startswith("ci: season=2027") and "captured with 0 rows" in out
    assert "WARNING" not in out
    assert early == []
    # past mid-November the same empty capture is still skipped, but it warns and is reported stale
    late: list[int] = []
    december = B.skip_empty_capture(
        _raise_miss, empty, "Regular Season", stale=late, today=dt.date(2026, 12, 1)
    )
    assert december(2027) is None
    warning = "WARNING: leaguegamelog/2027 'Regular Season' is still captured with 0 rows"
    assert warning in capsys.readouterr().out and late == [2027]
    # a missing capture (2026 is not in the store) and one with rows both still raise
    with pytest.raises(RawStoreMissError):
        october(2026)
    one = {
        "resultSets": [
            {"name": "LeagueGameLog", "headers": ["GAME_ID"], "rowSet": [["0022600001"]]}
        ]
    }
    with_rows = _store_with_log(tmp_path / "rows", 2027, "regular-season", one)
    rows = B.skip_empty_capture(_raise_miss, with_rows, "Regular Season")
    with pytest.raises(RawStoreMissError):
        rows(2027)
    # the Playoffs file does not stand in for the Regular Season one
    po_only = _store_with_log(tmp_path / "po", 2027, "playoffs", _EMPTY_LOG)
    po = B.skip_empty_capture(_raise_miss, po_only, "Regular Season")
    with pytest.raises(RawStoreMissError):
        po(2027)

    # only a read-only store miss is caught: any other error propagates, even over an empty capture
    def _broken(season, **kw):
        raise RuntimeError("compile failed")

    with pytest.raises(RuntimeError):
        B.skip_empty_capture(_broken, empty, "Regular Season")(2027)
    # a season that compiles passes through untouched
    frame = _poss(2026)
    assert B.skip_empty_capture(lambda s, **kw: frame, empty, "Regular Season")(2026) is frame


def _cli_current_impact(monkeypatch, tmp_path, store, today="2026-10-20", extra=()):
    """Run the real CLI with the real (read-only) compile_nba_season; only the filter build and the upload
    are stubbed, and the date is fixed, so this checks what the CLI hands the build and what it does with
    an empty result."""
    from nba_model_publish import cli as CLI
    from nba_model_publish import prior_informed as P

    _pin_today(monkeypatch, today)

    seen = {}

    def fake_build(seasons, out_dir, *, compile_season, **kw):
        seen["compiled"] = {s: compile_season(s) for s in seasons}
        return []

    def no_upload(*a, **k):
        raise AssertionError("nothing was built, so nothing may be uploaded")

    monkeypatch.setattr(P, "build_nba_current_impact", fake_build)
    monkeypatch.setattr(CLI, "upload_artifacts", no_upload)
    out = ["--out", str(tmp_path / "out"), "--cache-dir", str(tmp_path / "c")]
    argv = ["current-impact", "--seasons", "2027", *out, "--raw-store-dir", store, "--publish"]
    return CLI.main([*argv, *extra]), seen


def test_cli_current_impact_skips_a_season_with_no_games_yet(monkeypatch, tmp_path, capsys):
    store = _store_with_log(tmp_path / "store", 2027, "regular-season", _EMPTY_LOG)
    rc, seen = _cli_current_impact(monkeypatch, tmp_path, store)
    assert rc == 0 and seen["compiled"] == {2027: None}
    assert "nothing to publish" in capsys.readouterr().out


def test_cli_current_impact_refuses_to_publish_the_per_stat_version(monkeypatch, tmp_path):
    from nba_model_publish import cli as CLI

    monkeypatch.setattr(CLI, "upload_artifacts", lambda *a, **k: pytest.fail("uploaded"))
    argv = ["current-impact", "--seasons", "2027", "--out", str(tmp_path / "out"), "--stat-memory"]
    for extra in (["--publish"], ["--publish", "--dry-run"]):
        with pytest.raises(SystemExit, match="--stat-memory cannot be published"):
            CLI.main([*argv, "--raw-store-dir", str(tmp_path), *extra])


def test_cli_never_uploads_a_build_made_without_height(monkeypatch, tmp_path, capsys):
    """SDV_BOX_PRIOR_HEIGHT_FREE=1 builds only: --publish stops, and the folder it wrote stays unpublished."""
    from nba_model_publish import cli as CLI
    from nba_model_publish import prior_informed as P

    def planned(*a, dry_run=False, **k):
        assert dry_run, "uploaded"
        return {"files": [], "uploaded": [], "failed": []}

    monkeypatch.setattr(CLI, "upload_artifacts", planned)
    store = _store_with_log(tmp_path / "store", 2027, "regular-season", _EMPTY_LOG)
    out = tmp_path / "out"
    argv = ["current-impact", "--seasons", "2027", "--out", str(out), "--raw-store-dir", store]
    monkeypatch.setenv(P.HEIGHT_FREE_ENV, "1")
    for cmd in (
        [*argv, "--publish"],
        ["impact", "--seasons", "2027", "--out", str(out), "--publish"],
        ["upload", "--dir", str(out), "--tag", "nba_current_impact"],
    ):
        with pytest.raises(SystemExit, match="is set, and that version is not published"):
            CLI.main(cmd)
    assert not out.exists()  # a refused publish builds nothing
    monkeypatch.setattr(
        P, "build_nba_current_impact", lambda seasons, out_dir, **kw: []
    )  # no game yet: the season is skipped
    assert CLI.main(argv) == 0
    assert (out / CLI.HEIGHT_FREE_MARK).exists()
    assert "build only" in capsys.readouterr().out
    monkeypatch.delenv(P.HEIGHT_FREE_ENV)  # a later shell without the switch still cannot upload that folder
    for cmd in (
        [*argv, "--publish"],
        ["upload", "--dir", str(out), "--tag", "nba_current_impact"],
        # the columns d38-append uploads come from --built, whatever --out is
        ["d38-append", "--seasons", "2026", "--built", str(out), "--out", str(tmp_path / "d38"), "--publish"],
    ):
        with pytest.raises(SystemExit, match="holds a build made without height"):
            CLI.main(cmd)
    assert CLI.main(["upload", "--dir", str(out), "--tag", "nba_current_impact", "--dry-run"]) == 0  # plans only


@pytest.mark.parametrize(("today", "code"), [("2026-10-20", 0), ("2026-12-01", 1)])
def test_cli_current_impact_from_the_release_reads_an_empty_log_the_same_way(
    monkeypatch, tmp_path, today, code
):
    """--possessions-from-release: a 0-row log is "not started", and a data fault past its due date."""
    store = _store_with_log(tmp_path / "store", 2027, "regular-season", _EMPTY_LOG)
    extra = ["--possessions-from-release"]
    rc, seen = _cli_current_impact(monkeypatch, tmp_path, store, today=today, extra=extra)
    assert rc == code and seen["compiled"] == {2027: None}


@pytest.mark.parametrize("extra", [[], ["--possessions-from-release"]])
def test_cli_current_impact_still_fails_on_a_missing_capture(monkeypatch, tmp_path, extra):
    from sportsdataverse.errors import RawStoreMissError

    (tmp_path / "store").mkdir()
    with pytest.raises(RawStoreMissError):
        _cli_current_impact(monkeypatch, tmp_path, str(tmp_path / "store"), extra=extra)


def test_cli_current_impact_fails_when_the_log_is_still_empty_past_its_due_date(
    monkeypatch, tmp_path, capsys
):
    """An empty log in December is a data fault, so exit 1."""
    store = _store_with_log(tmp_path / "store", 2027, "regular-season", _EMPTY_LOG)
    rc, seen = _cli_current_impact(monkeypatch, tmp_path, store, today="2026-12-01")
    assert rc == 1 and seen["compiled"] == {2027: None}
    assert "FAILED" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("stype", "today", "warns"),
    [
        ("Playoffs", "2027-03-01", False),
        ("Playoffs", "2027-05-10", True),
        ("Regular Season", "2026-10-20", False),
        ("Regular Season", "2026-12-01", True),
    ],
)
def test_stale_empty_log_warning(stype, today, warns):
    import datetime as dt

    msg = B.stale_empty_log_warning(2027, stype, today=dt.date.fromisoformat(today))
    assert (msg is not None) is warns


def test_empty_game_log_only_for_a_readable_zero_row_capture(tmp_path):
    root = tmp_path / "store"
    assert B.empty_game_log(_store_with_log(root, 2027, "playoffs", _EMPTY_LOG), 2027, "Playoffs") is True
    one = {"resultSets": [{"name": "LeagueGameLog", "headers": ["GAME_ID"], "rowSet": [["0042600101"]]}]}
    assert B.empty_game_log(_store_with_log(root, 2026, "playoffs", one), 2026, "Playoffs") is False
    assert B.empty_game_log(str(root), 2099, "Playoffs") is False  # absent
    bad = root / "leaguegamelog" / "2025" / "playoffs.json"
    bad.parent.mkdir(parents=True)
    bad.write_text("{not json", encoding="utf-8")
    assert B.empty_game_log(str(root), 2025, "Playoffs") is False  # unreadable
    assert B.empty_game_log(None, 2027, "Playoffs") is False  # no store


def test_compile_is_called_once_per_season_type_with_the_right_string(
    tmp_path, monkeypatch, stubbed
):
    seen = []
    monkeypatch.setattr(
        B,
        "compile_nba_season",
        lambda season, **kw: (
            seen.append((season, kw.get("season_type"))),
            _poss(season),
        )[1],
    )
    B.build_nba_player_impact([2024], tmp_path)
    # compile_nba_season receives the (end-year) input value directly.
    assert seen == [(2024, "Regular Season"), (2024, "Playoffs")]


def test_box_logs_is_called_once_per_season_type_with_the_right_string(
    tmp_path, monkeypatch, stubbed
):
    """Mirror of test_compile_is_called_once_per_season_type_with_the_right_string,
    for nba_box_logs. The real signature is
    ``nba_box_logs(season, *, season_type: str = "Regular Season", fetch=None)``
    -- keyword-only WITH A DEFAULT, so a Playoffs pass that forgot to thread
    season_type would omit the kwarg SILENTLY (not a TypeError) and pull
    regular-season min/gp/spm/bpm into the playoff rows."""
    seen = []
    real_box_logs = B.nba_box_logs
    monkeypatch.setattr(
        B,
        "nba_box_logs",
        lambda s, **kw: (
            seen.append((s, kw.get("season_type"))),
            real_box_logs(s, **kw),
        )[1],
    )
    B.build_nba_player_impact([2024], tmp_path)
    assert seen == [
        (B._season_str(2023), "Regular Season"),
        (B._season_str(2023), "Playoffs"),
    ]


def test_darko_panel_stays_one_row_per_player_season(tmp_path, monkeypatch, stubbed):
    """DARKO's aging curve and process variance are per-season quantities -- a
    playoff time step would double-apply aging and mis-scale the filter."""
    panels = []
    monkeypatch.setattr(
        B,
        "nba_darko",
        lambda panel, ages, **kw: (panels.append(panel), _darko(panel))[1],
    )
    B.build_nba_player_impact([2023, 2024], tmp_path)
    last = panels[-1]
    assert last.select("player_id", "season").is_duplicated().sum() == 0
    assert "season_type" not in last.columns


def test_darko_panel_and_last_season_join_stay_start_year_under_the_end_year_flip(
    tmp_path, monkeypatch, stubbed
):
    """DARKO-safety invariant of the end-year output flip: the panel tag
    (``panel_frames``/``age_frames``) and the ``last_season == season`` join
    must stay in the START-year domain even though the outward-facing
    ``season`` column and filename are now end-year. If either were
    accidentally relabeled to ``season_end`` this test fails two ways: the
    captured panel's ``season`` values would be end-year, and/or the fixed
    player's ``boban_projected_rating`` would no longer match a pinned
    start-year build (the join would silently miss and null out instead)."""
    panels = []
    monkeypatch.setattr(
        B,
        "nba_darko",
        lambda panel, ages, **kw: (panels.append(panel.clone()), _darko(panel))[1],
    )
    out = B.build_nba_player_impact([2023, 2024], tmp_path)
    last_panel = panels[-1]

    # Internal panel domain is START-year: input (end-year) seasons 2023, 2024
    # drive internal start-year seasons 2022, 2023 -- NOT the end-year output
    # seasons 2023, 2024 that the parquet/results carry (they now coincide
    # with the input, which is the point of this task's end-year-input flip).
    assert sorted(last_panel["season"].unique().to_list()) == [2022, 2023]

    # The projection itself (driven by the last_season == season join, still
    # start-year) must be unchanged vs. a pinned start-year build's value --
    # the flip only relabels the OUTPUT season column/filename, it must not
    # perturb the panel or the join, and it must not go null from a missed join.
    df = pl.read_parquet(out[-1]["path"])
    row = df.filter(pl.col("player_id") == 1).row(0, named=True)
    assert row["boban_projected_rating"] == pytest.approx(1.2)


def test_both_season_type_rows_carry_the_same_darko_projection(tmp_path, stubbed):
    out = B.build_nba_player_impact([2023, 2024], tmp_path)
    df = pl.read_parquet(out[-1]["path"])
    per_player = df.group_by("player_id").agg(
        pl.col("boban_projected_rating").n_unique().alias("n")
    )
    assert per_player["n"].max() == 1


def test_forward_prior_is_the_blend_not_the_playoff_estimate(tmp_path, monkeypatch, stubbed):
    """Pure chronological carry would make each RS prior a ~15-game playoff
    estimate -- that would degrade every regular-season row."""
    blends = []
    real_blend = B._blend_by_poss

    def spy_blend(rs, po, vc, wc):
        out = real_blend(rs, po, vc, wc)
        blends.append((vc, wc, out))
        return out

    monkeypatch.setattr(B, "_blend_by_poss", spy_blend)

    # Track which (season, season_type) pass is currently building by
    # observing compile_nba_season's own arguments -- nba_spm itself is
    # never given season/season_type, so the reliable way to know which pass
    # is which is to key off compile's call context, not to count nba_spm
    # calls positionally. Positional counting (`calls["n"] == 2`) silently
    # points at the wrong pass if a call is ever added or reordered, which
    # would make this test vacuous again.
    real_compile = B.compile_nba_season
    current: dict = {}

    def spy_compile(season, **kw):
        current["key"] = (season, kw.get("season_type"))
        return real_compile(season, **kw)

    monkeypatch.setattr(B, "compile_nba_season", spy_compile)

    # Make the 2022 RS and PO SPM frames diverge on ospm so a carry that used
    # the raw playoff estimate is numerically distinguishable from the blend
    # (the stubbed nba_spm otherwise returns identical values for RS and PO,
    # which would let a broken "most recent wins" carry pass this test too).
    players = [1, 2, 3]

    def fake_spm(bf, coef, **kw):
        frame = _spm(players)
        # current["key"] is keyed off compile_nba_season's argument, which is
        # the END year (now the same value the caller passed in): input
        # season 2023 -> internal start-year 2022, end-year/compile-arg 2023.
        if current.get("key") == (2023, "Playoffs"):
            frame = frame.with_columns((pl.col("ospm") * 5).alias("ospm"))
        return frame

    monkeypatch.setattr(B, "nba_spm", fake_spm)

    B.build_nba_player_impact([2023, 2024], tmp_path)

    # blended twice per season: the DARKO panel row and the forward SPM carry.
    kinds = [(vc[0], wc) for vc, wc, _ in blends]
    assert ("rating", "weight") in kinds  # the DARKO panel blend ran
    assert ("ospm", "min") in kinds  # the SPM-carry blend ran
    assert len(blends) >= 2

    # The SPM-carry blend that runs at the end of season 2022 is what feeds
    # season 2023's Regular Season adj-RAPM prior. Recover it and assert the
    # threaded prior is exactly that blend -- NOT the raw 2022 playoff SPM.
    spm_carry_blends = [b for vc, wc, b in blends if wc == "min"]
    assert len(spm_carry_blends) == 2  # one per season (2022, 2023)
    carried_blend = spm_carry_blends[0]

    raw_po_spm = _spm(players).with_columns((pl.col("ospm") * 5).alias("ospm"))
    expected_prior = B.AdjRapmModel.from_spm(carried_blend).prior
    raw_po_prior = B.AdjRapmModel.from_spm(raw_po_spm).prior
    assert expected_prior != raw_po_prior  # sanity: the two are actually distinguishable

    # priors recorded in order: [2022 RS (empty), 2022 PO, 2023 RS, 2023 PO]
    threaded_prior = stubbed["priors"][2]
    assert threaded_prior == expected_prior
    assert threaded_prior != raw_po_prior


def test_rs_only_build_reproduces_the_pre_playoffs_behavior(tmp_path, stubbed):
    """Regression gate, FIRST SEASON ONLY: the Regular Season rows of a
    both-types build must be byte-identical, column-for-column, to an
    RS-only build -- but ONLY for the first season of an invocation. For
    that season the forward adj-RAPM prior is empty in both configurations
    (nothing has been carried forward yet), so there is nothing to make the
    two builds diverge.

    From the second season onward this equality is EXPECTED TO BREAK, by
    design: the both-types build's prior into season 2 is the
    possession-weighted RS+PO blend (see
    test_forward_prior_is_the_blend_not_the_playoff_estimate), while an
    RS-only build's prior is RS alone. That divergence is the point of
    adding playoffs, not a regression -- do NOT extend this comparison past
    the first season, and do NOT narrow it to a single column (a column that
    is both stubbed constant and fit independently per season_type, like
    plain ``rapm``, cannot move even if the Playoffs pass corrupts every
    other RS number)."""
    rs_only = B.build_nba_player_impact([2023, 2024], tmp_path, season_types=["Regular Season"])
    both = B.build_nba_player_impact(
        [2023, 2024], tmp_path / "both", season_types=["Regular Season", "Playoffs"]
    )
    a = pl.read_parquet(rs_only[0]["path"]).sort("player_id")
    b = (
        pl.read_parquet(both[0]["path"])
        .filter(pl.col("season_type") == "Regular Season")
        .sort("player_id")
    )
    cols = sorted(a.columns)
    assert a.select(cols).equals(b.select(cols)), "the Playoffs pass moved the RS numbers"


# ---------------------------------------------------------------------------
# Model card: must attest what was actually BUILT, not merely what was
# requested via season_types=.
# ---------------------------------------------------------------------------


def test_model_card_records_actually_built_season_types_not_requested_ones(
    tmp_path, monkeypatch, stubbed
):
    """A season with no playoffs must not leave the card claiming a Playoffs
    row exists for it -- the card is the provenance artifact and must not
    overclaim."""

    def _compile(season, **kw):
        if kw.get("season_type") == "Playoffs":
            return _poss(season).clear()  # empty, correct schema
        return _poss(season)

    monkeypatch.setattr(B, "compile_nba_season", _compile)
    B.build_nba_player_impact([2024], tmp_path)  # default: both season types requested
    card = json.loads((tmp_path / "nba_player_impact_card.json").read_text())
    assert card["season_types"] == ["Regular Season"]


def test_model_card_records_both_types_when_both_are_actually_built(tmp_path, stubbed):
    B.build_nba_player_impact([2024], tmp_path)
    card = json.loads((tmp_path / "nba_player_impact_card.json").read_text())
    assert card["season_types"] == ["Regular Season", "Playoffs"]


# ---------------------------------------------------------------------------
# A season-local RAPM anomaly (poss non-empty but RAPM comes back empty) must
# only abort the run on the Regular Season path -- the spec (and a6ae584e's
# empty-RS-compile precedent) only mandates the hard assert there.
# ---------------------------------------------------------------------------


def test_rs_rapm_empty_still_aborts_via_assert(tmp_path, monkeypatch, stubbed):
    monkeypatch.setattr(B, "nba_rapm", lambda poss, **kw: _rapm([]))
    with pytest.raises(AssertionError, match="RAPM came back empty"):
        B.build_nba_player_impact([2024], tmp_path, season_types=["Regular Season"])


def test_playoffs_rapm_empty_skips_the_row_without_aborting(tmp_path, monkeypatch, stubbed, capsys):
    """Mirrors a6ae584e's empty-RS-compile handling, but for a season-local
    RAPM anomaly on the PLAYOFF path: it must not kill a 25-season backfill.
    The RS SPM carries forward alone, same as an empty PO compile."""
    real_compile = B.compile_nba_season
    current: dict = {}

    def spy_compile(season, **kw):
        current["key"] = (season, kw.get("season_type"))
        return real_compile(season, **kw)

    monkeypatch.setattr(B, "compile_nba_season", spy_compile)

    def rapm_stub(poss, **kw):
        # current["key"] is keyed off compile_nba_season's argument, which is
        # the END year (now the same value the caller passed in): input
        # season 2024 -> internal start-year 2023, end-year/compile-arg 2024.
        if current.get("key") == (2024, "Playoffs"):
            return _rapm([])  # empty, but poss itself was non-empty
        return _rapm([1, 2, 3])

    monkeypatch.setattr(B, "nba_rapm", rapm_stub)

    out = B.build_nba_player_impact([2024], tmp_path)
    df = pl.read_parquet(out[0]["path"])
    assert df["season_type"].unique().to_list() == ["Regular Season"]
    assert "RAPM came back" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Entry-point guard: season_types=["Playoffs"] alone must fail fast, before
# any compile is even attempted -- a direct API caller shouldn't burn a full
# ~85-game playoff compile before hitting `assert coef is not None`.
# ---------------------------------------------------------------------------


def test_playoffs_without_regular_season_raises_at_entry_before_any_compile(tmp_path, stubbed):
    with pytest.raises(ValueError, match="Regular Season"):
        B.build_nba_player_impact([2024], tmp_path, season_types=["Playoffs"])
    assert stubbed["compile_order"] == []


def test_playoffs_first_input_order_is_canonicalized_to_regular_season_first(
    tmp_path, stubbed, monkeypatch
):
    """A caller passing season_types=["Playoffs", "Regular Season"] passes the
    membership guard (both types present) but must NOT get the Playoffs pass
    run first: that would burn a full ~85-game playoff compile (hours at
    delay_s=7) before ever hitting `assert coef is not None`, since the RS
    pass is what fits the SPM coef and pts_per_win the Playoffs pass reuses.
    The entry guard must canonicalize the order, not merely validate
    membership.
    """
    real_compile = B.compile_nba_season
    order: list[str] = []

    def spy_compile(season, **kw):
        order.append(kw.get("season_type"))
        return real_compile(season, **kw)

    monkeypatch.setattr(B, "compile_nba_season", spy_compile)

    B.build_nba_player_impact([2024], tmp_path, season_types=["Playoffs", "Regular Season"])
    assert order == ["Regular Season", "Playoffs"]
    # compile_nba_season receives the (end-year) input value directly.
    assert stubbed["compile_order"] == [2024, 2024]


def test_impact_carries_rank_context_for_every_ranked_metric(stubbed, tmp_path):
    # nba_player_impact_context runs before the write: every ranked metric gets its
    # sample size, rank and percentile, typed, on both season types.
    results = B.build_nba_player_impact([2024], tmp_path)
    df = pl.read_parquet(results[0]["path"])
    for m in IMPACT_RANKED:
        assert df.schema[f"{m}_n"] == pl.Int64
        assert df.schema[f"{m}_rank"] == pl.Float64
        assert df.schema[f"{m}_pct"] == pl.Float64
    assert sorted(df["season_type"].unique().to_list()) == ["Playoffs", "Regular Season"]
    # 3 stub players is under the 10-player cohort minimum: ranks are null, sizes are not.
    assert df["adj_rapm_rank"].null_count() == df.height
    assert df["adj_rapm_n"].to_list() == [200] * df.height
    assert df["o_adj_rapm_n"].to_list() == [100] * df.height


def test_league_averages_written_beside_each_season_in_three_formats(
    stubbed, monkeypatch, tmp_path
):
    # Possessions past every gate (sportsdataverse ON_OFF_MIN_N, NBA level), so each metric
    # with a value has a qualified cohort. Averages are reported even below the 10-player
    # rank cohort.
    def _big(frame):
        return frame.with_columns(
            off_poss=pl.lit(4000, dtype=pl.Int64), def_poss=pl.lit(4000, dtype=pl.Int64)
        )

    monkeypatch.setattr(B, "nba_rapm", lambda poss, **kw: _big(_rapm([1, 2, 3])))
    monkeypatch.setattr(B, "nba_adj_rapm", lambda poss, prior, **kw: _big(_adj([1, 2, 3])))
    B.build_nba_player_impact([2023, 2024], tmp_path)
    boban = {m for m in IMPACT_RANKED if m.startswith("boban_")}
    for season, metrics in ((2023, set(IMPACT_RANKED) - boban), (2024, set(IMPACT_RANKED))):
        stem = tmp_path / f"nba_player_impact_league_averages_{season}"
        for ext in ("parquet", "csv", "rds"):
            assert stem.with_suffix(f".{ext}").is_file()
        avg = pl.read_parquet(stem.with_suffix(".parquet"))
        assert avg.schema == pl.Schema(LEAGUE_AVERAGES_SCHEMA)
        assert set(avg["category"].unique().to_list()) == {
            "player_impact_playoffs",
            "player_impact_regular_season",
        }
        # BOBAN needs two seasons of panel: null (so unqualified) in the first one.
        assert set(avg["metric"].unique().to_list()) == metrics
        assert avg["season"].unique().to_list() == [season]
        rs = avg.filter(
            (pl.col("category") == "player_impact_regular_season")
            & (pl.col("metric") == "adj_rapm")
        )
        assert rs["n"].to_list() == [3]
        assert rs["mean"].to_list() == [pytest.approx(1.5)]


def test_league_averages_ride_the_season_scoped_impact_upload(stubbed, tmp_path):
    # The cli uploads plan_uploads(out, seasons, exts=parquet/rds/csv): the league-average
    # files must be in that set for the seasons built, and absent for seasons not built.
    from nba_data_build.publish import plan_uploads

    B.build_nba_player_impact([2023, 2024], tmp_path)
    names = {p.name for p in plan_uploads(tmp_path, [2024], exts=("parquet", "rds", "csv"))}
    assert {
        f"nba_player_impact_league_averages_2024.{ext}" for ext in ("parquet", "csv", "rds")
    } <= names
    assert not any("2023" in n for n in names)
