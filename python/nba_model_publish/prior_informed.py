"""Prior-informed NBA ratings: the BB-D38 season columns and the BB-D39 weekly current rating.

* **BB-D38** (:func:`box_prior_columns`, joined onto the Regular Season rows of ``nba_player_impact``):
  sportsdataverse's box prior v2 for the season (``o_box_prior`` / ``d_box_prior`` / ``box_prior``) and the
  season rating shrunk toward it at the league's fixed adjusted-RAPM penalty
  (``nba_reml_rapm(penalty="fixed")``: ``o_reml_rapm`` / ``d_reml_rapm`` / ``reml_rapm``). Per 100
  possessions, ``d`` positive = good defense.
* **BB-D39** (:func:`build_nba_current_impact`, release ``nba_current_impact``): ``nba_current_impact`` at
  opening night, every 7 days after it and, for the newest season, its latest game day and the day after
  (before and after the last night of games); one row per player per as-of date, from the games before the
  date only.

The box prior models are fitted by sportsdataverse-py ``tools/fit_box_prior_v2.py`` (walk-forward: the
model for season ``s`` learned from earlier seasons only, leave-one-season-out through 2005) and committed
here as :data:`MODELS_PATH` by ``scripts/export_box_prior_models.py``. A season with no model gets null
BB-D38 columns.

**Per-stat memory** (:func:`build_nba_current_impact` ``stat_memory=True``, CLI ``--stat-memory``; off by
default and refused with ``--publish``): the same filter with a prior that remembers each box stat at its own
rate (sportsdataverse ``nba_stat_memory``), frozen in :data:`STAT_MODELS_PATH` and ``NBA_STAT_MEMORY_PARAMS``.
It must beat the published version on 2026-27 dates from 2026-12-22 on, scored once after the season, before
it may replace it.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import time
from functools import partial
from pathlib import Path
from typing import Callable, Optional

import polars as pl
from nba_data_build.reshape.io import RDS_CLASS
from sportsdataverse._rds import write_rds
from sportsdataverse.errors import RawStoreMissError
from sportsdataverse.nba import nba_box_logs, nba_player_ages
from sportsdataverse.nba.nba_box_prior import BoxPriorModel, apply_box_prior, box_prior_features
from sportsdataverse.nba.nba_current_impact import (
    center_current_impact,
    current_impact_prior,
    nba_current_impact,
)
from sportsdataverse.nba.nba_player_positions import _position_to_num
from sportsdataverse.nba.nba_reml_rapm import nba_reml_rapm
from sportsdataverse.nba.nba_stat_memory import (
    NBA_STAT_MEMORY,
    NBA_STAT_MEMORY_PARAMS,
    STAT_EXPOSURE,
    GameSequence,
    player_stat_games,
    stat_line,
    stat_state,
)

MODELS_PATH = Path(__file__).resolve().parents[2] / "models" / "box_prior_v2.json"
#: The per-stat version's box priors (2006-2027, walk-forward): sportsdataverse-py
#: ``tools/gate_stat_memory.py models``, copied byte for byte from its
#: ``tests/fixtures/nba_stat_memory/box_prior_models.json``. Frozen: a refit is a new version to test.
STAT_MODELS_PATH = MODELS_PATH.with_name("box_prior_stat_memory.json")
#: The same walk-forward box priors fitted without a player's listed height and position (age and every box
#: rate stay): sportsdataverse-py ``tools/fit_box_prior_v2.py --height-free``. Read in place of
#: :data:`MODELS_PATH` only while :data:`HEIGHT_FREE_ENV` is ``1``. Off by default and never published:
#: the CLI refuses ``--publish`` with it (models/REGISTRY.md).
HEIGHT_FREE_MODELS_PATH = MODELS_PATH.with_name("box_prior_v2_height_free.json")
HEIGHT_FREE_ENV = "SDV_BOX_PRIOR_HEIGHT_FREE"
#: The first season of games the per-stat lines remember (the first with player box logs).
STAT_GAMES_START = 1997

#: BB-D38 columns added to ``nba_player_impact`` (Regular Season rows; null on Playoffs rows).
D38_COLUMNS = ["o_box_prior", "d_box_prior", "box_prior", "o_reml_rapm", "d_reml_rapm", "reml_rapm"]

#: The current rating's first season: the box prior is walk-forward from 2006 (earlier models learned
#: from later seasons), matching sportsdataverse-py ``tools/fit_current_impact.py``. 2006 is warm-up only.
CURRENT_IMPACT_START = 2006
STEP_DAYS = 7
#: A player is listed on a date while his last game is at most this many days before it (drops retirees).
ACTIVE_DAYS = 365
#: The filter's posterior SDs (sportsdataverse-py added them for the WNBA build). Not validated for the NBA
#: yet, so the release does not carry them.
UNVALIDATED_COLUMNS = ("o_current_impact_sd", "d_current_impact_sd", "current_impact_sd")

#: Game-id prefix of each season type in the possession files.
GAME_ID_PREFIX = {"Regular Season": "002", "Playoffs": "004"}

#: Release tag of the compiled possessions :func:`release_possessions` reads.
POSSESSIONS_TAG = "nba_stats_possessions"
#: Regular-season games with no compiled possessions (checked 2026-12-22 over 2005-2027): the published
#: 2013 file lacks this one.
NO_POSSESSIONS = frozenset({"0021201214"})
#: In the season in progress, the latest game days of the log that may still lack possessions (the
#: possessions are published after the log); more, or a gap before them, raises.
TAIL_GAME_DAYS = 2
#: In the season in progress the newest logged game is at most this many days old (the All-Star break is
#: the longest gap): older means the raw capture stopped, and the ratings would silently stop with it.
MAX_LOG_AGE_DAYS = 10
#: A full regular season's games: a log holding them all is finished, however old its last game.
FULL_SEASON_GAMES = 1230

_OFF = [f"off_player_{i}" for i in range(1, 6)]
_DEF = [f"def_player_{i}" for i in range(1, 6)]

Fetch = Callable[..., pl.DataFrame]


def model_record(m: BoxPriorModel) -> dict:
    """A :class:`BoxPriorModel` as a JSON-able dict (the :data:`MODELS_PATH` record)."""
    return {
        "season": int(m.season),
        "train_seasons": [int(s) for s in m.train_seasons],
        "feature_names": list(m.feature_names),
        "o_coef": m.o_coef.tolist(),
        "o_intercept": m.o_intercept.tolist(),
        "d_coef": m.d_coef.tolist(),
        "d_intercept": m.d_intercept.tolist(),
    }


def height_free() -> bool:
    """Whether this process builds the box prior columns and the current rating without height and position."""
    return os.environ.get(HEIGHT_FREE_ENV, "") == "1"


def load_box_prior_models(path: Optional[Path] = None) -> dict[int, BoxPriorModel]:
    """``{season: BoxPriorModel}`` from the committed JSON; a model that learned from its own season raises.

    ``path`` defaults to :data:`MODELS_PATH`, or to :data:`HEIGHT_FREE_MODELS_PATH` while :func:`height_free`.
    """
    import numpy as np

    if path is None:
        path = HEIGHT_FREE_MODELS_PATH if height_free() else MODELS_PATH
    out = {}
    for r in json.loads(Path(path).read_text())["models"]:
        m = BoxPriorModel(
            feature_names=r["feature_names"],
            o_coef=np.asarray(r["o_coef"]),
            o_intercept=np.asarray(r["o_intercept"]),
            d_coef=np.asarray(r["d_coef"]),
            d_intercept=np.asarray(r["d_intercept"]),
            season=int(r["season"]),
            train_seasons=[int(s) for s in r["train_seasons"]],
        )
        if m.season in m.train_seasons:
            raise ValueError(f"the {m.season} box prior learned from its own season")
        out[m.season] = m
    return out


def _height(h: object) -> Optional[float]:
    ft, _, inch = str(h or "").partition("-")
    try:
        return 12.0 * float(ft) + float(inch)
    except ValueError:
        return None


def season_bio(ages: pl.DataFrame, index: pl.DataFrame) -> pl.DataFrame:
    """``player_id, age, height_in, position_num`` from ``nba_player_ages`` and a raw ``playerindex`` frame.

    A player missing from the season's bio stats gets a null age (the prior centres it at 27).
    """
    id_col = "person_id" if "person_id" in index.columns else "player_id"
    static = index.select(
        pl.col(id_col).cast(pl.Int64).alias("player_id"),
        pl.col("height").map_elements(_height, return_dtype=pl.Float64).alias("height_in"),
        pl.col("position")
        .map_elements(_position_to_num, return_dtype=pl.Float64)
        .alias("position_num"),
    ).unique("player_id", keep="first", maintain_order=True)
    return static.join(
        ages.unique("player_id", keep="first"), on="player_id", how="full", coalesce=True
    )


def regular_possessions(poss: pl.DataFrame) -> pl.DataFrame:
    """Regular-season (``002``) possessions with a full lineup and points, ``game_id`` as Utf8."""
    p = poss.with_columns(pl.col("game_id").cast(pl.Utf8))
    return p.filter(pl.col("game_id").str.starts_with("002")).drop_nulls(["points", *_OFF, *_DEF])


def box_prior_columns(
    poss: pl.DataFrame,
    player_logs: pl.DataFrame,
    team_logs: pl.DataFrame,
    bio: pl.DataFrame,
    model: BoxPriorModel,
) -> pl.DataFrame:
    """The BB-D38 columns for one regular season: ``player_id`` + :data:`D38_COLUMNS`."""
    poss = regular_possessions(poss)
    prior = apply_box_prior(box_prior_features(player_logs, team_logs, poss, bio), model)
    pd = {r[0]: (r[1], r[2]) for r in prior.select("player_id", "o_prior", "d_prior").iter_rows()}
    rating = nba_reml_rapm(poss, pd, penalty="fixed", league_id="00")
    return prior.select(
        "player_id",
        pl.col("o_prior").alias("o_box_prior"),
        pl.col("d_prior").alias("d_box_prior"),
        pl.col("box_prior"),
    ).join(
        rating.select("player_id", "o_reml_rapm", "d_reml_rapm", "reml_rapm"),
        on="player_id",
        how="full",
        coalesce=True,
    )


def append_d38(published: pl.DataFrame, built: pl.DataFrame) -> pl.DataFrame:
    """A published ``nba_player_impact`` season with the BB-D38 columns of a rebuild appended last.

    Every published column keeps its values and place (a rebuild alone moves floats by ~1e-14 and can
    flip a tied rank). The rebuild must rate exactly the published players, season type by season type.
    A season that already carries the columns gets them replaced (a re-run is idempotent).
    """
    keys = ["player_id", "season_type"]
    published = published.drop(D38_COLUMNS, strict=False)
    if not published.select(keys).sort(keys).equals(built.select(keys).sort(keys)):
        raise ValueError("the rebuild's players differ from the published season's")
    out = published.join(
        built.select(*keys, *D38_COLUMNS), on=keys, how="left", maintain_order="left"
    )
    assert out.height == published.height
    return out


def release_bytes(repo: str, tag: str, name: str) -> bytes:
    """A release asset, downloaded whole; three tries, then the HTTP error."""
    import requests

    url = f"https://github.com/{repo}/releases/download/{tag}/{name}.parquet"
    for attempt in range(3):
        try:
            r = requests.get(url, timeout=120)
            r.raise_for_status()
            return r.content
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))
    raise AssertionError("unreachable")


def _today() -> dt.date:
    return dt.datetime.now(dt.timezone.utc).date()


def _release_parquet(repo: str, tag: str, name: str) -> pl.DataFrame:
    return pl.read_parquet(io.BytesIO(release_bytes(repo, tag, name)))


def release_possessions(
    season: int,
    leaguegamelog: Fetch,
    *,
    repo: str,
    tag: str = POSSESSIONS_TAG,
    read: Callable[[str, str, str], pl.DataFrame] = _release_parquet,
    season_type: str = "Regular Season",
    build_game: Optional[Callable[[str], pl.DataFrame]] = None,
) -> pl.DataFrame:
    """A season's possessions of one season type from the published release, dated from the game log.

    The stand-in for ``compile_nba_season`` over the raw store's per-game captures, so a runner needs no
    checkout of them. The release is this repo's V3 build of the same captures; on 35 games of 2026-27,
    every quarter-box fallback included, its possessions and points equal ``compile_nba_season``'s, and
    so do the lineups but for 4 five-man units of one game (checked 2026-12-22).

    Args:
        season: Season END year.
        leaguegamelog: The store-backed season fetch (its team lines date the games).
        repo: Repository holding the release.
        tag: Its tag.
        read: ``(repo, tag, asset name) -> frame``.
        season_type: ``"Regular Season"`` (game ids ``002``) or ``"Playoffs"`` (``004``).
        build_game: ``game id -> its possessions`` from the raw store (``nba_possessions``), for the season
            in progress: the games of the latest :data:`TAIL_GAME_DAYS` game days that the release does not
            hold yet (it is published at 10:15 ET, the captures land about 08:20 ET). A game it cannot build
            whole (:func:`_built_games`) stays missing. ``None`` reads the release alone.

    Returns:
        The season type's possessions with ``game_date``.

    Raises:
        RawStoreMissError: If the game log is missing or captured with 0 rows (``skip_empty_capture`` turns
            the second, a season not started, into ``None``).
        ValueError: If a possession game is not in the log, a logged game has no possessions (other than
            :data:`NO_POSSESSIONS` and, in the season in progress, the latest :data:`TAIL_GAME_DAYS` game
            days), or the season in progress has no game in the last :data:`MAX_LOG_AGE_DAYS` days.
    """
    try:
        log = leaguegamelog(
            season=f"{season - 1}-{season % 100:02d}",
            season_type_all_star=season_type,
            player_or_team_abbreviation="T",
        )
    except SystemExit as e:  # the store-backed fetch exits on a missing AND on a 0-row capture
        raise RawStoreMissError(str(e)) from e
    if log.height == 0:
        raise RawStoreMissError(f"leaguegamelog/{season}: captured with 0 rows")
    games = log.select(
        pl.col("game_id").cast(pl.Utf8).str.zfill(10),
        pl.col("game_date").cast(pl.Utf8).str.slice(0, 10).str.to_date(),
    ).unique("game_id")
    newest = games["game_date"].max()
    today = _today()
    current = season == today.year + (today.month >= 10)
    live = current and games.height < FULL_SEASON_GAMES
    # The playoffs end in June with the season still the newest one: only the regular season must be fresh.
    if live and season_type == "Regular Season" and (today - newest).days > MAX_LOG_AGE_DAYS:
        raise ValueError(
            f"season {season}: the newest game in leaguegamelog is {newest}, {(today - newest).days} days ago; "
            "check the hoopR-nba-stats-raw refresh"
        )
    poss = read(repo, tag, f"nba_possessions_{season}").with_columns(
        pl.col("game_id").cast(pl.Utf8).str.zfill(10)
    )
    poss = poss.filter(pl.col("game_id").str.starts_with(GAME_ID_PREFIX[season_type])).drop("game_date", strict=False)
    undated = poss.join(games, on="game_id", how="anti")["game_id"].n_unique()
    if undated:
        raise ValueError(f"season {season}: {undated} possession games are not in the leaguegamelog")

    def split() -> tuple[pl.DataFrame, pl.DataFrame]:
        have = games.join(poss.select("game_id").unique(), on="game_id", how="semi")
        gone = games.join(have, on="game_id", how="anti")
        return have, gone.filter(~pl.col("game_id").is_in(list(NO_POSSESSIONS)))

    have, gone = split()
    # The release may lag by the latest game days; any other missing game is a data fault, whatever the store has.
    last, days = have["game_date"].max(), gone["game_date"].unique()
    lags = bool(gone.height and last is not None and days.min() >= last and days.len() <= TAIL_GAME_DAYS)
    # `current`, not `live`: the final night's games are logged before the release holds them, too.
    if build_game and current and lags:
        built = _built_games(gone["game_id"].sort().to_list(), build_game, log)
        if built:
            poss = pl.concat([poss, *built], how="diagonal_relaxed")
            have, gone = split()
    if gone.height:
        days = gone["game_date"].unique().sort()
        if not (live and lags):
            raise ValueError(
                f"season {season}: {gone.height} logged games have no possessions in {repo}:{tag}, the first "
                f"{days[0]} and the latest {days[-1]}"
            )
        # Rate through the last complete day: a day with some of its games would count for some players only.
        print(
            f"::warning::season {season}: {gone.height} logged games from {days[0]} on have no possessions "
            "yet; rated through the day before",
            flush=True,
        )
        games = games.filter(pl.col("game_date") < days[0])
    return poss.join(games, on="game_id", how="inner")


def _built_games(
    game_ids: list[str], build_game: Callable[[str], pl.DataFrame], log: pl.DataFrame
) -> list[pl.DataFrame]:
    """The games ``build_game`` builds whole: possession points equal to the game log's final score.

    They are equal in all 2,884 regular-season games of 2024-25 through 2026-12-20 (checked 2026-12-22), so
    a game that differs was captured part way or is missing a period: it is left out with a warning.
    """
    final = dict(
        log.group_by(pl.col("game_id").cast(pl.Utf8).str.zfill(10))
        .agg(pl.col("pts").cast(pl.Int64).sum())
        .iter_rows()
    )
    out = []
    for gid in game_ids:
        try:
            p = build_game(gid)
            why = f"{p['points'].sum()} points, final {final[gid]}" if p.height else "no possessions"
            ok = p.height > 0 and p["points"].sum() == final[gid]
        except Exception as e:  # noqa: BLE001 - a missing or torn capture is this game's problem only
            ok, why = False, f"{type(e).__name__}: {e}"
        if ok:
            out.append(p.with_columns(pl.col("game_id").cast(pl.Utf8).str.zfill(10)))
        else:
            print(f"::warning::game {gid} not built from the raw store ({why})", flush=True)
    print(f"current-impact: {len(out)} of {len(game_ids)} new games built from the raw store", flush=True)
    return out


def with_prior(rated: pl.DataFrame, prior: pl.DataFrame) -> pl.DataFrame:
    """``rated`` (rows of one date) with that date's own box prior in force instead of the one it was read at.

    A rating is the prior plus the filter's deviation, and a date's deviation comes from the games before it,
    so the prior in force on the date only shifts the level (a player the prior does not list gets 0).
    """
    own = prior.select("player_id", _o="o_prior", _d="d_prior")
    return (
        rated.join(own, on="player_id", how="left", maintain_order="left")
        .with_columns(pl.col("_o", "_d").fill_null(0.0))
        .with_columns(
            o_current_impact=pl.col("o_current_impact") - pl.col("o_prior") + pl.col("_o"),
            d_current_impact=pl.col("d_current_impact") - pl.col("d_prior") + pl.col("_d"),
            o_prior="_o",
            d_prior="_d",
        )
        .with_columns(current_impact=pl.col("o_current_impact") + pl.col("d_current_impact"))
        .select(rated.columns)
    )


def eval_dates(game_dates: pl.Series, *, latest: bool = False) -> list[dt.date]:
    """Opening night, then every :data:`STEP_DAYS` days through the season's last game day.

    ``latest`` adds the day after the last game day (a rating reads the games before its date, so without it
    the days since the last weekly date are rated nowhere).
    """
    d0, d1 = game_dates.min(), game_dates.max()
    out = [d0 + dt.timedelta(days=k) for k in range(0, (d1 - d0).days + 1, STEP_DAYS)]
    return [*out, d1 + dt.timedelta(days=1)] if latest else out


class StatLines:
    """The per-stat box line of any date (``stat_line`` at the frozen NBA settings), each stat's filter run once.

    Args:
        games: ``player_stat_games`` rows of every season so far, sorted by player, date and game.
    """

    def __init__(self, games: pl.DataFrame) -> None:
        self.games, self.seq = games, GameSequence(games)
        self.states = {
            s: stat_state(self.seq, games[f"{s}_x"].to_numpy(), games[f"{s}_n"].to_numpy(), NBA_STAT_MEMORY[s])
            for s in STAT_EXPOSURE
        }

    def __call__(self, as_of: dt.date, season: int) -> pl.DataFrame:
        return stat_line(self.games, NBA_STAT_MEMORY, as_of, season, seq=self.seq, states=self.states)


def build_nba_current_impact(
    seasons: list[int],
    out_dir,
    *,
    compile_season: Callable[[int], Optional[pl.DataFrame]],
    leaguegamelog: Fetch,
    playerindex: Fetch,
    biostats: Fetch,
    models: Optional[dict[int, BoxPriorModel]] = None,
    start: int = CURRENT_IMPACT_START,
    stat_memory: bool = False,
    stat_start: int = STAT_GAMES_START,
) -> list[dict]:
    """Write ``nba_current_impact_{season}.parquet`` for each season END year in ``seasons``.

    The filter runs over every regular season from :data:`CURRENT_IMPACT_START` to ``max(seasons)``, with a
    window box prior (``current_impact_prior``: the 365 days of box lines before the date, scored with that
    season's BB-D38 model) at each as-of date. A season's file holds its as-of dates (:func:`eval_dates`);
    the newest one's also holds its latest game day and the day after, which move forward with every run: the
    ratings before and after the last night of games. The game day is the previous run's newest date, rated the
    same way, and adding it changes no other date (:func:`with_prior`).
    ``season`` is that season (opening night included) and ``off_poss`` / ``def_poss`` count its
    possessions before the date (0 on opening night), and a player is listed while his last game is
    within :data:`ACTIVE_DAYS` of the date. No uncertainty column: the filter's SDs
    (:data:`UNVALIDATED_COLUMNS`) are not validated yet, so they are dropped.
    Zero is league average: each date's ratings are shifted by one amount per side
    (``center_current_impact``), so gaps between players and ranks don't move.

    Args:
        seasons: Season END years to write (2026 = 2025-26); each needs a box prior model.
        out_dir: Output directory.
        compile_season: END year -> the season's regular-season possessions (``compile_nba_season``), or
            ``None`` when the season has no games yet (its game log captured with 0 rows). Only the newest
            season may: it is then not written. ``None`` for an earlier season raises ``ValueError``.
        leaguegamelog / playerindex / biostats: The season-level fetches (store-backed in the CLI).
        models: ``{season: BoxPriorModel}``; default :func:`load_box_prior_models` (of
            :data:`STAT_MODELS_PATH` with ``stat_memory``: a model only fits the lines it learned from).
        start: The filter's first season (its possessions and box lines are read, plus the box lines
            of the season before it for the window prior).
        stat_memory: Build the per-stat version instead (module docstring): the same files and columns, the
            prior scored on each player's per-stat line and the filter's SDs fitted with it.
        stat_start: The first season the per-stat lines remember; every season from it on is compiled.
            Read only with ``stat_memory``.

    Returns:
        ``[{"season", "rows", "path"}]`` per season written.
    """
    if models is None:
        if stat_memory and height_free():
            raise ValueError(f"the per-stat version has no models without height: unset {HEIGHT_FREE_ENV}")
        models = load_box_prior_models(STAT_MODELS_PATH if stat_memory else None)
    want = sorted(seasons)
    if want[0] < start:
        raise ValueError(f"seasons start at {want[0]}, before the filter's first season {start}")
    run = range(start, want[-1] + 1)
    missing = [s for s in run if s not in models]
    if missing:
        raise ValueError(f"no box prior model for seasons {missing}")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    def logs(end_year: int) -> tuple[pl.DataFrame, pl.DataFrame]:
        lg = nba_box_logs(
            f"{end_year - 1}-{end_year % 100:02d}",
            season_type="Regular Season",
            fetch=leaguegamelog,
        )
        return lg["player"], lg["team"]

    # The newest season first: before opening night (October) it has no games, and finding that out
    # before compiling every earlier season saves the whole filter run.
    newest = run[-1]
    compiled = {newest: compile_season(newest)}
    if compiled[newest] is None:
        print(f"current-impact: season={newest} has no games yet; not written", flush=True)
        want = [w for w in want if w != newest]
        if not want:
            return []
        run = range(start, newest)

    def season_poss(end_year: int) -> Optional[pl.DataFrame]:
        raw = compiled.pop(end_year) if end_year in compiled else compile_season(end_year)
        if raw is None:  # only the newest season may have no games yet
            raise ValueError(
                f"season {end_year}: its game log is captured with 0 rows, but the filter runs through "
                f"{run[-1]}"
            )
        return regular_possessions(raw)

    # Per-stat version: the player-games of every season read so far. A line reads only the games before its date.
    memory: list[pl.DataFrame] = []

    def remember(end_year: int, season: tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]) -> None:
        if stat_memory and season[0].height:
            p = season[0].with_columns(pl.lit(end_year, pl.Int64).alias("season"))
            memory.append(player_stat_games(season[1], p))

    if stat_memory:
        for s in range(stat_start, start - 1):
            remember(s, (season_poss(s), *logs(s)))

    poss_all, priors, dates, night = [], [], {}, None
    prev = None
    for s in run:
        s_str = f"{s - 1}-{s % 100:02d}"
        poss = season_poss(s).with_columns(pl.lit(s, pl.Int64).alias("season"))
        lp, lt = logs(s)
        if prev is None:
            prev = (season_poss(s - 1), *logs(s - 1))
            remember(s - 1, prev)
        bio = season_bio(
            nba_player_ages(s_str, fetch=biostats), playerindex(season=s_str, league_id="00")
        )
        cat = [pl.concat([a, b], how="diagonal_relaxed") for a, b in zip(prev, (poss, lp, lt))]
        if poss.height == 0:
            raise ValueError(f"season {s} has no regular-season possessions")
        # Only the newest season: an extra date in an earlier one would move every later weekly rating a little
        # (the filter re-reads the prior at each date), away from what is published.
        dates[s] = eval_dates(poss["game_date"], latest=s == run[-1])
        lines = None
        if stat_memory:
            remember(s, (poss, lp, lt))
            lines = StatLines(pl.concat(memory).sort("player_id", "game_date", "game_id"))

        def prior(d: dt.date) -> pl.DataFrame:
            line = lines(d, s) if lines else None
            return current_impact_prior(cat[1], cat[2], cat[0], bio, models[s], d, line=line)

        priors += [prior(d) for d in dates[s]]
        last = poss["game_date"].max()
        if s == run[-1] and last not in dates[s]:
            # Kept out of `priors`: the filter would re-read it for that night's games and move the newest date.
            night = (last, prior(last))
            dates[s] = sorted([*dates[s], last])
        poss_all.append(poss)
        prev = (poss, lp, lt)
        print(f"current-impact: season={s} poss={poss.height:,} dates={len(dates[s])}", flush=True)

    every = [d for s in want for d in dates[s]]
    rate = partial(nba_current_impact, params=NBA_STAT_MEMORY_PARAMS) if stat_memory else nba_current_impact
    played = pl.concat(poss_all, how="diagonal_relaxed")
    cur = rate(played, pl.concat(priors), every)
    if night:
        on = pl.col("as_of") == night[0]
        cur = pl.concat([cur.filter(~on), with_prior(cur.filter(on), night[1])]).sort("as_of", "player_id")
    # After the night's prior goes in, so every published date has the same zero: the average over the
    # possessions of the 365 days before it. Every player on a date moves by the same amount.
    cur = center_current_impact(cur, played)
    results = []
    for s in want:
        f = (
            cur.drop(UNVALIDATED_COLUMNS)
            .filter(pl.col("as_of").is_in(dates[s]))
            .filter(pl.col("last_game_date") >= pl.col("as_of") - pl.duration(days=ACTIVE_DAYS))
            # sdv-py's season/possessions are those of the last game before the date: at opening
            # night last season's. Publish the date's own season and its possessions (none yet).
            .with_columns(
                *[
                    pl.when(pl.col("season") == s).then(pl.col(c)).otherwise(0).alias(c)
                    for c in ("off_poss", "def_poss")
                ],
                pl.lit(s, pl.Int64).alias("season"),
            )
        )
        path = out_dir / f"nba_current_impact_{s}.parquet"
        f.write_parquet(path)
        f.write_csv(path.with_suffix(".csv"))
        write_rds(f, path.with_suffix(".rds"), cls=list(RDS_CLASS))
        results.append({"season": s, "rows": f.height, "path": str(path)})
        print(f"current-impact: season={s} rows={f.height} -> {path}", flush=True)
    return results
