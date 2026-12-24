"""Tests for the NBA league-dash cube scrape (offline — injected transport)."""

from __future__ import annotations

import os
import time
from dataclasses import replace

import polars as pl
import pytest
from nba_data_build.scrape import leaguedash
from nba_data_build.scrape.leaguedash import (
    LeagueDashClient,
    Variant,
    build_mega,
    megas,
    season_str,
    variants,
)
from nba_data_build.scrape.proxy import RoundRobin
from nba_data_build.scrape.rate_limit import TokenBucket


def _client(transport) -> LeagueDashClient:
    # empty proxy pool (next()->None) + a real (non-blocking, first-call) bucket
    return LeagueDashClient(RoundRobin([]), TokenBucket(n_hits=1), transport=transport)


def test_season_str() -> None:
    assert season_str(2024) == "2023-24"
    assert season_str(2000) == "1999-00"  # zero-pad the tail


def test_variant_cube_shape() -> None:
    nba = variants()
    # 6 player measures + bio + 7 team measures + 6 lineup measures + 12 tracking + standings
    assert len(nba) == 6 + 1 + 7 + 6 + 12 + 1
    assert {"player_stats_base", "team_stats_fourfactors", "lineups_opponent"} <= {
        v.table for v in nba
    }


def test_each_mega_has_one_spine_and_unique_prefixes() -> None:
    for mega in megas():
        members = [v for v in variants() if v.mega == mega]
        spines = [v for v in members if v.prefix is None]
        assert len(spines) == 1, f"{mega} needs exactly one spine"
        prefixes = [v.prefix for v in members if v.prefix is not None]
        assert len(prefixes) == len(set(prefixes)), f"{mega} prefix collision"


def test_fetch_variant_stacks_and_tags_slices() -> None:
    calls: list[dict] = []

    def transport(module: str, fn: str, kwargs: dict):
        calls.append(dict(kwargs))
        return pl.DataFrame({"group_id": ["g1"], "pts": [10]})

    v = next(x for x in variants() if x.table == "lineups_base")
    out = _client(transport).fetch_variant(v, 2024)
    # 2 season types x 4 group quantities = 8 calls, stacked
    assert len(calls) == 8
    assert out.height == 8
    assert set(out["group_quantity"].to_list()) == {2, 3, 4, 5}
    assert set(out["season_type"].to_list()) == {"Regular Season", "Playoffs"}
    assert out["per_mode"].unique().to_list() == ["Totals"]
    assert out["season"].unique().to_list() == [2024]
    assert out["league_id"].unique().to_list() == ["00"]
    assert calls[0]["season"] == "2023-24"


def _capped_site(monkeypatch, *, drop: int = 0):
    """A fake site with three teams of 3 lineups and a cap of 4 rows, ranking inside each answer."""
    monkeypatch.setattr(leaguedash, "LINEUP_ROW_CAP", 4)
    every = pl.DataFrame(
        {
            "group_id": [f"g{i}" for i in range(9)],
            "team_id": [1, 2, 3] * 3,
            "pts": [90, 80, 70, 60, 50, 40, 30, 20, 10],
            "tov": [9, 8, 7, 6, 5, 4, 3, 2, 1],
        }
    )
    calls: list[dict] = []

    def transport(module: str, fn: str, kwargs: dict):
        calls.append(dict(kwargs))
        team = kwargs.get("team_id_nullable")
        rows = every if team is None else every.filter(pl.col("team_id") == int(team))
        ranked = rows.with_columns(
            pts_rank=pl.col("pts").rank("min", descending=True).cast(pl.Int64),
            tov_rank=pl.col("tov").rank("min").cast(pl.Int64),
        )
        return ranked.head(4) if team is None else ranked.head(3 - drop)

    return transport, calls


def _one_slice(table: str) -> Variant:
    v = next(x for x in variants() if x.table == table)
    return replace(v, season_types=("Regular Season",), row_slices=v.row_slices[:1])


def test_a_capped_lineup_slice_is_refetched_by_team_with_league_ranks(monkeypatch) -> None:
    transport, calls = _capped_site(monkeypatch)
    out = _client(transport).fetch_variant(_one_slice("lineups_base"), 2024).sort("group_id")
    assert [c.get("team_id_nullable") for c in calls] == [None, "1", "2", "3"]
    assert out["group_id"].to_list() == [f"g{i}" for i in range(9)]
    assert out["pts_rank"].to_list() == list(range(1, 10))  # over the league, not within a team
    assert out["tov_rank"].to_list() == list(range(9, 0, -1))  # ranks the other way
    assert not [c for c in out.columns if c.endswith("_site")]


@pytest.mark.parametrize("both_sides", [0, 1])
def test_a_team_over_the_cap_gets_its_cut_lineups_from_date_halves(monkeypatch, both_sides) -> None:
    """Team 1 has 6 lineups and the cap is 5: the least used, g5, is cut off and comes from the halves."""
    monkeypatch.setattr(leaguedash, "LINEUP_ROW_CAP", 5)
    # one line per lineup and day; when both_sides, g5 plays before and after the first split date
    games = pl.DataFrame(
        [
            ("g0", 1, "2023-12-01", 9.0),
            ("g1", 1, "2024-01-20", 8.0),
            ("g2", 1, "2023-12-01", 7.0),
            ("g3", 1, "2024-01-20", 6.0),
            ("g4", 1, "2024-01-02", 2.0),
            ("g5", 1, "2024-01-20", 1.0),
            *[("g5", 1, "2024-01-02", 0.5)] * both_sides,
            ("h0", 2, "2024-01-02", 8.5),
        ],
        schema=["group_id", "team_id", "day", "min"],
        orient="row",
    )
    asked: list[tuple] = []

    def iso(d: str) -> str:
        return f"{d[6:]}-{d[:2]}-{d[3:5]}"

    def transport(module: str, fn: str, kwargs: dict):
        rows, team = games, kwargs.get("team_id_nullable")
        first, last = kwargs.get("date_from_nullable"), kwargs.get("date_to_nullable")
        asked.append((team, first, last))
        if team:
            rows = rows.filter(pl.col("team_id") == int(team))
        if first:
            rows = rows.filter(pl.col("day") >= iso(first))
        if last:
            rows = rows.filter(pl.col("day") <= iso(last))
        out = rows.group_by("group_id", "team_id").agg(pl.col("min").sum())
        out = out.sort("min", descending=True)
        return out.with_columns(
            min_rank=pl.col("min").rank("min", descending=True).cast(pl.Int64)
        ).head(5)

    out = _client(transport).fetch_variant(_one_slice("lineups_base"), 2024).sort("group_id")
    assert out["group_id"].to_list() == ["g0", "g1", "g2", "g3", "g4", "g5", "h0"]
    assert out["min"].to_list() == [9.0, 8.0, 7.0, 6.0, 2.0, 1.0 + 0.5 * both_sides, 8.5]
    assert out["min_rank"].to_list() == [1, 3, 4, 5, 6, 7, 2]
    splits = [a for a in asked if a[1] or a[2]]
    assert len(splits) == 2 + 2 * both_sides  # a lineup on both sides of a date waits for the next one


def test_a_capped_non_lineup_table_is_not_refetched(monkeypatch) -> None:
    transport, calls = _capped_site(monkeypatch)
    _client(transport).fetch_variant(_one_slice("player_stats_base"), 2024)
    assert len(calls) == 1


def test_a_lineup_lost_in_the_team_answers_raises(monkeypatch) -> None:
    transport, _ = _capped_site(monkeypatch, drop=2)  # g3 is in the league answer only
    with pytest.raises(RuntimeError, match="missing from the team answers"):
        _client(transport).fetch_variant(_one_slice("lineups_base"), 2024)


def test_fetch_variant_retries_once_then_raises() -> None:
    boom_once = {"n": 0}

    def flaky(module: str, fn: str, kwargs: dict):
        boom_once["n"] += 1
        if boom_once["n"] == 1:
            raise TimeoutError("transient")
        return pl.DataFrame({"player_id": [1]})

    v = next(x for x in variants() if x.table == "player_bio")
    out = _client(flaky).fetch_variant(v, 2024)
    assert out.height >= 1  # first call retried, rest succeed

    def always(module: str, fn: str, kwargs: dict):
        raise TimeoutError("down")

    with pytest.raises(TimeoutError):
        _client(always).fetch_variant(v, 2024)


def _tagged(df: pl.DataFrame) -> pl.DataFrame:
    return df.with_columns(
        pl.lit(2024).alias("season"),
        pl.lit("00").alias("league_id"),
        pl.lit("Regular Season").alias("season_type"),
    )


def test_build_mega_prefixes_and_left_joins() -> None:
    frames = {
        "player_stats_base": _tagged(
            pl.DataFrame({"player_id": [1, 2], "pts": [30, 20]})
        ),
        "player_stats_advanced": _tagged(
            pl.DataFrame({"player_id": [1], "off_rating": [118.0]})
        ),
        "player_bio": _tagged(
            pl.DataFrame({"player_id": [1, 2], "height": ["6-7", "6-1"]})
        ),
    }
    out = build_mega("player_master", frames)
    assert out is not None
    assert out.height == 2  # spine rows preserved
    assert {"pts", "adv_off_rating", "bio_height"} <= set(out.columns)
    # left join: player 2 has no advanced row -> null
    assert out.filter(pl.col("player_id") == 2)["adv_off_rating"].to_list() == [None]


def test_build_mega_requires_spine() -> None:
    only_adv = {
        "player_stats_advanced": _tagged(pl.DataFrame({"player_id": [1], "x": [1]}))
    }
    assert build_mega("player_master", only_adv) is None


def test_build_mega_lineups_joins_on_group_quantity() -> None:
    def lu(rows: dict) -> pl.DataFrame:
        return _tagged(pl.DataFrame(rows))

    frames = {
        # same group_id under two quantities AND two teams (duo traded
        # together, e.g. Olynyk-Agbaji UTA->TOR) must NOT cross-join
        "lineups_base": lu(
            {
                "group_id": ["g", "g", "g"],
                "team_id": [10, 10, 20],
                "group_quantity": [2, 5, 2],
                "pts": [1, 2, 3],
            }
        ),
        "lineups_advanced": lu(
            {
                "group_id": ["g", "g", "g"],
                "team_id": [10, 10, 20],
                "group_quantity": [2, 5, 2],
                "pace": [99.0, 101.0, 95.0],
            }
        ),
    }
    out = build_mega("lineups_master", frames)
    assert out is not None
    assert out.height == 3  # no join inflation: team_id is a lineup key
    two = out.filter((pl.col("group_quantity") == 2) & (pl.col("team_id") == 10))
    assert two["adv_pace"].to_list() == [99.0]


def test_build_megas_assemble_from_disk_state(tmp_path) -> None:
    # a re-run whose scrapes ALL fail must still rebuild full-width megas
    # from the prior run's on-disk granular files (convergent, no downgrade)
    from nba_data_build.leaguedash_cli import build

    tag_dir = tmp_path / "nba_stats_leaguedash"
    tag_dir.mkdir(parents=True)
    _tagged(pl.DataFrame({"player_id": [1], "pts": [30]})).write_parquet(
        tag_dir / "player_stats_base_2024.parquet"
    )
    _tagged(pl.DataFrame({"player_id": [1], "off_rating": [118.0]})).write_parquet(
        tag_dir / "player_stats_advanced_2024.parquet"
    )

    def always_fail(module: str, fn: str, kwargs: dict):
        raise TimeoutError("down")

    written = build([2024], tmp_path, client=_client(always_fail))
    assert written == {"nba_stats_leaguedash/player_master": 1}
    mega = pl.read_parquet(tag_dir / "player_master_2024.parquet")
    assert {"pts", "adv_off_rating"} <= set(mega.columns)


def test_fetch_variant_dict_payload_and_empty() -> None:
    v = Variant(table="x", slug="leaguedashplayerbiostats", entity_key="player_id")
    out = _client(
        lambda m, f, k: {"SetA": pl.DataFrame({"player_id": [1]})}
    ).fetch_variant(v, 2024)
    assert out["league_id"].unique().to_list() == ["00"]
    empty = _client(lambda m, f, k: pl.DataFrame()).fetch_variant(v, 2024)
    assert empty.is_empty()


_POOL = [{"ip": "1.2.3.4", "port": 80, "login": "u", "password": "p"}]


def _one_variant(monkeypatch) -> None:
    from nba_data_build import leaguedash_cli

    v = next(x for x in variants() if x.table == "player_stats_base")
    monkeypatch.setattr(leaguedash_cli, "variants", lambda: (v,))


def _strict_env(monkeypatch, transport) -> tuple[list, list]:
    """Patch main's globals; return (load_proxies calls, upload calls)."""
    from nba_data_build import leaguedash_cli

    _one_variant(monkeypatch)
    pool_calls: list = []
    uploads: list = []
    monkeypatch.setattr(leaguedash_cli, "load_proxies", lambda: pool_calls.append(1) or _POOL)
    monkeypatch.setattr(
        leaguedash_cli, "LeagueDashClient", lambda pool, bucket: _client(transport)
    )
    monkeypatch.setattr(
        leaguedash_cli, "upload_artifacts", lambda *a, **k: uploads.append(1) or {"failed": []}
    )
    return pool_calls, uploads


def _always_fail(module: str, fn: str, kwargs: dict):
    raise TimeoutError("down")


def _seed(tmp_path) -> None:
    # a prior night's file: what --publish ships alongside today's (skipped) scrape
    d = tmp_path / "nba_stats_leaguedash"
    d.mkdir(parents=True)
    _tagged(pl.DataFrame({"player_id": [1], "pts": [30]})).write_parquet(
        d / "player_stats_base_2024.parquet"
    )


def test_strict_skip_publishes_then_exits_3(tmp_path, monkeypatch, capsys) -> None:
    # NM-0288: a stats.nba.com timeout skipped tables while the nightly exited 0
    from nba_data_build import leaguedash_cli

    _seed(tmp_path)
    pool_calls, uploads = _strict_env(monkeypatch, _always_fail)
    argv = ["--seasons", "2024", "--out", str(tmp_path), "--publish"]
    assert leaguedash_cli.main([*argv, "--strict"]) == 3
    assert "player_stats_base_2024" in capsys.readouterr().out
    assert pool_calls == [1]  # build() used main's client, not one of its own
    assert uploads == [1]  # 3 comes after the upload: the nightly copies the tree on 3
    # a failed upload is 1 (no tree copy), never 3
    monkeypatch.setattr(leaguedash_cli, "upload_artifacts", lambda *a, **k: {"failed": ["x"]})
    assert leaguedash_cli.main([*argv, "--strict"]) == 1
    # without --strict (the operator backfill) a skip stays best-effort
    monkeypatch.setattr(leaguedash_cli, "upload_artifacts", lambda *a, **k: {"failed": []})
    assert leaguedash_cli.main(argv) == 0


def test_strict_counts_empty_after_data_as_a_skip(tmp_path, monkeypatch) -> None:
    from nba_data_build import leaguedash_cli

    _strict_env(monkeypatch, lambda m, f, k: pl.DataFrame())
    argv = ["--seasons", "2024", "--out", str(tmp_path), "--strict"]
    assert leaguedash_cli.main(argv) == 0  # pre-tip-off: no prior file, empty is fine
    _seed(tmp_path)
    assert leaguedash_cli.main(argv) == 3  # had rows before: empty now is an outage


def test_strict_refuses_to_scrape_without_a_proxy_pool(tmp_path, monkeypatch) -> None:
    from nba_data_build import leaguedash_cli

    def no_build(*a, **k):
        raise AssertionError("scraped stats.nba.com with no proxy pool")

    monkeypatch.setattr(leaguedash_cli, "load_proxies", lambda: [])
    monkeypatch.setattr(leaguedash_cli, "build", no_build)
    assert leaguedash_cli.main(["--seasons", "2024", "--out", str(tmp_path), "--strict"]) == 1


def test_a_vanished_slice_keeps_its_prior_rows_and_fails_strict(
    tmp_path, monkeypatch, capsys
) -> None:
    # NM-0377: one empty (season_type, group_quantity) answer overwrote the prior
    # file with a narrower table, and the run exited 0
    from nba_data_build import leaguedash_cli

    night = {"empty": set(), "pts": 10}

    def transport(module: str, fn: str, kwargs: dict):
        key = (kwargs["season_type_all_star"], str(kwargs["group_quantity"]))
        if key in night["empty"]:
            return pl.DataFrame()
        return pl.DataFrame({"group_id": ["-1-2-"], "team_id": [1], "pts": [night["pts"]]})

    _strict_env(monkeypatch, transport)
    v = next(x for x in variants() if x.table == "lineups_base")
    monkeypatch.setattr(leaguedash_cli, "variants", lambda: (v,))
    argv = ["--seasons", "2024", "--out", str(tmp_path), "--publish", "--strict"]
    path = tmp_path / "nba_stats_leaguedash" / "lineups_base_2024.parquet"

    def points() -> dict:
        rows = pl.read_parquet(path).select("season_type", "group_quantity", "pts").rows()
        assert len(rows) == len({r[:2] for r in rows})  # a kept slice is never doubled
        return {r[:2]: r[2] for r in rows}

    # first night, playoffs not started: a slice nobody had yet is not a loss
    night["empty"] = {("Playoffs", q) for q in "2345"}
    assert leaguedash_cli.main(argv) == 0
    assert len(points()) == 4
    night["empty"] = set()
    assert leaguedash_cli.main(argv) == 0
    assert len(points()) == 8

    night.update(empty={("Playoffs", "5"), ("Regular Season", "2")}, pts=20)
    for _ in range(2):  # the kept rows are the next night's prior: it keeps failing
        assert leaguedash_cli.main(argv) == 3
        assert "lineups_base_2024[Playoffs/5, Regular Season/2]" in capsys.readouterr().out
        got = points()
        assert len(got) == 8
        assert got[("Playoffs", 5)] == got[("Regular Season", 2)] == 10  # yesterday's
        assert got[("Playoffs", 4)] == 20  # today's
    assert pl.read_parquet(path)["group_quantity"].dtype == pl.Int32

    night["empty"] = set()
    assert leaguedash_cli.main(argv) == 0
    assert set(points().values()) == {20}


def test_a_vanished_season_type_is_kept_without_row_slices(tmp_path) -> None:
    from nba_data_build.leaguedash_cli import _keep_vanished_slices

    v = next(x for x in variants() if x.table == "player_stats_base")
    rs = _tagged(pl.DataFrame({"player_id": [1], "pts": [30]}))
    po = rs.with_columns(pl.lit("Playoffs").alias("season_type"))
    prior = tmp_path / "player_stats_base_2024.parquet"
    pl.concat([rs, po]).write_parquet(prior)
    df, lost = _keep_vanished_slices(rs, prior, v)
    assert lost == ["Playoffs"]
    assert sorted(df["season_type"].to_list()) == ["Playoffs", "Regular Season"]
    prior.write_bytes(b"PAR1 truncated")
    df, lost = _keep_vanished_slices(rs, prior, v)
    assert lost == ["prior file unreadable"]
    assert df.equals(rs)


def test_young_lineup_tables_are_kept_and_old_ones_refetched(tmp_path) -> None:
    from nba_data_build.leaguedash_cli import build

    fetched: list[str] = []

    class Client:
        def fetch_variant(self, v, season):
            fetched.append(v.table)
            return pl.DataFrame({"group_id": ["g"], "team_id": [1], "season_type": ["x"]})

    root = tmp_path / "nba_stats_leaguedash"
    root.mkdir()
    for table, days in (("lineups_base", 1), ("lineups_misc", 7)):
        path = root / f"{table}_2024.parquet"
        pl.DataFrame({"group_id": ["old"]}).write_parquet(path)
        os.utime(path, (time.time() - days * 86400,) * 2)
    build([2024], tmp_path, client=Client(), lineups_max_age_days=6.5)
    assert "lineups_base" not in fetched  # a day old
    # old, absent, and not a lineup
    assert {"lineups_misc", "lineups_advanced", "player_stats_base"} <= set(fetched)
