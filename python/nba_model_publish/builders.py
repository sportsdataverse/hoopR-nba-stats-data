"""Build the consolidated per-season NBA player-impact table.

One ``nba_player_impact_{season}.parquet`` per season, one row per
player-season-season_type (Regular Season + Playoffs; PlayIn excluded),
joining the sdv-py NBA model-zoo outputs on ``player_id``:

* RAPM (``nba_rapm``) — the anchor population: every player with possession
  lineup data that season.
* adj-RAPM (``nba_adj_rapm``) — cross-season prior = the possession-weighted
  **blend of the previous season's Regular Season + Playoffs SPM**
  (``_blend_by_poss`` over ``AdjRapmModel.from_spm``), threaded
  earliest-to-latest; the first season of an invocation gets an empty prior.
  Within a season, the Playoffs pass instead takes **that same season's
  Regular Season SPM** as its prior -- the anchor that makes a ~15-game
  playoff sample usable at all.
* SPM (``train_spm`` + ``nba_spm``) — coefficients are fitted **once per
  season, on the Regular Season** box features + RAPM target, and reused for
  the Playoffs pass (re-fitting on a ~15-game playoff sample would train
  noise on noise); a season's Regular Season output never depends on which
  other seasons the invocation happened to include.
* BPM 2.0 (``nba_bpm``) — box logs + listed positions.
* WAR (``nba_war``) — ``pts_per_win`` calibrated per season from the team game
  logs (OLS wins ~ total margin); ``replacement_level`` defaults to ``-2.0``
  per 100 (the basketball-reference VORP convention) because the module
  intentionally ships no invented default.
* DARKO (``nba_darko``) — Kalman forecast off the multi-season RAPM panel
  accumulated **within this invocation**; seasons before the panel has two
  distinct seasons carry null ``boban_*`` columns (BOBAN, renamed from darko_*).

Fidelity note for single-season runs (the nightly cron): pass a few trailing
seasons (e.g. ``--seasons 2021:2025``) — the per-game possession cache makes
prior seasons cheap, and they give adj-RAPM a real prior and DARKO a real
panel. Re-uploading trailing seasons is safe (``--clobber``).

Requires live stats.nba.com access (droplet + proxy host; cloud IPs hang).
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

import polars as pl
from nba_data_build.reshape.io import RDS_CLASS

# nba_rapm is NOT re-exported from the sportsdataverse.nba package (verified on
# main) — it lives in the nba_rapm submodule.
from sportsdataverse._rds import write_rds
from sportsdataverse.errors import RawStoreMissError
from sportsdataverse.nba import (
    AdjRapmModel,
    box_features,
    calibrate_pts_per_win,
    compile_nba_season,
    nba_adj_rapm,
    nba_box_logs,
    nba_bpm,
    nba_player_ages,
    nba_player_identity,
    nba_player_impact_context,
    nba_player_impact_league_averages,
    nba_player_positions,
    nba_raw_store_season_frame,
    nba_spm,
    nba_war,
    train_spm,
)
from sportsdataverse.nba.nba_possessions import _http_get_json, _is_url_root, _resolve_store_root
from sportsdataverse.nba.nba_rapm import RAPM_PENALTY, nba_rapm
from sportsdataverse.nba.nba_stats import (
    nba_stats_leaguedashplayerbiostats,
    nba_stats_leaguegamelog,
    nba_stats_playerindex,
)

from .boban_filter import nba_darko
from .prior_informed import (
    D38_COLUMNS,
    _release_parquet,
    box_prior_columns,
    load_box_prior_models,
    season_bio,
)

#: Zero-arg callable yielding a proxy URL (``RoundRobin.next`` matches this).
ProxyProvider = Callable[[], Optional[str]]

#: basketball-reference VORP replacement level, points per 100 possessions
#: relative to league average. ``nba_war`` requires an explicit value.
DEFAULT_REPLACEMENT_LEVEL = -2.0

#: What the model card says about ``war``.
WAR_NOTE = (
    "sportsdataverse.nba.nba_war on the RAPM rating over (off_poss + def_poss) / 2, each possession "
    "counted once; pts_per_win calibrated ONCE per season from Regular Season team game logs (OLS "
    "wins ~ total margin) and reused for the Playoffs pass; replacement_level = {replacement_level} "
    "per 100 (basketball-reference VORP convention)"
)

_BOBAN_COLS = ["boban_filtered_skill", "boban_projected_rating", "boban_projected_sd"]

#: The ridge penalty behind BOBAN's input: plain RAPM's, on the possessions of both ends. Without it the
#: filter reads RAPM as unshrunken and returns the season's own RAPM (``boban_repair``).
BOBAN_PENALTY = 2 * RAPM_PENALTY["00"]

#: The model card's text on BOBAN.
DARKO_NOTE = (
    "sportsdataverse.nba.nba_darko on a SEASON-GRANULAR panel: one row per player-season whose rating is the "
    "possession-weighted blend of Regular Season + Playoffs plain RAPM (DARKO's aging curve and process "
    "variance are per-season quantities, so playoffs enter as a blend, not a second time step). RAPM is a "
    "ridge rating, so the filter is told the penalty it was fitted at; files published before 2027-01-05 did "
    "not, and their boban_filtered_skill is close to the season's own RAPM. The variances are fitted on the "
    "seasons up to the one rated. DARKO projects the NEXT season, so both season_type rows carry the same "
    "projection; boban_* (renamed from darko_*) columns are null until the panel spans >= 2 seasons"
)

#: Season END year of the first published season: the only one with no earlier season to learn from.
FIRST_SEASON = 1997

#: The published columns the forward carry reads (:func:`carry_forward`).
_CARRY_COLS = ["player_id", "season_type"]
_CARRY_COLS += ["rapm", "off_poss", "def_poss", "ospm", "dspm", "spm", "min"]


def _season_str(year: int) -> str:
    """Season start year -> stats.nba.com season string (2023 -> ``"2023-24"``)."""
    return f"{year}-{(year + 1) % 100:02d}"


def _join_on_player(base: pl.DataFrame, right: pl.DataFrame, name: str) -> pl.DataFrame:
    """Left-join *right* onto *base* on ``player_id`` with the guard rails.

    Asserts join-key dtype agreement (everything in the zoo emits
    ``player_id: Int64``), key uniqueness on the right side, and that the join
    did not change the base height (a duplicate-key explosion or key-dtype
    mismatch would).
    """
    assert right.schema["player_id"] == pl.Int64, (
        f"{name}: player_id dtype {right.schema['player_id']} != Int64"
    )
    assert base.schema["player_id"] == right.schema["player_id"], f"{name}: join-key dtype mismatch"
    assert right["player_id"].n_unique() == right.height, f"{name}: duplicate player_id rows"
    joined = base.join(right, on="player_id", how="left")
    assert joined.height == base.height, (
        f"{name}: join changed height {base.height} -> {joined.height}"
    )
    return joined


def _team_season(team_logs: pl.DataFrame) -> pl.DataFrame:
    """Team game logs -> one row per team-season (``team_id, wins, total_margin``).

    NBA games have no ties, so ``plus_minus > 0`` is a win.
    """
    return team_logs.group_by("team_id").agg(
        (pl.col("plus_minus") > 0).sum().alias("wins"),
        pl.col("plus_minus").sum().alias("total_margin"),
    )


def player_war(rapm: pl.DataFrame, *, replacement_level: float, pts_per_win: float) -> pl.DataFrame:
    """Wins above replacement from a RAPM frame, each possession counted once.

    ``rapm`` is offense plus defense per 100, and a player is on the floor for about 100 possessions of
    each a game. Handing ``nba_war`` their sum counts every one twice and doubles the result, which is
    what the published files held until 2026-12-25 (``war_halving``).
    """
    return nba_war(
        rapm.select("player_id", pl.col("rapm").alias("rating")),
        rapm.select("player_id", ((pl.col("off_poss") + pl.col("def_poss")) / 2).alias("poss")),
        replacement_level=replacement_level,
        pts_per_win=pts_per_win,
    )


def _blend_by_poss(
    rs: pl.DataFrame,
    po: Optional[pl.DataFrame],
    value_cols: list[str],
    weight_col: str,
) -> pl.DataFrame:
    """Possession-weighted combination of a regular-season and playoff frame.

    The ONE forward-carrying rule: both the next season's adj-RAPM prior and the
    DARKO panel row use this. A playoff sample is ~15 games/team, so a straight
    "most recent estimate wins" carry would let a thin sample override a
    1230-game one -- adding playoffs would then DEGRADE every regular-season row.
    Weighting by possessions keeps the full RS sample behind the carried value
    while still letting playoff form move it.

    A player in only one frame keeps that frame's values (not null, not halved).

    Args:
        rs: Regular-season frame; one row per ``player_id``.
        po: Playoff frame, or None/empty -- either returns *rs* untouched.
        value_cols: Columns to weight-average.
        weight_col: Possession-count column; summed in the output.

    Returns:
        One row per ``player_id`` with blended *value_cols* and summed *weight_col*.
    """
    if po is None or po.height == 0:
        return rs

    joined = rs.join(po, on="player_id", how="full", coalesce=True, suffix="_po")
    w_rs = pl.col(weight_col).fill_null(0)
    w_po = pl.col(f"{weight_col}_po").fill_null(0)
    total = w_rs + w_po

    exprs = []
    for c in value_cols:
        v_rs, v_po = pl.col(c), pl.col(f"{c}_po")
        exprs.append(
            pl.when(total == 0)
            .then(v_rs.fill_null(v_po))
            .otherwise((v_rs.fill_null(0) * w_rs + v_po.fill_null(0) * w_po) / total)
            .alias(c)
        )
    exprs.append(total.alias(weight_col))
    return joined.select("player_id", *exprs)


def carry_forward(impact: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """What a season hands the next one: its blended SPM (the adj-RAPM prior) and its BOBAN panel row.

    The one definition of the carry, used on a season just built and on a published season file alike, so a
    one-season build seeded from the release equals the same season inside a full-history build.

    Args:
        impact: One season's impact rows (:data:`_CARRY_COLS`), one row per player and ``season_type``.

    Returns:
        ``(spm, panel)``: ``player_id, ospm, dspm, spm, min`` weighted by minutes over the regular season and
        the playoffs, and ``player_id, rating, weight`` with ``rapm`` weighted by possessions.
    """
    parts = {
        t: impact.filter(pl.col("season_type") == t).sort("player_id")
        for t in ("Regular Season", "Playoffs")
    }

    def pick(t: str, *exprs: Any) -> Optional[pl.DataFrame]:
        f = parts[t].select("player_id", *exprs).drop_nulls()
        return f if f.height else None

    out = []
    for exprs, values, weight in (
        (["ospm", "dspm", "spm", "min"], ["ospm", "dspm", "spm"], "min"),
        (
            [
                pl.col("rapm").alias("rating"),
                (pl.col("off_poss") + pl.col("def_poss")).alias("weight"),
            ],
            ["rating"],
            "weight",
        ),
    ):
        rs = pick("Regular Season", *exprs)
        if rs is None:
            raise ValueError("no regular-season rows to carry forward")
        out.append(_blend_by_poss(rs, pick("Playoffs", *exprs), values, weight).sort("player_id"))
    return out[0], out[1]


def boban_columns(darko: pl.DataFrame, season: int) -> pl.DataFrame:
    """``player_id`` and the published BOBAN columns of the players whose last panel season is ``season``."""
    return darko.filter(pl.col("last_season") == season).select(
        "player_id",
        pl.col("filtered_skill").alias("boban_filtered_skill"),
        pl.col("projected_rating").alias("boban_projected_rating"),
        pl.col("projected_sd").alias("boban_projected_sd"),
    )


def blank_boban_seasons(out_dir: Path, seasons: Sequence[int]) -> list[int]:
    """The built seasons after :data:`FIRST_SEASON` whose file has no BOBAN value at all."""
    return [
        s
        for s in sorted(seasons)
        if s > FIRST_SEASON
        and pl.read_parquet(
            out_dir / f"nba_player_impact_{s}.parquet", columns=["boban_filtered_skill"]
        )["boban_filtered_skill"].is_null().all()
    ]


def published_history(
    before: int,
    *,
    repo: str,
    tag: str,
    read: Callable[[str, str, str], pl.DataFrame] = _release_parquet,
) -> dict[int, pl.DataFrame]:
    """``{season END year: published impact rows}`` for every season before ``before``.

    A season that cannot be read raises: a gap would blank BOBAN and drop the adj-RAPM prior without a word.
    """
    return {
        s: read(repo, tag, f"nba_player_impact_{s}").select(_CARRY_COLS)
        for s in range(FIRST_SEASON, before)
    }


def _write_model_card(
    out_dir: Path,
    results: list[dict],
    *,
    replacement_level: float,
    lineup_source: str,
    season_types: Sequence[str],
) -> Path:
    from sportsdataverse.nba.nba_season_compile import PIPELINE_VERSION

    card = {
        "dataset": "nba_player_impact",
        "description": (
            "Consolidated per-season NBA player-impact table: RAPM, adj-RAPM, "
            "SPM, BPM 2.0, WAR, and DARKO forecasts joined on player_id. One "
            "parquet per season, one row per player-season-season_type. Base "
            "population = players with possession lineup data (RAPM-rated)."
        ),
        "grain": ["player_id", "season", "season_type"],
        "season_types": list(season_types),
        "excluded": (
            "PlayIn -- the NBA exposes PlayIn as a third SeasonType (2020+, "
            "~4-6 games/year). Those games appear in neither season type here."
        ),
        "source": "stats.nba.com (playbyplayv3 / gamerotation / boxscoretraditionalv3 / leaguegamelog / playerindex / leaguedashplayerbiostats)",
        "producer": "hoopR-nba-stats-data/python/nba_model_publish",
        "models": {
            "rapm": "sportsdataverse.nba.nba_rapm (single-season ridge)",
            "adj_rapm": (
                "sportsdataverse.nba.nba_adj_rapm. Within a season, the Playoffs "
                "fit takes that season's Regular Season SPM as its prior -- that "
                "anchor is what makes a ~15-game playoff sample usable. Across "
                "seasons the prior is the possession-weighted blend of the "
                "season's Regular Season + Playoffs SPM, so a thin playoff "
                "sample never overrides a full regular season. A build that "
                "starts after 1997 takes the earlier seasons from the published "
                "files; 1997 has no prior."
            ),
            "spm": (
                "sportsdataverse.nba.train_spm + nba_spm. Coefficients are "
                "trained ONCE per season, on the Regular Season box features + "
                "RAPM target, and reused for the Playoffs pass -- re-fitting on "
                "a ~15-game playoff sample would train noise on noise. Playoff "
                "figures are therefore on the same scale as regular-season ones "
                "but rest on far fewer possessions; treat them as directional."
            ),
            "bpm": "sportsdataverse.nba.nba_bpm (BPM 2.0, season granularity)",
            "war": WAR_NOTE.format(replacement_level=replacement_level),
            "darko": DARKO_NOTE,
            "box_prior_v2": (
                "BB-D38, Regular Season rows only (null on Playoffs rows): o_box_prior / "
                "d_box_prior / box_prior = sportsdataverse.nba.nba_box_prior.apply_box_prior "
                "with the season's walk-forward model (models/box_prior_v2.json, fitted by "
                "sportsdataverse-py tools/fit_box_prior_v2.py on earlier seasons only; "
                "leave-one-season-out through 2005); o_reml_rapm / d_reml_rapm / reml_rapm = "
                "sportsdataverse.nba.nba_reml_rapm(penalty='fixed'): RAPM shrunk toward that "
                "prior at the adjusted-RAPM penalty. Per 100, d positive = good defense."
            ),
        },
        "possession_pipeline_version": PIPELINE_VERSION,
        "lineup_source": lineup_source,
        "seasons": [{"season": r["season"], "rows": r["rows"]} for r in results],
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
    }
    path = out_dir / CARD_NAME
    path.write_text(json.dumps(card, indent=2))
    return path


CARD_NAME = "nba_player_impact_card.json"
#: Card fields that describe ONE season's build; every ``seasons[]`` record carries them.
_CARD_SEASON_STAMP = ("lineup_source", "possession_pipeline_version", "season_types", "generated_at")


def published_model_card(repo: str, tag: str, card_name: str = CARD_NAME) -> Optional[dict]:
    """The model card currently on the release; ``None`` only when it does not exist.

    Any other failure raises (a non-JSON body included): merging onto an unreadable
    base would publish a card that silently dropped every other season. ``card_name``
    defaults to the impact card; the value stages pass their own ``{tag}_card.json``.
    """
    import requests

    r = requests.get(f"https://github.com/{repo}/releases/download/{tag}/{card_name}", timeout=60)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()


def merge_model_card(out_dir: Path, seasons: Sequence[int], base: Optional[dict]) -> Path:
    """Rewrite *out_dir*'s model card as the CANONICAL one: *base* + this publish's seasons.

    Twin of wehoop-wnba-stats-data's ``merge_model_card`` -- change both together.

    Per-season parts take *seasons* from the build and keep every other season from
    *base* (the release card; ``None`` if there is none yet): ``seasons[]`` (rows plus
    the build stamp ``_CARD_SEASON_STAMP``), ``publish_gates.seasons`` and
    ``publish_gates.scale``.

    Global parts -- ``publish_gates`` seasons_gated / summary / checks / oracle, i.e.
    the cross-season yoy, DARKO-forward and oracle floors that only a full-history
    build can compute -- come from the build only when it publishes every season the
    card lists (or there is no base). Otherwise they are kept from *base*, and
    ``publish_gates.full_history_gates_as_of`` names the build that produced them.
    A kept ``r_rapm_yoy`` / ``r_darko_fwd`` for the season before a refreshed one is
    therefore as of that full build. Descriptive fields (models, source, ...) are
    code, so the build's copy wins.

    Raises:
        SystemExit: if a season to publish has no entry in the build's card.
    """
    path = Path(out_dir) / CARD_NAME
    built = json.loads(path.read_text(encoding="utf-8"))
    base = base or {}
    seasons = sorted({int(s) for s in seasons})

    def stamped(card: dict) -> dict[int, dict]:
        top = {k: card.get(k) for k in _CARD_SEASON_STAMP}
        return {int(r["season"]): {"season": int(r["season"]), **top, **r} for r in card.get("seasons", [])}

    fresh = stamped(built)
    missing = [s for s in seasons if s not in fresh]
    if missing:
        raise SystemExit(f"card-merge: no built entry for season(s) {missing} in {path}")
    rows = stamped(base)
    rows.update({s: fresh[s] for s in seasons})
    full = set(rows) == set(seasons)  # this publish covers every season on the card

    bg, ng = base.get("publish_gates") or {}, built.get("publish_gates") or {}
    if full:
        src, as_of = ng, built.get("generated_at")
    else:
        src, as_of = bg, bg.get("full_history_gates_as_of", base.get("generated_at"))
    per = {k: v for k, v in (bg.get("seasons") or {}).items() if int(k) not in seasons}
    per.update({k: v for k, v in (ng.get("seasons") or {}).items() if int(k) in seasons})
    scale = [c for c in bg.get("scale") or [] if int(c["season"]) not in seasons]
    scale += [c for c in ng.get("scale") or [] if int(c["season"]) in seasons]

    card = {**built, "seasons": [rows[s] for s in sorted(rows)]}
    for k in ("lineup_source", "possession_pipeline_version"):
        vals = {json.dumps(r.get(k)) for r in card["seasons"]}
        card[k] = card["seasons"][0].get(k) if len(vals) == 1 else "mixed: see seasons[]"
    card["season_types"] = list(dict.fromkeys(t for r in card["seasons"] for t in r.get("season_types") or []))
    card["publish_gates"] = {
        **{k: v for k, v in src.items() if k not in ("seasons", "scale")},
        "full_history_gates_as_of": as_of,
        "seasons": dict(sorted(per.items(), key=lambda kv: int(kv[0]))),
        "scale": sorted(scale, key=lambda c: int(c["season"])),
    }
    path.write_text(json.dumps(card, indent=2), encoding="utf-8")
    gated = card["publish_gates"].get("seasons_gated") or ["-"]
    print(
        f"card-merge: {len(rows)} seasons {min(rows)}..{max(rows)}; refreshed {seasons}; "
        f"full-history gates {'REPLACED by this build' if full else 'kept from the release'} "
        f"(as of {as_of}, gated {gated[0]}..{gated[-1]}) -> {path}"
    )
    return path


def _store_only(
    endpoint: str, raw_store_dir: str, label: str = "spm-coefficients"
) -> Callable[..., Any]:
    """Store-backed season fetch that RAISES on a miss — offline by contract.

    ``_store_backed`` falls through to the live API on a miss, which is right for
    a build that may legitimately need a season the store lacks. The sidecar
    refit is a documentation/verification path over ALREADY-published seasons:
    a miss there means the store is incomplete, and silently going live would
    both hit a host that hangs on datacenter IPs and make the artifact
    irreproducible. Fail loudly instead.
    """

    def _f(*args: Any, **kwargs: Any) -> Any:
        variant = _store_variant(endpoint, kwargs)
        season = _season_store_year(kwargs.get("season"))
        frame = (
            nba_raw_store_season_frame(
                endpoint, season, variant or None, raw_store_dir=raw_store_dir
            )
            if variant is not None and season is not None
            else None
        )
        if frame is None:
            raise SystemExit(
                f"{label}: {endpoint} season={kwargs.get('season')!r} "
                f"variant={variant!r} is not in the raw store ({raw_store_dir}) — "
                "this path is offline by contract; capture the season first"
            )
        return frame

    return _f


#: Additive per-retrain sidecar: the fitted SPM coefficient vectors (one record
#: per season) that the release otherwise left inside the build directory.
SPM_SIDECAR_NAME = "nba_player_impact_spm_coefficients.json"


def spm_coefficient_record(
    season_end: int,
    coef,
    box_features_frame: pl.DataFrame,
    spm: pl.DataFrame,
    rapm: pl.DataFrame,
) -> dict:
    """One sidecar record: the fitted vectors plus how well they fit their own target.

    ``feature_sd`` is the fit population's per-100 standard deviation for each
    feature, so a reader can rank features by ``|coef| * sd`` (points per 100
    per 1-SD move) instead of by raw coefficient magnitude, which is only
    comparable when the features share a scale.

    The record always carries every key the sidecar documents, including the two
    ``reproduces_published_spm_*`` fields — null here, filled in by
    :func:`spm_coefficients_from_frames`. A record shape that varied by which code
    path wrote it would let the next publish replace the documented artifact with a
    different schema.
    """
    import inspect

    # Read the ridge alpha off the REAL fitter's signature, not this module's
    # (possibly stubbed) name, so the record always states the alpha the
    # published coefficients were actually fit with.
    from sportsdataverse.nba.nba_spm import train_spm as _fitter

    fit = spm.join(rapm.select("player_id", "rapm"), on="player_id", how="inner").drop_nulls(
        ["spm", "rapm"]
    )
    r = fit.select(pl.corr("spm", "rapm")).item() if fit.height >= 3 else None
    mae = fit.select((pl.col("spm") - pl.col("rapm")).abs().mean()).item() if fit.height else None
    sd = box_features_frame.select(coef.feature_names).std().row(0)
    return {
        "season": int(season_end),
        "fit_on": "Regular Season",
        "n_players_fit": int(fit.height),
        "ridge_alpha": float(inspect.signature(_fitter).parameters["alpha"].default),
        "feature_names": list(coef.feature_names),
        "feature_sd": [None if v is None else float(v) for v in sd],
        "o_coef": [float(v) for v in coef.o_coef],
        "d_coef": [float(v) for v in coef.d_coef],
        "o_intercept": float(coef.o_intercept),
        "d_intercept": float(coef.d_intercept),
        "train_r_spm_vs_rapm": None if r is None else float(r),
        "train_mae_spm_vs_rapm": None if mae is None else float(mae),
        # Declared on EVERY record so the published sidecar has ONE schema whichever
        # path wrote it. They are populated only by spm_coefficients_from_frames, which
        # refits against an already-published season and can therefore check itself;
        # on the build path these coefficients ARE the release being produced, so there
        # is nothing yet to reproduce and null means "check not applicable", never "check
        # passed". A reader must treat null as unverified.
        "reproduces_published_spm_r": None,
        "reproduces_published_spm_max_abs_diff": None,
    }


def write_spm_coefficients(
    out_dir: Path, records: Sequence[dict], *, name: str = SPM_SIDECAR_NAME
) -> Path:
    """Write the SPM coefficient sidecar (additive; never rewrites a data column)."""
    path = Path(out_dir) / name
    path.write_text(
        json.dumps(
            {
                "dataset": "nba_player_impact",
                "artifact": "spm_coefficients",
                "description": (
                    "Fitted SPM coefficient vectors, one record per season. Offense/defense "
                    "ridge coefficients over the per-100 box features, with the fit "
                    "population's feature SDs so importance can be read as |coef| * sd."
                ),
                "model": "sportsdataverse.nba.train_spm (Ridge, fit ONCE per season on Regular Season box features + that season's RAPM target)",
                "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
                "seasons": sorted(int(r["season"]) for r in records),
                "records": sorted(records, key=lambda r: r["season"]),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return path


def merge_spm_coefficients(out_dir: Path, seasons: Sequence[int], base: Optional[dict]) -> Path:
    """Rewrite *out_dir*'s sidecar as the CANONICAL one: *base* + this publish's seasons.

    Twin of wehoop-wnba-stats-data's ``merge_spm_coefficients`` (5f5d625) -- change
    both together. The release asset holds one record per PUBLISHED season (the fit
    behind that season's published ``spm``); a build's own sidecar holds only what
    it built, so uploading it as-is would replace the 1997-... history with that
    build. Start from *base* (the published sidecar, ``None`` if there is none yet)
    and overlay only *seasons* from the build; every other record stays.

    Raises:
        SystemExit: if a season to publish has no record in the build's sidecar.
    """
    path = Path(out_dir) / SPM_SIDECAR_NAME
    built = {int(r["season"]): r for r in json.loads(path.read_text(encoding="utf-8"))["records"]}
    seasons = sorted({int(s) for s in seasons})
    missing = [s for s in seasons if s not in built]
    if missing:
        raise SystemExit(f"spm-merge: no built record for season(s) {missing} in {path}")
    merged = {int(r["season"]): r for r in (base or {}).get("records") or []}
    merged.update({s: built[s] for s in seasons})
    write_spm_coefficients(out_dir, list(merged.values()))
    print(
        f"spm-merge: {len(merged)} seasons {min(merged)}..{max(merged)}; refreshed {seasons} "
        f"onto the {'published' if base else 'empty (404)'} sidecar -> {path}"
    )
    return path


def published_spm_coefficients(repo: str, tag: str) -> Optional[dict]:
    """The sidecar currently on the release; ``None`` only when it does not exist.

    Any other failure raises: merging onto an unreadable base would publish a
    sidecar that silently dropped every other season.
    """
    import requests

    r = requests.get(f"https://github.com/{repo}/releases/download/{tag}/{SPM_SIDECAR_NAME}", timeout=60)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()


def spm_coefficients_from_frames(
    frames: dict,
    *,
    raw_store_dir: str,
    season_types: Sequence[str] = ("Regular Season",),
) -> list[dict]:
    """Refit the sidecar records from published impact frames + the committed raw store.

    The build fits SPM on ``(box_features, that season's RAPM)`` — both of which a
    published season already pins: ``o_rapm``/``d_rapm`` ARE the fit target, and the
    box logs come from the same committed capture. So this reproduces the published
    coefficients without recompiling possessions, and each record carries
    ``reproduces_published_spm_r`` / ``_max_abs_diff`` proving it did (a refit that
    did NOT reproduce the release would show up there rather than pass silently).
    """
    fetch = _store_only("leaguegamelog", raw_store_dir)
    out: list[dict] = []
    for season_end in sorted(frames):
        rs = frames[season_end].filter(pl.col("season_type") == season_types[0])
        if rs.height == 0:
            continue
        logs = nba_box_logs(_season_str(season_end - 1), season_type=season_types[0], fetch=fetch)
        bf = box_features(logs["player"], logs["team"])
        coef = train_spm(bf, rs.select("player_id", "o_rapm", "d_rapm"))
        spm = nba_spm(bf, coef)
        rec = spm_coefficient_record(season_end, coef, bf, spm, rs.select("player_id", "rapm"))
        check = spm.join(
            rs.select("player_id", pl.col("spm").alias("published_spm")),
            on="player_id",
            how="inner",
        ).drop_nulls()
        rec["reproduces_published_spm_r"] = (
            float(check.select(pl.corr("spm", "published_spm")).item())
            if check.height >= 3
            else None
        )
        rec["reproduces_published_spm_max_abs_diff"] = (
            float(check.select((pl.col("spm") - pl.col("published_spm")).abs().max()).item())
            if check.height
            else None
        )
        out.append(rec)
    return out


def _proxied(wrapper: Callable[..., Any], provider: Optional[ProxyProvider]) -> Callable[..., Any]:
    """Wrap an ``nba_stats_*`` callable so each call draws a fresh proxy from *provider*.

    ``nba_box_logs`` / ``nba_player_positions`` / ``nba_player_ages`` each take a
    ``fetch=`` seam documented as "an injectable ``nba_stats_*`` replacement" —
    so the proxied form is just the same wrapper with a rotating ``proxy_url``.
    Returns *wrapper* unchanged when there is no provider (local/residential runs).
    """
    if provider is None:
        return wrapper

    def _f(*args: Any, **kwargs: Any) -> Any:
        return wrapper(*args, proxy_url=provider(), **kwargs)

    return _f


def _slug(value: str) -> str:
    """Season-type / per-mode value -> the raw scraper's variant slug component."""
    return str(value).lower().replace(" ", "-")


def _store_variant(endpoint: str, kwargs: dict) -> Optional[str]:
    """Committed-capture variant slug for a season-level call, or ``None`` when the
    store cannot honestly serve it.

    The ``-raw`` scraper writes season-level captures as
    ``{endpoint}/{season}/{variant}.json`` (swept parameters) or
    ``{endpoint}/{season}.json`` (unparameterized). This maps a live call's kwargs
    onto that layout so the committed payload is served instead of the network.

    Returns the sentinel ``""`` for an unparameterized endpoint (bare season file),
    ``None`` when the call does NOT match what was captured -- the caller must then
    fall back to live rather than serve a mismatched payload.
    """
    if endpoint == "playerindex":
        return ""  # unparameterized: {endpoint}/{season}.json
    stype = _slug(kwargs.get("season_type_all_star") or "Regular Season")
    if endpoint == "leaguedashplayerbiostats":
        per_mode = _slug(kwargs.get("per_mode_simple") or "Totals")
        return f"{stype}_{per_mode}"
    if endpoint == "leaguegamelog":
        # Two captures per season type, and they are NOT interchangeable: team
        # rows carry no PLAYER_ID, so serving them to a player-log call would push
        # team rows into player-log processing. The original sweep's default
        # (player_or_team="T") kept the bare ``{season_type}.json`` name, and the
        # player top-up landed additively beside it as ``{season_type}_p.json``.
        pt = str(kwargs.get("player_or_team_abbreviation") or "T").upper()
        return stype if pt == "T" else f"{stype}_p"
    return None


def _store_backed(
    endpoint: str,
    wrapper: Callable[..., Any],
    provider: Optional[ProxyProvider],
    raw_store_dir: Optional[str],
    allow_live: bool = True,
) -> Callable[..., Any]:
    """Season-level ``fetch=`` seam that reads the committed raw store first.

    Makes the build clone-free/offline in CI: the committed capture (a local
    ``-raw`` checkout OR an ``http(s)://`` base such as raw.githubusercontent /
    a CDN) is parsed and returned; only a genuine miss touches stats.nba.com,
    through the proxied wrapper. With no store configured this IS ``_proxied``.

    ``allow_live=False`` (no proxy and no ``--no-proxy``, e.g. a GitHub runner)
    makes a miss raise instead: an unproxied stats.nba.com call from a
    datacenter IP hangs rather than errors.
    """
    proxied = _proxied(wrapper, provider)
    if not raw_store_dir:
        return proxied
    if not allow_live:
        return _store_only(endpoint, raw_store_dir, label="impact")

    def _f(*args: Any, **kwargs: Any) -> Any:
        variant = _store_variant(endpoint, kwargs)
        season = _season_store_year(kwargs.get("season"))
        if variant is not None and season is not None:
            frame = nba_raw_store_season_frame(
                endpoint, season, variant or None, raw_store_dir=raw_store_dir
            )
            if frame is not None:
                return frame
        return proxied(*args, **kwargs)

    return _f


def _season_store_year(season: Any) -> Optional[int]:
    """``"2023-24"`` -> ``2024``: the directory a SEASON-LEVEL capture lives in.

    Both halves of the raw store are keyed by the season END year (season-level
    dirs re-keyed from START on 2026-09-30), so the API label's leading START
    year is shifted by one. An ``int`` is taken as the (END-year) directory
    verbatim.

    Returns ``None`` for anything unparseable, routing that call to live rather
    than guessing at a directory.
    """
    if isinstance(season, int):
        return season
    text = str(season or "")
    if len(text) >= 4 and text[:4].isdigit():
        return int(text[:4]) + 1
    return None


def empty_game_log(raw_store_dir: Optional[str], season_end: int, season_type: str) -> bool:
    """True only when the raw store holds a readable leaguegamelog capture for this season type with 0 rows.

    Tells "no games yet" (an in-progress season's Playoffs log, captured empty) apart from a capture that is
    missing or could not be read, which sdv-py's own store reader returns as the same ``None``.
    """
    root = _resolve_store_root("leaguegamelog", raw_store_dir)
    if not root:
        return False
    rel = f"leaguegamelog/{season_end}/{season_type.lower().replace(' ', '-')}.json"
    if _is_url_root(root):
        raw = _http_get_json(root.rstrip("/") + "/" + rel)
    else:
        path = Path(root) / rel
        try:
            raw = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        except (OSError, ValueError):
            raw = None
    if not isinstance(raw, dict):
        return False
    sets = raw.get("resultSets", raw.get("resultSet"))
    sets = sets if isinstance(sets, list) else [sets]
    return bool(sets) and all(isinstance(rs, dict) and rs.get("rowSet") == [] for rs in sets)


def stale_empty_log_warning(
    season_end: int, season_type: str, today: Optional[_dt.date] = None
) -> Optional[str]:
    """A warning when a game log is still empty past the date its games normally exist, else ``None``.

    An empty capture is "no games yet" only before that date. After it, the -raw refresh has likely stopped
    updating the capture, and the build would quietly publish without those games.
    """
    today = today or _dt.datetime.now(_dt.timezone.utc).date()
    due = _dt.date(season_end, 4, 25) if season_type != "Regular Season" else _dt.date(season_end - 1, 11, 15)
    if today <= due:
        return None
    return (
        f"WARNING: leaguegamelog/{season_end} {season_type!r} is still captured with 0 rows on {today} "
        f"(games normally exist from {due}); check the hoopR-nba-stats-raw refresh"
    )


def skip_empty_capture(
    compile_season: Callable[..., pl.DataFrame],
    raw_store_dir: Optional[str],
    season_type: str,
    *,
    label: str = "impact",
    stale: Optional[list[int]] = None,
    today: Optional[_dt.date] = None,
) -> Callable[..., Optional[pl.DataFrame]]:
    """Wrap a read-only season compile so a season whose game log is captured with 0 rows returns ``None``.

    The same rule as :func:`build_nba_player_impact`: only a readable 0-row capture (:func:`empty_game_log`)
    turns the ``RawStoreMissError`` into ``None``. A capture that is missing or unreadable still raises, and
    an empty capture past the date its games normally exist also prints :func:`stale_empty_log_warning`
    and, when ``stale`` is given, appends the season to it (a caller whose schedule never runs before that
    date can then fail the run instead of exiting 0). ``label`` prefixes the printed line.
    """

    def _compile(season_end: int, *args: Any, **kwargs: Any) -> Optional[pl.DataFrame]:
        try:
            return compile_season(season_end, *args, **kwargs)
        except RawStoreMissError:
            if not empty_game_log(raw_store_dir, season_end, season_type):
                raise
            print(
                f"{label}: season={season_end} type={season_type!r} leaguegamelog/{season_end} captured with 0 rows"
            )
            warning = stale_empty_log_warning(season_end, season_type, today)
            if warning:
                print(warning)
                if stale is not None:
                    stale.append(season_end)
            return None

    return _compile


def build_nba_player_impact(
    seasons: list[int],
    out_dir,
    *,
    lineup_source: str = "auto",
    cache_dir: Optional[str] = None,
    delay_s: float = 0.6,
    season_types: Sequence[str] = ("Regular Season", "Playoffs"),
    replacement_level: float = DEFAULT_REPLACEMENT_LEVEL,
    proxy_provider: Optional[ProxyProvider] = None,
    raw_store_dir: Optional[str] = None,
    allow_live: bool = True,
    box_prior_models: Optional[dict] = None,
    history: Optional[dict[int, pl.DataFrame]] = None,
    compile_season: Optional[Callable[[int, str], Optional[pl.DataFrame]]] = None,
) -> list[dict]:
    """Build per-season consolidated player-impact tables and write parquet.

    Seasons are processed earliest-to-latest so the adj-RAPM prior and the
    DARKO panel flow forward. Seasons whose possession compile comes back
    empty (not yet played / no data) are skipped with a notice.

    Season-year convention (end-year in, end-year out): ``seasons`` is the
    END year (2024 = 2023-24), matching ``compile_nba_season`` and every
    ESPN-sourced ``load_nba_*`` dataset. Each iteration derives an internal
    START-year ``season = end_year - 1`` that drives the DARKO panel and the
    ``last_season == season`` join, which must stay start-year for the Kalman
    filter's season sequencing to be correct. The OUTPUT ``season`` column,
    the ``nba_player_impact_{season}.parquet`` filename, and the returned/
    model-card ``season`` field are all the END year (equal to the input).
    Only the internal DARKO/panel machinery observes the start-year label.

    Args:
        seasons: Season END years (2024 = 2023-24). Sorted ascending
            internally.
        out_dir: Output directory (created if absent).
        lineup_source: Forwarded to ``compile_nba_season``.
        cache_dir: Possession per-game parquet cache directory (forwarded to
            ``compile_nba_season``; default resolves to ``$SDV_PY_NBA_CACHE_DIR``
            or ``~/.sdv_py_nba_cache/possessions``).
        delay_s: Sleep between live per-game fetches, seconds (forwarded to
            ``compile_nba_season``; only live fetches sleep, cached games don't).
            Throttles the shared stats.nba.com budget (~250 req/10min).
        season_types: Season types to build, in order. The "Regular Season"
            pass fits the SPM coefficients and pts_per_win; the "Playoffs"
            pass reuses them (a playoff sample is ~15 games/team -- re-fitting
            trains noise on noise) and takes the regular season's SPM as its
            adj-RAPM prior. Rows are tagged with a ``season_type`` column.
            "PlayIn" is not supported.
        replacement_level: WAR replacement level, points per 100 possessions.
        proxy_provider: Zero-arg callable returning a proxy URL (e.g.
            ``RoundRobin.next``). ``stats.nba.com`` *hangs* rather than errors on
            datacenter/cloud IPs, so an unattended host MUST supply one.
            It is threaded into **all four** network surfaces this builder
            touches — the possession compile (playbyplayv3 / gamerotation /
            boxscoretraditionalv3) AND leaguegamelog, playerindex, and
            leaguedashplayerbiostats. Proxying only the compile would leave the
            other three fetching from the host's real IP and hang the run.
        raw_store_dir: Committed ``-raw`` JSON store to read instead of the live
            API — a local ``hoopR-nba-stats-raw/nba_stats/json`` checkout OR an
            ``http(s)://`` base (raw.githubusercontent / a CDN). With it set the
            build is clone-free and needs no proxy: per-game payloads and the
            season-level captures are served from the committed tree, and only a
            genuine miss touches stats.nba.com. This is what makes a GitHub
            Actions run viable at all (stats.nba.com hangs on cloud IPs).
            Every season-level surface this builder touches is now covered,
            including ``nba_box_logs``' player-log call (the raw store carries
            both the team and the ``_p`` player ``leaguegamelog`` captures).
        allow_live: When False, a season-level store miss raises instead of
            falling through to stats.nba.com. The CLI sets it False when no proxy
            is configured and ``--no-proxy`` was not passed.
        box_prior_models: ``{season END year: BoxPriorModel}`` for the BB-D38
            columns (``prior_informed.D38_COLUMNS``, Regular Season rows only);
            default the committed ``models/box_prior_v2.json``. A season without
            a model gets the columns null.
        history: ``{season END year: impact rows}`` of the seasons before the first one built
            (:func:`published_history`). They seed the adj-RAPM prior and the BOBAN panel, and are not
            built or written. Without them the first season built has no prior and null BOBAN columns,
            which is right for 1997 only.
        compile_season: ``(season END year, season type) -> possessions``, in place of
            ``compile_nba_season`` (e.g. ``release_possessions``).

    Returns:
        List of ``{"season": int, "rows": int, "path": str}`` dicts, one per
        season built, in season order. ``season`` here is END-year (see
        Input/output note above).
    """
    season_types = list(season_types)
    if "Playoffs" in season_types and "Regular Season" not in season_types:
        # Guard at the entry, not just in the CLI: a direct API call with
        # season_types=["Playoffs"] would otherwise burn a full ~85-game
        # playoff compile (hours at delay_s=7) before ever reaching the
        # `assert coef is not None` deep in the loop below.
        raise ValueError(
            "season_types=['Playoffs'] (or any Playoffs-without-Regular-Season "
            "combination) is not supported: the Playoffs pass reuses the SPM "
            "coef and pts_per_win fitted by the Regular Season pass in the "
            "same invocation, so it cannot run alone. Include 'Regular "
            "Season' in season_types."
        )
    # Canonicalize the order rather than merely validating membership: a
    # caller-supplied season_types=["Playoffs", "Regular Season"] passes the
    # membership check above but, iterated as-given, would run the Playoffs
    # pass FIRST and burn a full ~85-game playoff compile (hours at
    # delay_s=7) before hitting `assert coef is not None` deep in the loop
    # below. Mirrors cli.py's ``_parse_season_types``.
    season_types = [t for t in ("Regular Season", "Playoffs") if t in season_types]
    models = load_box_prior_models() if box_prior_models is None else box_prior_models

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict] = []
    spm_records: list[dict] = []
    prev_spm: Optional[pl.DataFrame] = None
    panel_frames: list[pl.DataFrame] = []
    age_frames: list[pl.DataFrame] = []
    built_season_types: list[str] = []
    history = history or {}
    if history and max(history) + 1 != min(seasons):
        raise ValueError(f"history ends in {max(history)}, the build starts in {min(seasons)}")

    # Every stats.nba.com surface this builder touches must be proxied, not just
    # the possession compile -- an unproxied leaguegamelog/playerindex call hangs
    # the whole run on a datacenter host.
    # Store-backed when raw_store_dir is set (committed -raw captures, local dir or
    # URL base) so a CI build needs neither a proxy nor a clone; identical to the
    # plain proxied form when it is not.
    _leaguegamelog = _store_backed(
        "leaguegamelog", nba_stats_leaguegamelog, proxy_provider, raw_store_dir, allow_live
    )
    _playerindex = _store_backed(
        "playerindex", nba_stats_playerindex, proxy_provider, raw_store_dir, allow_live
    )
    _biostats = _store_backed(
        "leaguedashplayerbiostats",
        nba_stats_leaguedashplayerbiostats,
        proxy_provider,
        raw_store_dir,
        allow_live,
    )

    for past in sorted(history):
        prev_spm, past_panel = carry_forward(history[past])
        start = pl.lit(past - 1, dtype=pl.Int64).alias("season")
        panel_frames.append(past_panel.with_columns(start))
        age_frames.append(
            nba_player_ages(_season_str(past - 1), fetch=_biostats).with_columns(start)
        )

    for end_year in sorted(seasons):
        season = end_year - 1  # start-year drives the internal DARKO domain + _season_str
        s_str = _season_str(season)
        # End-year label for OUTPUT only (parquet "season" column, filename,
        # results/model-card season fields) and for the compile_nba_season
        # fetch (the SDK now takes the end year, e.g. 2024 = 2023-24). The
        # DARKO panel tags, the `last_season == season` join, and every other
        # internal use of `season` stay start-year -- do not flip those.
        season_end = season + 1
        frames: list[pl.DataFrame] = []
        spm_rs: Optional[pl.DataFrame] = None
        coef = None
        pts_per_win = None
        # Season-type-independent -- lazily fetched once per season (guarded
        # below), NOT hoisted here: a gap season (RS empty) must pay ZERO
        # playerindex requests, and a both-types build must still fire the
        # identical request only once against the shared ~250 req/10min
        # stats.nba.com budget.
        positions: Optional[pl.DataFrame] = None
        poss_rs: Optional[pl.DataFrame] = None
        logs_rs: Optional[dict] = None

        for stype in season_types:
            # compile_nba_season is a FETCH, not a write site, but the SDK
            # itself now takes the end year -- pass season_end so it
            # discovers/compiles the correct season's game ids. The
            # per-game possession cache is keyed by game_id (season-agnostic),
            # so this only changes which season's games get discovered, not
            # how already-cached games are looked up.
            try:
                if compile_season is not None:
                    poss = compile_season(season_end, stype)
                else:
                    poss = compile_nba_season(
                        season_end,
                        season_type=stype,
                        lineup_source=lineup_source,
                        cache_dir=cache_dir,
                        delay_s=delay_s,
                        proxy_provider=proxy_provider,
                        raw_store_dir=raw_store_dir,
                        # Pure consumer: the -raw repo's own sweep is the only writer, so
                        # a store miss never persists back (and a URL store cannot).
                        raw_store_readonly=True if raw_store_dir else None,
                    )
            except RawStoreMissError:
                # Since sdv-py #1406 a read-only compile raises when the store yields no
                # leaguegamelog rows for this season type, where it used to fall back to
                # a live discovery call that came back empty. A log captured with 0 rows
                # means "no games yet" (an in-progress season's Playoffs, or a new
                # season's Regular Season before its opener) and takes the empty-pass
                # path below, exactly as the empty live call did. A missing or unreadable
                # capture (absent file, URL-store 404/5xx) still aborts.
                if not empty_game_log(raw_store_dir, season_end, stype):
                    raise
                print(
                    f"impact: season={season} type={stype!r} leaguegamelog/{season_end} captured with 0 rows"
                )
                stale = stale_empty_log_warning(season_end, stype)
                if stale:
                    print(stale)
                    if stype == "Regular Season":
                        # Past mid-November an empty Regular Season log is a data fault, not "no
                        # games yet": fail the run so the cron alert fires. Playoffs stay warn-only
                        # (their start moved to May or August in 2011-12, 2019-20 and 2020-21).
                        raise
                poss = None
            if poss is None or poss.height == 0:
                if stype == "Regular Season":
                    # No RS pass means no fitted coef/pts_per_win -- falling
                    # through to the Playoffs pass would hit "playoff pass
                    # requires the regular-season coef" and abort the WHOLE
                    # multi-season run (this killed a real [2022, 2023-empty,
                    # 2024] backfill: 2024 never built, no model card). Skip
                    # this season entirely instead.
                    print(
                        f"impact: season={season} type={stype!r} REGULAR SEASON "
                        f"EMPTY -- skipping season {season} entirely (no coef/"
                        f"pts_per_win for a Playoffs pass); prior chain reset"
                    )
                    prev_spm = None  # a gap season breaks the prior chain
                    break
                # A season can legitimately have no playoffs (lockout, in-progress).
                # This is NOT the same as a network failure: the empty-in/empty-out
                # contract is exactly what made the unproxied-discovery bug exit 0
                # with no data, so say which case this is.
                print(f"impact: season={season} type={stype!r} no possessions; skipped")
                continue

            # Fetched once per season, on the first pass that actually has
            # possessions (normally the Regular Season pass) -- a gap season
            # breaks out above and never reaches this line, so it pays zero
            # playerindex requests.
            if positions is None:
                positions = nba_player_positions(s_str, fetch=_playerindex)

            rapm = nba_rapm(poss)
            if stype == "Regular Season":
                assert rapm.height > 0, f"impact: season={season} {stype} RAPM came back empty"
            elif rapm.height == 0:
                # Same pattern as a6ae584e's empty-RS-compile handling, but for
                # a season-local RAPM anomaly on the PLAYOFF path specifically:
                # a ~15-game sample going empty must not abort a 25-season /
                # 3-day backfill. The spec only mandates the hard assert above
                # on the Regular Season path -- here we log loudly and skip
                # this season's Playoffs row; the RS SPM carries forward alone
                # (same as an empty PO compile).
                print(
                    f"impact: season={season} type={stype!r} RAPM came back "
                    f"empty (season-local anomaly) -- skipping the Playoffs "
                    f"row for season {season}; RS SPM carries forward alone"
                )
                continue

            # Box-log substrate (per-player + per-team leaguegamelog, one call each).
            logs = nba_box_logs(s_str, season_type=stype, fetch=_leaguegamelog)
            bf = box_features(logs["player"], logs["team"])

            if stype == "Regular Season":
                # Fitted ONCE, on the regular season; the playoff pass reuses both.
                coef = train_spm(bf, rapm.select("player_id", "o_rapm", "d_rapm"))
                pts_per_win = calibrate_pts_per_win(_team_season(logs["team"]))
                prior = AdjRapmModel.from_spm(prev_spm).prior if prev_spm is not None else {}
            else:
                assert coef is not None, "playoff pass requires the regular-season coef"
                # Within the season, the playoff fit is anchored on the RS estimate --
                # that prior is what makes a ~15-game sample usable at all.
                prior = AdjRapmModel.from_spm(spm_rs).prior if spm_rs is not None else {}

            spm = nba_spm(bf, coef)
            if stype == "Regular Season":
                spm_records.append(
                    spm_coefficient_record(
                        season_end, coef, bf, spm, rapm.select("player_id", "rapm")
                    )
                )

            # BPM 2.0 off the same logs + listed positions (fetched once above).
            bpm = nba_bpm(logs["player"], logs["team"], positions)

            # adj-RAPM: prior threaded in above (previous-season SPM for RS,
            # this season's RS SPM for PO).
            adj = nba_adj_rapm(poss, prior)

            # WAR off the RAPM rating; pts_per_win calibrated once, from the
            # regular season's team logs (NBA has no ties, so plus_minus > 0 is
            # a win), and reused for the playoff pass.
            war = player_war(rapm, replacement_level=replacement_level, pts_per_win=pts_per_win)

            if stype == "Regular Season":
                spm_rs = spm
                poss_rs, logs_rs = poss, logs

            impact = rapm
            impact = _join_on_player(
                impact,
                adj.select("player_id", "o_adj_rapm", "d_adj_rapm", "adj_rapm"),
                "adj_rapm",
            )
            impact = _join_on_player(
                impact,
                spm.select("player_id", "ospm", "dspm", "spm", "min", "gp"),
                "spm",
            )
            impact = _join_on_player(impact, bpm.select("player_id", "obpm", "dbpm", "bpm"), "bpm")
            impact = _join_on_player(impact, war, "war")
            # Human-readable identity. Keyed only on player_id, a leaderboard reads
            # "1628983" and every consumer has to run its own lookup; these come
            # from THIS season's logs, so the team is the one he actually played
            # for that year and a mid-season trade stays visible in `teams`.
            impact = _join_on_player(impact, nba_player_identity(logs["player"]), "identity")
            impact = impact.with_columns(
                # OUTPUT season is the end year; internal joins below (adj-RAPM
                # prior threading, the DARKO panel/last_season join) never see
                # this frame's "season" column, so this flip is write-only.
                pl.lit(season_end, dtype=pl.Int64).alias("season"),
                pl.lit(stype, dtype=pl.Utf8).alias("season_type"),
            )
            # Identity first, then the season keys, then the metrics: a bare
            # `.head()` should answer "who, when" before "how good", which it
            # cannot do if the names sit between war and the darko columns.
            _lead = [
                c
                for c in (
                    "player_id",
                    "player_name",
                    "team_id",
                    "team_abbreviation",
                    "team_name",
                    "teams",
                    "season",
                    "season_type",
                )
                if c in impact.columns
            ]
            impact = impact.select(*_lead, *[c for c in impact.columns if c not in _lead])
            frames.append(impact)

        if not frames:
            continue

        # --- DARKO panel: ONE row per player-season ---------------------------
        # DARKO is a per-season Kalman filter + aging curve projecting NEXT
        # season. Inserting a playoff time step would apply a season of aging
        # twice and mis-scale the per-season process variance, so playoff form
        # enters as a possession-weighted blend instead of a second step.
        #
        # prev_spm is the next season's adj-RAPM prior: the minutes-weighted RS+PO blend, NOT the
        # playoff estimate, since a ~15-game sample must not override a 1230-game one.
        prev_spm, panel_row = carry_forward(pl.concat(frames, how="vertical"))
        # DARKO panel/age tags stay START-year (internal domain) -- do NOT
        # flip to season_end. This is what keeps the Kalman panel's season
        # sequencing and the last_season join below correct regardless of
        # what the OUTPUT "season" column says.
        panel_frames.append(
            panel_row.with_columns(pl.lit(season, dtype=pl.Int64).alias("season"))
        )
        ages_s = nba_player_ages(s_str, fetch=_biostats)
        age_frames.append(ages_s.with_columns(pl.lit(season, dtype=pl.Int64).alias("season")))
        panel = pl.concat(panel_frames)
        if panel["season"].n_unique() >= 2:
            darko = nba_darko(panel, pl.concat(age_frames), rating_penalty=BOBAN_PENALTY)
            # last_season join stays START-year to match the panel above.
            darko_season = boban_columns(darko, season)
        else:
            darko_season = None

        # DARKO projects NEXT season, which is not a playoff-specific quantity:
        # both season_type rows carry the same projection.
        out_frames = []
        for f in frames:
            if darko_season is not None:
                f = _join_on_player(f, darko_season, "darko")
            else:
                f = f.with_columns([pl.lit(None, dtype=pl.Float64).alias(c) for c in _BOBAN_COLS])
            out_frames.append(f)
        impact = pl.concat(out_frames, how="vertical")
        # <metric>_n / _rank / _pct per (season, season_type), gated on each metric's sample.
        impact = nba_player_impact_context(impact, league_id="00")
        # BB-D38: box prior v2 + the season rating shrunk toward it (fixed penalty), Regular
        # Season rows only, appended last so every earlier column keeps its place and bytes.
        model = models.get(season_end)
        if model is not None and poss_rs is not None:
            bio = season_bio(ages_s, _playerindex(season=s_str, league_id="00"))
            d38 = box_prior_columns(poss_rs, logs_rs["player"], logs_rs["team"], bio, model)
            d38 = d38.with_columns(pl.lit("Regular Season").alias("season_type"))
        else:
            print(f"impact: season={season_end} no box prior model -- BB-D38 columns null")
            d38 = pl.DataFrame(
                schema={"player_id": pl.Int64, "season_type": pl.Utf8}
                | {c: pl.Float64 for c in D38_COLUMNS}
            )
        joined = impact.join(d38, on=["player_id", "season_type"], how="left")
        assert joined.height == impact.height, "BB-D38 join changed the row count"
        impact = joined

        # Track what was ACTUALLY built (not merely requested) for the model
        # card: a season with no playoffs must not have the card claim a
        # Playoffs row exists for it. Preserves the canonical season_types order.
        for st in impact["season_type"].unique().to_list():
            if st not in built_season_types:
                built_season_types.append(st)

        path = out_dir / f"nba_player_impact_{season_end}.parquet"
        impact.write_parquet(path)
        # csv + rds ship alongside the parquet -- every released dataset in the
        # family carries all three formats (2026-07 decision; the tag launched
        # parquet-only, since converged with the loader-dataset convention).
        impact.write_csv(out_dir / f"nba_player_impact_{season_end}.csv")
        write_rds(
            impact,
            out_dir / f"nba_player_impact_{season_end}.rds",
            cls=list(RDS_CLASS),
        )
        # League-average rows (one per season type and metric), same three formats and tag:
        # the ``_{season}`` suffix puts them in the season-scoped upload set.
        averages = nba_player_impact_league_averages(impact, league_id="00")
        avg_stem = out_dir / f"nba_player_impact_league_averages_{season_end}"
        averages.write_parquet(avg_stem.with_suffix(".parquet"))
        averages.write_csv(avg_stem.with_suffix(".csv"))
        write_rds(averages, avg_stem.with_suffix(".rds"), cls=list(RDS_CLASS))
        results.append({"season": season_end, "rows": impact.height, "path": str(path)})
        print(
            f"impact: season={season} (output season={season_end}) rows={impact.height} "
            f"types={impact['season_type'].unique().to_list()} -> {path}"
        )

    if results:
        # The card attests what was actually built, not merely what was
        # requested -- e.g. a season_types=[RS, Playoffs] invocation whose
        # only season had no playoffs must not claim a Playoffs row exists.
        actual_season_types = [t for t in season_types if t in built_season_types]
        card_path = _write_model_card(
            out_dir,
            results,
            replacement_level=replacement_level,
            lineup_source=lineup_source,
            season_types=actual_season_types,
        )
        print(f"impact: model card -> {card_path}")
        if spm_records:
            spm_path = write_spm_coefficients(out_dir, spm_records)
            print(f"impact: spm coefficients -> {spm_path}")
    return results
