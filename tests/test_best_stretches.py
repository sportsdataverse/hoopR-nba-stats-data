"""Stage 15 (``nba_model_publish best-stretches``) on the four real games of the game_stints fixture."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import polars as pl
import pytest
import yaml
from nba_model_publish import best_stretches as bs
from nba_model_publish import cli
from sportsdataverse.nba.nba_rapm_variants import nba_multiseason_rapm

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "game_stints"


@pytest.fixture
def games() -> tuple[pl.DataFrame, pl.DataFrame]:
    schedule = pl.read_parquet(FIXTURE / "schedule.parquet")
    return pl.read_parquet(FIXTURE / "possessions.parquet"), schedule.with_columns(
        season_type=pl.lit("regular-season")
    )


def _halves(games) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The games split in two, standing in for two seasons."""
    poss, _ = games
    ids = poss["game_id"].unique().sort().to_list()
    first = pl.col("game_id").is_in(ids[: len(ids) // 2])
    return poss.filter(first), poss.filter(~first)


def test_the_pooled_fit_is_sdv_pys_multiseason_rapm(games):
    a, b = _halves(games)
    window = bs.pool([bs.season_gram(a, games[1]), bs.season_gram(b, games[1])])
    f = bs.fit(window, 500.0)
    both = pl.concat([a.with_columns(season=pl.lit(2025)), b.with_columns(season=pl.lit(2026))])
    ref = nba_multiseason_rapm(both, alpha=500.0, league_id="00")
    assert ref["player_id"].to_list() == window.pid.tolist()
    np.testing.assert_allclose(f["raw"], ref["multiseason_rapm"].to_numpy(), atol=1e-9)
    assert f["off_poss"].astype(int).tolist() == ref["off_poss"].to_list()


def test_ratings_are_centred_and_add_up(games):
    f = bs.fit(bs.season_gram(*games), 500.0)
    assert (f["o_rating"] * f["off_poss"]).sum() == pytest.approx(0, abs=1e-6)
    np.testing.assert_allclose(f["rating"], f["o_rating"] + f["d_rating"])
    assert (f["rating_se"] > 0).all()


def test_the_standard_error_matches_the_full_ridge_formula(games):
    """Var = noise * diag(K^-1) of (offense - defense), written out on the design itself."""
    g = bs.season_gram(*games)
    size = len(g.pid)
    ridge = g.xx - np.outer(g.x, g.x) / g.n + 500.0 * np.eye(2 * size)
    contrast = np.hstack([np.eye(size), -np.eye(size)])
    coef = np.linalg.solve(ridge, g.xy - g.x * g.y / g.n)
    noise = (g.yy - g.y**2 / g.n - (g.xy - g.x * g.y / g.n) @ coef) / g.n
    want = 100 * np.sqrt(noise * np.diag(contrast @ np.linalg.inv(ridge) @ contrast.T))
    np.testing.assert_allclose(bs.fit(g, 500.0)["rating_se"], want)


@pytest.fixture
def built(games, monkeypatch):
    monkeypatch.setattr(bs, "MIN_POSS_PER_SEASON", 20)
    monkeypatch.setattr(bs, "MIN_POSS_ANY_SEASON", 10)
    grams = {y: bs.season_gram(p, games[1]) for y, p in zip((2025, 2026), _halves(games))}
    pids = np.unique(np.concatenate([g.pid for g in grams.values()]))
    names = pl.DataFrame({"player_id": pids, "player_name": [f"p{i}" for i in pids]})
    return bs.build(grams, names)


def test_windows_floors_and_ranks(built):
    table, single = built
    assert set(table.select("n_seasons", "first_season", "last_season").iter_rows()) <= {
        (1, 2025, 2025),
        (1, 2026, 2026),
        (2, 2025, 2026),
    }
    assert (table["off_poss"] >= 20 * table["n_seasons"]).all()
    assert (table["min_season_poss"] >= 10).all()
    for _, part in table.group_by("n_seasons"):
        assert part.filter(pl.col("rating_rank") == 1)["rating"].max() == part["rating"].max()
        assert part.filter("player_best")["player_id"].n_unique() == part["player_id"].n_unique()
    assert single["season"].unique().sort().to_list() == [2025, 2026]


def test_check_needs_the_published_rapm(built):
    table, single = built
    impact = single.rename({"raw": "rapm"})
    assert bs.check(table, single, impact)["rows"] == table.height
    with pytest.raises(ValueError, match="2026: off the published rapm"):
        bs.check(
            table, single, impact.with_columns(pl.col("rapm") + (pl.col("season") == 2026) * 1e-3)
        )
    with pytest.raises(ValueError, match="2025: off the published rapm by .* 1 players unmatched"):
        bs.check(
            table,
            single,
            impact.filter(pl.col("season") != 2025).vstack(
                impact.filter(pl.col("season") == 2025).slice(1)
            ),
        )
    with pytest.raises(ValueError, match="duplicate keys"):
        bs.check(pl.concat([table, table.head(1)]), single, impact)


def test_a_missing_season_stops_the_build(games):
    gram = bs.season_gram(*games)
    with pytest.raises(ValueError, match="gap"):
        bs.build({2024: gram, 2026: gram}, pl.DataFrame())


@pytest.mark.parametrize(("flag", "dry"), [("--publish", False), ("--dry-run", True)])
def test_the_command_uploads_the_data_then_the_card(built, tmp_path, monkeypatch, flag, dry):
    table, single = built
    calls = []

    def upload(out, tag, repo, *, pattern, exts, notes, dry_run):
        calls.append((tag, pattern, dry_run, sorted(p.name for p in out.glob(pattern))))
        return {"files": [], "failed": []}

    impact = single.rename({"raw": "rapm"})
    monkeypatch.setattr(bs, "load", lambda *a: ({}, None, impact))
    monkeypatch.setattr(bs, "build", lambda *a: (table, single))
    monkeypatch.setattr(bs, "upload_artifacts", upload)
    argv = ["best-stretches", "--out", str(tmp_path), "--inputs", str(tmp_path / "in"), flag]
    assert cli.main(argv) == 0
    assert calls == [
        ("nba_best_stretches", "*.parquet", dry, ["nba_best_stretches.parquet"]),
        ("nba_best_stretches", "*_card.json", dry, ["nba_best_stretches_card.json"]),
    ]


def test_the_workflow_is_by_hand_and_dry_by_default():
    doc = yaml.safe_load((ROOT / ".github/workflows/nba_whole_history.yml").read_text("utf-8"))
    assert list(doc[True]) == ["workflow_dispatch"]  # yaml reads the key `on` as True
    inputs = doc[True]["workflow_dispatch"]["inputs"]
    assert inputs["dry_run"]["default"] is True
    parser = cli.build_parser()
    for table in inputs["table"]["options"]:
        parser.parse_args([table, "--out", "o", "--inputs", "i", "--dry-run"])
    run = doc["jobs"]["whole_history"]["steps"][-1]["run"]
    assert 'if [ "$DRY_RUN" = "false" ]; then MODE=--publish; else MODE=--dry-run; fi' in run
