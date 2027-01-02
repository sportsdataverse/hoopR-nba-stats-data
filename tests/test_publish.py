import subprocess
from pathlib import Path

import pytest
from nba_data_build.publish import plan_uploads, published_seasons, upload_artifacts

#: release metadata sidecars -- asserted separately, not a data asset
SIDECARS = ("timestamp.", "package_function.")


def _mk(tmp_path):
    d = tmp_path / "rapm"
    d.mkdir()
    (d / "nba_rapm_2023.parquet").write_bytes(b"x")
    (d / "nba_rapm_2024.parquet").write_bytes(b"y")
    return d


def test_plan_uploads_finds_parquet(tmp_path):
    d = _mk(tmp_path)
    assert sorted(p.name for p in plan_uploads(d)) == [
        "nba_rapm_2023.parquet",
        "nba_rapm_2024.parquet",
    ]


def test_upload_creates_release_when_missing_then_uploads(tmp_path):
    d = _mk(tmp_path)
    calls = []
    res = upload_artifacts(
        d,
        tag="nba_stats_rapm",
        repo="sportsdataverse/sportsdataverse-data",
        runner=lambda args: calls.append(args),
        exists_check=lambda t, r: False,
    )
    # one 'release create' then one 'release upload --clobber' per file
    assert calls[0][:2] == ["release", "create"] and "nba_stats_rapm" in calls[0]
    uploads = [
        c
        for c in calls
        if c[:2] == ["release", "upload"] and not Path(c[3]).name.startswith(SIDECARS)
    ]
    assert len(uploads) == 2 and all("--clobber" in c for c in uploads)
    assert res["uploaded"] == 2


def test_upload_skips_create_when_release_exists(tmp_path):
    d = _mk(tmp_path)
    calls = []
    upload_artifacts(
        d,
        tag="nba_stats_rapm",
        repo="r/r",
        runner=lambda args: calls.append(args),
        exists_check=lambda t, r: True,
    )
    assert not any(c[:2] == ["release", "create"] for c in calls)


def test_dry_run_uploads_nothing(tmp_path):
    d = _mk(tmp_path)
    calls = []
    res = upload_artifacts(
        d,
        tag="t",
        repo="r/r",
        dry_run=True,
        runner=lambda args: calls.append(args),
        exists_check=lambda t, r: True,
    )
    assert calls == [] and res["uploaded"] == 0


def test_plan_uploads_pattern_selects_non_parquet(tmp_path):
    d = _mk(tmp_path)
    (d / "nba_player_impact_card.json").write_text("{}")
    names = [p.name for p in plan_uploads(d, pattern="*_card.json")]
    assert names == ["nba_player_impact_card.json"]


def test_plan_uploads_pattern_ignores_season_scoping(tmp_path):
    """Season scoping only applies to the default parquet pattern."""
    d = _mk(tmp_path)
    (d / "nba_player_impact_card.json").write_text("{}")
    names = [p.name for p in plan_uploads(d, seasons=[2023], pattern="*_card.json")]
    assert names == ["nba_player_impact_card.json"]


def test_name_prefix_narrows_either_selection(tmp_path):
    d = _mk(tmp_path)
    names = sorted(p.name for p in plan_uploads(d))
    first = names[0]
    assert [p.name for p in plan_uploads(d, name_prefix=first)] == [first]
    assert plan_uploads(d, name_prefix="no_such_family") == []
    (d / "nba_player_impact_card.json").write_text("{}")
    assert plan_uploads(d, pattern="*.json", name_prefix="other") == []
    calls = []
    res = upload_artifacts(
        d,
        tag="t",
        repo="r/r",
        name_prefix=first,
        runner=lambda args: calls.append(args),
        exists_check=lambda t, r: True,
    )
    assert res["files"] == [first] and res["uploaded"] == 1
    sent = [Path(c[3]).name for c in calls if c[:2] == ["release", "upload"]]
    assert [n for n in sent if not n.startswith(SIDECARS)] == [first]


def test_upload_notes_used_on_release_create(tmp_path):
    d = _mk(tmp_path)
    calls = []
    upload_artifacts(
        d,
        tag="nba_player_impact",
        repo="r/r",
        notes="custom release body",
        runner=lambda args: calls.append(args),
        exists_check=lambda t, r: False,
    )
    create = next(c for c in calls if c[:2] == ["release", "create"])
    assert create[create.index("--notes") + 1] == "custom release body"


def test_plan_uploads_exts_default_is_parquet_only(tmp_path):
    """The v3/modeling callers pass no exts and MUST stay parquet-only."""
    d = tmp_path / "t"
    d.mkdir()
    for n in ("x_2025.parquet", "x_2025.rds", "x_2025.csv"):
        (d / n).write_bytes(b"x")
    assert sorted(p.name for p in plan_uploads(d, [2025])) == ["x_2025.parquet"]


def test_plan_uploads_three_exts_season_scoped(tmp_path):
    """The reshaper opts into parquet+rds+csv; season scoping applies to every ext.

    Regression guard: the first NBA reshaper publish shipped parquet only because
    publish.py defaulted to parquet, so hoopR::load_nba_*() (which reads the .rds)
    had nothing to load.
    """
    d = tmp_path / "t"
    d.mkdir()
    for s in (2024, 2025):
        for ext in ("parquet", "rds", "csv"):
            (d / f"x_{s}.{ext}").write_bytes(b"x")
    got = sorted(p.name for p in plan_uploads(d, [2025], exts=("parquet", "rds", "csv")))
    assert got == ["x_2025.csv", "x_2025.parquet", "x_2025.rds"], "3 exts, 2025 only"


def test_published_seasons_parses_asset_names():
    fake = "nba_rapm_2021.parquet\nnba_rapm_2023.parquet\nother.txt\n"
    assert published_seasons("nba_stats_rapm", "r/r", runner=lambda args: fake) == {
        2021,
        2023,
    }


def test_published_seasons_returns_empty_when_release_absent():
    """A CalledProcessError whose stderr says 'release not found' -> empty set (first-run scenario)."""

    def runner_missing(args: list[str]) -> str:
        raise subprocess.CalledProcessError(1, "gh", stderr="release not found")

    assert published_seasons("nba_stats_rapm", "r/r", runner=runner_missing) == set()


def test_published_seasons_reraises_on_auth_failure():
    """A CalledProcessError for auth / permission errors must propagate, not silently return empty."""

    def runner_auth_fail(args: list[str]) -> str:
        raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 401: Bad credentials")

    with pytest.raises(subprocess.CalledProcessError):
        published_seasons("nba_stats_rapm", "r/r", runner=runner_auth_fail)


def test_upload_skips_assets_whose_digest_matches_the_release(tmp_path):
    """One listing call per tag; an unchanged asset costs no upload and no stamp."""
    import hashlib

    d = _mk(tmp_path)
    same = "sha256:" + hashlib.sha256(b"x").hexdigest()  # nba_rapm_2023 unchanged
    remote = {"nba_rapm_2023.parquet": same, "nba_rapm_2024.parquet": "sha256:stale"}
    calls = []

    def runner(args):
        calls.append(args)
        if args[0] == "api":
            return "".join(f"{k}\t{v}\n" for k, v in remote.items())
        return ""

    res = upload_artifacts(d, tag="nba_stats_rapm", repo="r/r", runner=runner)
    assert sum(c[0] == "api" for c in calls) == 1
    assert not any(c[:2] == ["release", "create"] for c in calls)
    data = [
        c
        for c in calls
        if c[:2] == ["release", "upload"] and not Path(c[3]).name.startswith(SIDECARS)
    ]
    assert [Path(c[3]).name for c in data] == ["nba_rapm_2024.parquet"]
    assert res["skipped"] == ["nba_rapm_2023.parquet"] and res["uploaded"] == 1

    calls.clear()
    remote["nba_rapm_2024.parquet"] = "sha256:" + hashlib.sha256(b"y").hexdigest()
    res = upload_artifacts(d, tag="nba_stats_rapm", repo="r/r", runner=runner)
    assert res["uploaded"] == 0 and [c[0] for c in calls] == ["api"]  # no stamp either


def test_upload_creates_release_on_404_listing(tmp_path):
    d = _mk(tmp_path)
    calls = []

    def runner(args):
        calls.append(args)
        if args[0] == "api":
            raise subprocess.CalledProcessError(1, args, stderr="gh: Not Found (HTTP 404)")
        return ""

    upload_artifacts(d, tag="nba_stats_rapm", repo="r/r", runner=runner)
    assert calls[1][:2] == ["release", "create"]


def test_upload_listing_auth_failure_surfaces(tmp_path):
    def runner(args):
        raise subprocess.CalledProcessError(1, args, stderr="HTTP 401: Bad credentials")

    with pytest.raises(subprocess.CalledProcessError):
        upload_artifacts(_mk(tmp_path), tag="t", repo="r/r", runner=runner)


def test_unchanged_stem_skipped_whole_despite_rds_timestamp(tmp_path):
    """nightly_nba_impact publishes parquet+rds+csv; the rds re-stamps every build."""
    import hashlib

    for ext, body in (("parquet", b"p"), ("csv", b"c"), ("rds", b"r-new-stamp")):
        (tmp_path / f"m_2026.{ext}").write_bytes(body)
    pq = "sha256:" + hashlib.sha256(b"p").hexdigest()
    csv = "sha256:" + hashlib.sha256(b"c").hexdigest()
    calls = []

    def runner(args):
        calls.append(args)
        if args[0] == "api":
            return f"m_2026.parquet\t{pq}\nm_2026.csv\t{csv}\nm_2026.rds\tsha256:y\n"
        return ""

    exts = ("parquet", "rds", "csv")
    res = upload_artifacts(tmp_path, tag="t", repo="r/r", exts=exts, runner=runner)
    assert [c[0] for c in calls] == ["api"] and res["uploaded"] == 0

    calls.clear()  # parquet changed: siblings first, parquet last
    (tmp_path / "m_2026.parquet").write_bytes(b"p2")
    (tmp_path / "m_2026.csv").write_bytes(b"c2")
    upload_artifacts(tmp_path, tag="t", repo="r/r", exts=exts, runner=runner)
    data = [Path(c[3]).name for c in calls if c[:2] == ["release", "upload"]][:3]
    assert data == ["m_2026.csv", "m_2026.rds", "m_2026.parquet"]


def test_failed_sibling_holds_the_parquet_back(tmp_path):
    for ext in ("parquet", "rds"):
        (tmp_path / f"m_2026.{ext}").write_bytes(b"x")
    calls = []

    def runner(args):
        calls.append(args)
        if args[0] == "api":
            return ""
        if args[3].endswith(".rds"):
            raise subprocess.CalledProcessError(1, args, stderr="boom")
        return ""

    res = upload_artifacts(tmp_path, tag="t", repo="r/r", exts=("parquet", "rds"), runner=runner)
    assert sorted(res["failed"]) == ["m_2026.parquet", "m_2026.rds"]
    assert not any(c[3].endswith(".parquet") for c in calls if c[:2] == ["release", "upload"])


def test_partial_upload_is_repaired_when_the_release_parquet_is_rebuilt(tmp_path):
    """csv uploaded B, rds failed, parquet held at A; a rebuild of A must not skip the stem."""
    import hashlib

    for ext, body in (("parquet", b"A"), ("csv", b"cA"), ("rds", b"rA-stamp2")):
        (tmp_path / f"m_2026.{ext}").write_bytes(body)
    digest = lambda b: "sha256:" + hashlib.sha256(b).hexdigest()  # noqa: E731
    remote = {"m_2026.parquet": digest(b"A"), "m_2026.csv": digest(b"cB"), "m_2026.rds": "sha256:r"}
    calls = []

    def runner(args):
        calls.append(args)
        if args[0] == "api":
            return "".join(f"{k}\t{v}\n" for k, v in remote.items())
        return ""

    upload_artifacts(tmp_path, tag="t", repo="r/r", exts=("parquet", "rds", "csv"), runner=runner)
    data = [Path(c[3]).name for c in calls if c[:2] == ["release", "upload"]][:3]
    assert data == ["m_2026.csv", "m_2026.rds", "m_2026.parquet"]


@pytest.mark.parametrize("csv", ["csv", "csv.gz"])
def test_first_failure_stops_the_stem(tmp_path, csv):
    for ext in ("parquet", "rds", csv):
        (tmp_path / f"m_2026.{ext}").write_bytes(b"x")
    calls = []

    def runner(args):
        calls.append(args)
        if args[0] == "api":
            return ""
        if args[3].endswith(csv):
            raise subprocess.CalledProcessError(1, args, stderr="boom")
        return ""

    res = upload_artifacts(
        tmp_path, tag="t", repo="r/r", exts=("parquet", "rds", csv), runner=runner
    )
    assert sorted(res["failed"]) == [f"m_2026.{csv}", "m_2026.parquet", "m_2026.rds"]
    assert [Path(c[3]).name for c in calls if c[:2] == ["release", "upload"]] == [f"m_2026.{csv}"]


@pytest.mark.parametrize("deletable", [True, False])
def test_half_uploaded_asset_is_cleared_and_uploaded_again(tmp_path, deletable):
    """2026-12-22, nba_player_impact_2008.rds: a dropped upload left asset 923654955 in
    state ``starter``, which the release object omits, so 2008 kept its old parquet."""
    for ext in ("parquet", "rds"):
        (tmp_path / f"m_2008.{ext}").write_bytes(b"x")
    stuck = {"923654955": "m_2008.rds", "923654956": "m_2009.rds"}
    calls = []

    def runner(args):
        calls.append(args)
        if "DELETE" in args:
            if not deletable:
                raise subprocess.CalledProcessError(1, args, stderr="HTTP 403")
            del stuck[args[-1].rsplit("/", 1)[1]]
        elif args[-1] == ".id":
            return "357060675\n"
        elif "--paginate" in args:
            return "".join(f"{i}\t{n}\n" for i, n in stuck.items())
        elif args[0] == "release" and Path(args[3]).name in stuck.values():
            raise subprocess.CalledProcessError(1, args, stderr="already_exists")
        return ""

    res = upload_artifacts(tmp_path, tag="t", repo="r/r", exts=("parquet", "rds"), runner=runner)
    assert res["failed"] == ([] if deletable else ["m_2008.rds", "m_2008.parquet"])
    assert "923654956" in stuck  # another season's asset is not this upload's to delete
    assert sum(Path(c[3]).name == "m_2008.rds" for c in calls if c[0] == "release") == 1 + deletable


@pytest.mark.parametrize(
    "answer, seasons",
    [
        ("gh: Not Found (HTTP 404)", set()),
        ("gh: API rate limit exceeded (HTTP 403)", None),
        ("", None),
        ("gh missed the tag, but the release exists", None),
        ("release lookup timed out", None),
    ],
)
def test_release_not_found_is_believed_only_after_a_404(monkeypatch, capsys, answer, seasons):
    """At the request limit gh says "release not found" of a release that exists."""
    from nba_data_build import publish

    asked = []

    def run(cmd, **kwargs):
        asked.append(cmd)
        if cmd[1] == "api":
            if "timed out" in answer:
                raise subprocess.TimeoutExpired(cmd, 60)
            return subprocess.CompletedProcess(cmd, 0 if "exists" in answer else 1, "", answer)
        raise subprocess.CalledProcessError(1, cmd, "", "release not found")

    monkeypatch.setattr(publish.subprocess, "run", run)
    if seasons is None:  # unknown is not "nothing published": that would recompile every season
        with pytest.raises(subprocess.CalledProcessError) as e:
            publish.published_seasons("t", "o/r")
        assert e.value.stderr == (answer or "gh failed without a reason")
        assert e.value.stderr in capsys.readouterr().err
    else:
        assert publish.published_seasons("t", "o/r") == seasons
    assert asked[1] == ["gh", "api", "repos/o/r/releases/tags/t", "--silent"]


def test_a_rate_limit_whose_ids_hold_404_is_not_a_missing_release(monkeypatch):
    import subprocess

    import pytest
    from nba_data_build import publish as mod

    err = "gh: API rate limit exceeded for user ID 14043. (HTTP 403)"

    def run(args, **kwargs):
        if kwargs.get("check"):
            raise subprocess.CalledProcessError(1, args, "", err)
        return subprocess.CompletedProcess(args, 1, "", err)

    monkeypatch.setattr(mod.subprocess, "run", run)
    with pytest.raises((RuntimeError, subprocess.CalledProcessError)):
        mod._release_digests("t", "o/r", mod._gh_runner)


@pytest.mark.parametrize(
    "errors, tries, lands",
    [
        (["HTTP 500"] * 3, 3, False),
        (["HTTP 502", None], 2, True),
        (["gh: API rate limit exceeded for user ID 1. (HTTP 403)"], 1, False),
    ],
)
def test_only_a_server_error_repeats_an_upload(tmp_path, monkeypatch, errors, tries, lands):
    """--clobber deletes first: on 2026-12-31 one 500 left a WNBA file off its release."""
    from nba_data_build import publish

    (tmp_path / "m_2026.rds").write_bytes(b"x")
    answers, asked, slept = iter(errors), [], []
    monkeypatch.setattr(publish.time, "sleep", slept.append)

    def runner(args):
        if args[:2] == ["release", "upload"] and args[3].endswith("m_2026.rds"):
            asked.append(args)
            if error := next(answers):
                raise subprocess.CalledProcessError(1, args, stderr=error)
        return ""

    res = upload_artifacts(tmp_path, tag="t", repo="r/r", exts=("rds",), runner=runner)
    assert res["failed"] == ([] if lands else ["m_2026.rds"])
    assert asked == [asked[0]] * tries
    assert slept == list(publish._UPLOAD_RETRY_WAITS)[: tries - 1]


def test_a_server_error_on_a_stamp_file_repeats_it_too(tmp_path, monkeypatch):
    """2026-12-31: a 500 on timestamp.txt failed a run whose nba_stats_injury_report data had landed."""
    from nba_data_build import publish

    (tmp_path / "m_2026.rds").write_bytes(b"x")
    stamps, landed = [], []
    monkeypatch.setattr(publish.time, "sleep", lambda s: None)

    def runner(args):
        if args[:2] == ["release", "upload"]:
            name = args[3].rsplit("/", 1)[-1]
            if name == "timestamp.txt":
                stamps.append(args)
                if len(stamps) == 1:
                    raise subprocess.CalledProcessError(1, args, stderr="HTTP 500")
            landed.append(name)
        return ""

    res = upload_artifacts(tmp_path, tag="t", repo="r/r", exts=("rds",), runner=runner)
    assert res["uploaded"] == 1 and res["failed"] == []
    assert stamps == [stamps[0]] * 2
    assert sorted(landed) == ["m_2026.rds", "timestamp.json", "timestamp.txt"]
