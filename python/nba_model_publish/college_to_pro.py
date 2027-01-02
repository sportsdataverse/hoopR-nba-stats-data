"""Stage 16: men's college seasons linked to the NBA draft and NBA careers.

``college-to-pro`` writes two tables:

* ``nba_players_from_college``: one row per NBA person, every draft pick from 2003 on plus every undrafted
  player first seen in the NBA from 2003-04 on, linked to an ESPN college id or not;
* ``mens_college_seasons_to_nba``: one row per ESPN college id and season from 2002-03 on (END years), with
  the later draft slot and NBA totals where the player is linked.

A link is made on the first of five keys that finds one (:func:`link_players`), and an ESPN id alone is never
enough: up to about 2006 ESPN's college and NBA sites gave the same number to different people. Where two
keys cover the same person they have to agree, or the build stops (:func:`check`). On the seasons through
2025-26, 1,034 of the 1,042 players drafted out of college from 2005 on are linked.

Every input is a published release (``INPUTS``); no stats.nba.com or ESPN call. There is no birth date in the
tables on purpose: the sources hold one far more often for players who reached the NBA, so having one would
give the answer away to a model.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, Optional

import polars as pl
from nba_data_build.reshape.io import RDS_CLASS
from sportsdataverse._common_crosswalk_basketball import jaro_winkler, normalize_name
from sportsdataverse._rds import write_rds

from .best_stretches import publish
from .centering import SHIFTS_STEM, as_built
from .refit_check import last_finished_season
from .release_inputs import fetch

TAG = "nba_college_to_pro"
PEOPLE = "nba_players_from_college"
SEASONS = "mens_college_seasons_to_nba"
#: The first draft and the first ESPN college season covered.
FIRST_DRAFT = 2003
#: Two names agree at this Jaro-Winkler similarity, after normalizing.
SAME_NAME = 0.85
#: Lowest share of players drafted out of college from 2005 on that must be linked. Observed 2026-12-25:
#: 1,034 of 1,042 (.992) over 2005 to 2026, never under .97 in a year. Never lower it to pass a build.
MIN_LINKED = 0.985
MIN_LINKED_YEAR = 0.95
FIRST_LINKED_DRAFT = 2005

#: name in ``inputs`` -> (release tag, file name with ``{y}``, first season).
INPUTS: dict[str, tuple[str, str, Optional[int]]] = {
    "value": ("mbb_player_value", "mbb_player_value_{y}.parquet", 2006),
    "stats": (
        "espn_mens_college_basketball_player_season_stats",
        "player_season_stats_{y}.parquet",
        2003,
    ),
    "core": ("espn_mens_college_basketball_player_core", "player_core_{y}.parquet", 2003),
    # the file is named by the season after the draft: the 2018 draft is draft_2019
    "draft": ("nba_stats_draft", "draft_{y}.parquet", 1997),
    "bio": ("nba_stats_leaguedash", "player_bio_{y}.parquet", 1997),
    "impact": ("nba_player_impact", "nba_player_impact_{y}.parquet", 1997),
    "crosswalk": ("nba_crosswalk", "nba_player_crosswalk_{y}.parquet", 2002),
    "aliases": ("nba_groups", "nba_player_aliases.parquet", None),
}
_NOTES = (
    "Men's college basketball seasons linked to the NBA draft and NBA careers. nba_players_from_college: every "
    "NBA draft pick from 2003 and every undrafted player first seen from 2003-04, with the ESPN college id when "
    "one was found (college_match says how). mens_college_seasons_to_nba: every college player season on ESPN "
    "from 2002-03, with the later draft slot and NBA totals. ESPN hardly covers 2002-03 and 2003-04, so those drafts "
    "are mostly unlinked. Don't train on career totals where first4_complete is false. Built by "
    "hoopR-nba-stats-data/python/nba_model_publish college-to-pro."
)


def norm(name: Optional[str]) -> str:
    """The normalized name with leading initials joined: "J.P." and "JP" are one name."""
    parts = normalize_name(name or "").split()
    i = 0
    while i < len(parts) and len(parts[i]) == 1:
        i += 1
    return " ".join((["".join(parts[:i])] if i else []) + parts[i:])


def similarity(a: Optional[str], b: Optional[str]) -> float:
    return jaro_winkler(norm(a), norm(b))


def _surname(name: Optional[str]) -> list[str]:
    return normalize_name(name or "").split()[-1:]


def is_variant(a: Optional[str], b: Optional[str]) -> bool:
    """Cam / Cameron, Hayes / Hayes-Davis: one first name starts the other and a surname part is shared."""
    x, y = (norm(n).replace("-", " ").split() for n in (a, b))
    if len(x) < 2 or len(y) < 2:
        return False
    short, long = sorted((x[0], y[0]), key=len)
    parts = [{p for p in n[1:] if len(p) > 3} for n in (x, y)]
    return len(short) >= 2 and long.startswith(short) and bool(parts[0] & parts[1])


def _key(column: str) -> pl.Expr:
    return pl.col(column).map_elements(norm, return_dtype=pl.String)


def _pairwise(frame: pl.DataFrame, a: str, b: str, fn: Any, dtype: Any) -> pl.Series:
    return pl.Series([fn(x, y) for x, y in zip(frame[a], frame[b])], dtype=dtype)


def college_seasons(
    value: pl.DataFrame, stats: pl.DataFrame, last: int
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """``(seasons, teams)``: one row per ESPN college id and season, and every team's latest name.

    Box plus-minus where it exists (2006 on), ESPN's season averages for games and minutes. A player listed
    for two teams in a season keeps the one with the most minutes (or games).
    """
    v = (
        value.select(
            espn_id=pl.col("player_id").cast(pl.String),
            college_name="player",
            season=pl.col("season").cast(pl.Int64),
            team_id=pl.col("team_id").cast(pl.String),
            min="min",
            box_obpm="box_obpm",
            box_dbpm="box_dbpm",
            box_bpm="box_bpm",
        )
        .sort("min", "team_id", descending=[True, False], nulls_last=True)
        .unique(["espn_id", "season"], keep="first", maintain_order=True)
    )
    s = stats.filter(
        pl.col("category") == "averages", pl.col("stat_name").is_in(["gamesPlayed", "avgMinutes"])
    ).select(
        espn_id=pl.col("athlete_id").cast(pl.String),
        season=pl.col("season").cast(pl.Int64),
        stats_name="athlete_display_name",
        stats_team=pl.col("team_id").cast(pl.String),
        team_name="team_display_name",
        stat_name="stat_name",
        value="value",
    )
    # a few season lines carry another team's name under a team id: the season's most common name wins
    teams = (
        s.group_by("stats_team", "season", "team_name")
        .len()
        .sort("season", "len", "team_name")
        .group_by("stats_team")
        .agg(college_team=pl.col("team_name").last())
        .rename({"stats_team": "team_id"})
    )
    s = (
        s.group_by("espn_id", "season", "stats_team", "stats_name")
        .agg(
            gp=pl.col("value").filter(pl.col("stat_name") == "gamesPlayed").first(),
            mpg=pl.col("value").filter(pl.col("stat_name") == "avgMinutes").first(),
        )
        .sort("gp", "stats_team", "stats_name", descending=[True, False, False], nulls_last=True)
        .unique(["espn_id", "season"], keep="first", maintain_order=True)
    )
    seasons = (
        v.join(s, on=["espn_id", "season"], how="full", coalesce=True)
        .with_columns(
            college_name=pl.coalesce("college_name", "stats_name"),
            team_id=pl.coalesce("team_id", "stats_team"),
        )
        .drop("stats_name", "stats_team")
        .join(teams, on="team_id", how="left")
        .filter(pl.col("season") <= last)
    )
    return seasons, teams


def nba_people(draft: pl.DataFrame, bio: pl.DataFrame, last: int) -> pl.DataFrame:
    """Every pick from 2003 and every undrafted player who appeared from 2003-04, through ``last``."""
    picks = draft.select(
        nba_id=pl.col("person_id").cast(pl.String),
        player_name="player_name",
        draft_year=pl.col("season").cast(pl.Int64) - 1,
        draft_round="round_number",
        overall_pick="overall_pick",
        draft_team="team_abbreviation",
        organization="organization",
        organization_type="organization_type",
    ).filter(pl.col("draft_year") <= last)
    seen = (
        bio.with_columns(
            nba_id=pl.col("player_id").cast(pl.String), season=pl.col("season").cast(pl.Int64)
        )
        .filter(pl.col("season") <= last)
        .sort("season")
        .group_by("nba_id")
        .agg(
            bio_name=pl.col("player_name").last(),
            college=pl.col("college").drop_nulls().last(),
            country=pl.col("country").last(),
            bio_draft_year=pl.col("draft_year").last(),
            first_seen=pl.col("season").min(),
        )
        .with_columns(pl.col("college").replace({"None": None, "": None, " ": None}))
    )
    people = (
        picks.join(seen, on="nba_id", how="full", coalesce=True)
        .with_columns(
            player_name=pl.coalesce("player_name", "bio_name"),
            drafted=pl.col("overall_pick").is_not_null(),
        )
        .filter(
            pl.when("drafted")
            .then(pl.col("draft_year") >= FIRST_DRAFT)
            .otherwise(
                (pl.col("bio_draft_year") == "Undrafted") & (pl.col("first_seen") > FIRST_DRAFT)
            )
        )
    )
    if people["nba_id"].is_duplicated().any():
        raise ValueError("college-to-pro: an NBA id is drafted twice")
    from_college = pl.col("organization_type") == "College/University"
    return people.with_columns(
        school=pl.when(from_college).then("organization").when(~pl.col("drafted")).then("college"),
        # the draft, or the summer before an undrafted player's first NBA season
        class_year=pl.coalesce("draft_year", pl.col("first_seen") - 1),
        key=_key("player_name"),
    )


def _school_teams(known: pl.DataFrame, people: pl.DataFrame, teams: pl.DataFrame) -> pl.DataFrame:
    """``school`` (the NBA's name) -> ESPN ``school_team``: the majority among ``known`` links, else a name match."""
    learned = (
        known.group_by("school", "last_team")
        .len()
        .sort("len", "school", "last_team", descending=[True, False, False])
        .unique("school", keep="first", maintain_order=True)
        .select("school", school_team="last_team")
    )
    names = [(t, n.lower()) for t, n in teams.iter_rows() if n]

    def by_name(school: str) -> Optional[str]:
        """The one team called the school plus a mascot of one or two words, not "<school> State" and the like."""
        low = school.lower()
        hits = [
            team
            for team, name in names
            if name.startswith(low + " ")
            and len(name[len(low) :].split()) <= 2
            and not name[len(low) + 1 :].startswith(("state", "tech", "a&m", "st "))
        ]
        return hits[0] if len(hits) == 1 else None

    rest = people.select("school").drop_nulls().unique().join(learned, on="school", how="anti")
    guessed = rest.with_columns(
        school_team=pl.col("school").map_elements(by_name, return_dtype=pl.String)
    )
    return pl.concat([learned, guessed]).drop_nulls()


def _one_to_one(pairs: pl.DataFrame) -> pl.DataFrame:
    return pairs.filter(
        ~pl.col("nba_id").is_duplicated(), ~pl.col("espn_id").is_duplicated()
    ).select("nba_id", "espn_id")


def link_players(
    people: pl.DataFrame,
    seasons: pl.DataFrame,
    teams: pl.DataFrame,
    same_ids: pl.DataFrame,
    core: pl.DataFrame,
) -> tuple[pl.DataFrame, list[str]]:
    """``(links, conflicts)``: ``nba_id``, ``espn_id``, ``college_match``; and every disagreement between keys.

    The keys, first one wins:

    1. ``espn_id``: the same ESPN id in both leagues, and the names agree (or the surname does and the
       college career ended within a year of the draft, for nicknames);
    2. ``draft_slot``: draft year and pick on ESPN's college bio, and the names agree;
    3. ``name_school``: same name and school, the college career over before the draft;
    4. ``name_variant``: same school and a variant of the name;
    5. ``name_only``: same name, last season within a year of the draft, for a school no key could place.
    """
    career = (
        seasons.with_columns(key=_key("college_name"))
        .sort("season")
        .group_by("espn_id")
        .agg(
            last_season=pl.col("season").max(),
            college_name=pl.col("college_name").last(),
            last_team=pl.col("team_id").last(),
            key=pl.col("key").last(),
            all_teams=pl.col("team_id").unique(),
        )
    )
    by_id = same_ids.join(career.drop("key"), on="espn_id").join(
        people.select("nba_id", "player_name", "class_year"), on="nba_id"
    )

    def same_person(college: str, pro: str, class_year: int, last_season: int) -> bool:
        return similarity(college, pro) >= SAME_NAME or (
            _surname(college) == _surname(pro) and 0 <= class_year - last_season <= 1
        )

    rows = by_id.select("college_name", "player_name", "class_year", "last_season").iter_rows()
    by_id = by_id.filter(pl.Series([same_person(*r) for r in rows], dtype=pl.Boolean))

    slots = (
        core.filter(pl.col("draft_selection").is_not_null())
        .select(
            espn_id=pl.col("athlete_id").cast(pl.String),
            draft_year=pl.col("draft_year").cast(pl.Int64),
            overall_pick=pl.col("draft_selection").cast(pl.Int64),
            full_name="full_name",
        )
        .unique()
        .join(career.select("espn_id"), on="espn_id", how="semi")
    )
    by_slot = people.filter("drafted").join(slots, on=["draft_year", "overall_pick"])
    by_slot = by_slot.filter(
        _pairwise(by_slot, "full_name", "player_name", similarity, pl.Float64) >= SAME_NAME
    )

    known = (
        pl.concat([by_id.select("nba_id", "espn_id"), by_slot.select("nba_id", "espn_id")])
        .unique()
        .join(career, on="espn_id")
        .join(people.select("nba_id", "school"), on="nba_id")
        .drop_nulls("school")
    )
    schools = _school_teams(known, people, teams)
    placed = people.join(schools, on="school", how="left")
    years = pl.col("class_year") - pl.col("last_season")
    named = placed.join(career, on="key")
    by_school = _one_to_one(
        named.filter(
            years.is_between(0, 8), pl.col("all_teams").list.contains(pl.col("school_team"))
        )
    )
    by_name = _one_to_one(
        named.filter(
            years.is_between(0, 1), pl.col("school").is_not_null(), pl.col("school_team").is_null()
        )
    )
    same_school = (
        placed.drop_nulls("school_team")
        .join(
            seasons.select("team_id", "espn_id").unique(), left_on="school_team", right_on="team_id"
        )
        .join(career.drop("key", "last_team", "all_teams"), on="espn_id")
        .filter(years.is_between(0, 8))
    )
    by_variant = _one_to_one(
        same_school.filter(
            _pairwise(same_school, "player_name", "college_name", is_variant, pl.Boolean)
        )
    )

    keys = {
        "espn_id": by_id,
        "draft_slot": by_slot,
        "name_school": by_school,
        "name_variant": by_variant,
        "name_only": by_name,
    }
    found = pl.concat(
        frame.select("nba_id", "espn_id")
        .unique()
        .with_columns(college_match=pl.lit(k), order=pl.lit(i))
        for i, (k, frame) in enumerate(keys.items())
    )
    conflicts = [
        f"{nba_id}: {sorted(zip(match, ids))}"
        for nba_id, match, ids in found.group_by("nba_id")
        .agg("college_match", "espn_id")
        .filter(pl.col("espn_id").list.n_unique() > 1)
        .iter_rows()
    ] + [
        f"college id {espn_id}: NBA ids {sorted(ids)}"
        for espn_id, ids in found.group_by("espn_id")
        .agg(pl.col("nba_id").unique())
        .filter(pl.col("nba_id").list.len() > 1)
        .iter_rows()
    ]
    links = found.sort("order", "nba_id").unique("nba_id", keep="first", maintain_order=True)
    return links.drop("order"), sorted(conflicts)


def nba_careers(impact: pl.DataFrame, people: pl.DataFrame, last: int) -> pl.DataFrame:
    """Regular-season NBA totals per person, whole career and the first four seasons after the class year."""
    rows = impact.with_columns(
        nba_id=pl.col("player_id").cast(pl.String), season=pl.col("season").cast(pl.Int64)
    ).filter(pl.col("season_type") == "Regular Season", pl.col("season") <= last)
    if rows.select("nba_id", "season").is_duplicated().any():
        raise ValueError("college-to-pro: nba_player_impact repeats a player season")
    first4 = pl.col("season") <= pl.col("class_year") + 4
    return (
        rows.join(people.select("nba_id", "class_year"), on="nba_id")
        .group_by("nba_id")
        .agg(
            nba_seasons=pl.len().cast(pl.Int64),
            first_nba_season=pl.col("season").min(),
            last_nba_season=pl.col("season").max(),
            nba_games=pl.col("gp").sum(),
            nba_minutes=pl.col("min").sum().round(1),
            nba_war=pl.col("war").sum().round(3),
            first4_minutes=pl.col("min").filter(first4).sum().round(1),
            first4_war=pl.col("war").filter(first4).sum().round(3),
            best_adj_rapm=pl.col("adj_rapm").filter(pl.col("off_poss") >= 1000).max().round(3),
        )
    )


def build(
    inputs: dict[str, pl.DataFrame], last: int
) -> tuple[pl.DataFrame, pl.DataFrame, list[str]]:
    """``(people, seasons, conflicts)`` through the season END year ``last``."""
    seasons, teams = college_seasons(inputs["value"], inputs["stats"], last)
    persons = nba_people(inputs["draft"], inputs["bio"], last)
    same_ids = (
        pl.concat(
            [
                inputs["crosswalk"].select(nba_id="nba_player_id", espn_id="espn_athlete_id"),
                inputs["aliases"]
                .filter(pl.col("source") == "nba_stats")
                .select(nba_id="source_player_id", espn_id="athlete_id"),
            ]
        )
        .drop_nulls()
        .unique()
    )
    for column in ("nba_id", "espn_id"):
        if same_ids.schema[column] != pl.String:
            raise TypeError(
                f"{column} is {same_ids.schema[column]} in the crosswalk, expected String"
            )
    links, conflicts = link_players(persons, seasons, teams, same_ids, inputs["core"])
    totals = ["nba_seasons", "nba_games", "nba_minutes", "nba_war", "first4_minutes", "first4_war"]
    linked = (
        persons.join(links, on="nba_id", how="left")
        .join(nba_careers(inputs["impact"], persons, last), on="nba_id", how="left")
        .with_columns(
            pl.col(totals).fill_null(0),
            first4_complete=pl.col("class_year") + 4 <= last,
        )
    )
    on_season = [
        "nba_id",
        "drafted",
        "draft_year",
        "draft_round",
        "overall_pick",
        "college_match",
        *totals,
        "first4_complete",
        "best_adj_rapm",
    ]
    # ESPN goes on listing a season under some ids after the player left college: those rows are not his
    before = pl.col("season") <= pl.col("class_year")
    seasons = (
        seasons.join(
            linked.drop_nulls("espn_id").select("espn_id", "class_year", *on_season),
            on="espn_id",
            how="left",
        )
        .with_columns(pl.when(before).then(pl.col(on_season)).name.keep())
        .with_columns(class_year=pl.when(before).then("class_year"))
        .with_columns(years_before_class=pl.col("class_year") - pl.col("season"))
        .sort("season", "team_id", "espn_id")
    )
    span = (
        seasons.drop_nulls("nba_id")
        .group_by("nba_id")
        .agg(
            first_college_season=pl.col("season").min(), last_college_season=pl.col("season").max()
        )
    )
    people = (
        linked.join(span, on="nba_id", how="left")
        # box scores start in 2005-06: an earlier career is cut short
        .with_columns(college_history_complete=pl.col("first_college_season") >= 2006)
        .select(
            "nba_id",
            "player_name",
            "draft_year",
            "draft_round",
            "overall_pick",
            "draft_team",
            "organization",
            "organization_type",
            "country",
            "drafted",
            "school",
            "class_year",
            pl.col("espn_id").alias("college_espn_id"),
            "college_match",
            "first_college_season",
            "last_college_season",
            "college_history_complete",
            "first_nba_season",
            "last_nba_season",
            *totals,
            "best_adj_rapm",
            "first4_complete",
        )
        .sort("class_year", "overall_pick", "player_name", "nba_id", nulls_last=True)
    )
    return people, seasons, conflicts


def check(people: pl.DataFrame, seasons: pl.DataFrame, conflicts: list[str]) -> dict[str, Any]:
    """The card's numbers; raises ``ValueError`` naming every check that failed."""
    problems = [f"keys disagree on {len(conflicts)} players: {conflicts[:3]}"] if conflicts else []
    if people["nba_id"].is_duplicated().any():
        problems.append("an nba_id repeats")
    if people["college_espn_id"].drop_nulls().is_duplicated().any():
        problems.append("two people share a college id")
    if seasons.select("espn_id", "season").is_duplicated().any():
        problems.append("a college season repeats")
    if late := people.filter(pl.col("last_college_season") > pl.col("class_year")).height:
        problems.append(f"{late} college careers end after the draft")
    by_year = (
        people.filter("drafted", pl.col("school").is_not_null())
        .group_by("draft_year")
        .agg(players=pl.len(), linked=pl.col("college_espn_id").is_not_null().sum())
        .sort("draft_year")
    )
    covered = by_year.filter(pl.col("draft_year") >= FIRST_LINKED_DRAFT)
    share = covered["linked"].sum() / max(covered["players"].sum(), 1)
    if share < MIN_LINKED:
        problems.append(f"only {share:.1%} of players drafted out of college are linked")
    if low := covered.filter(pl.col("linked") < MIN_LINKED_YEAR * pl.col("players"))[
        "draft_year"
    ].to_list():
        problems.append(f"drafts linked below {MIN_LINKED_YEAR:.0%}: {low}")
    if problems:
        raise ValueError("college-to-pro: " + "; ".join(problems))
    return {
        "rows": {PEOPLE: people.height, SEASONS: seasons.height},
        "seasons_with_an_nba_link": int(seasons["nba_id"].is_not_null().sum()),
        "drafted_out_of_college": {str(y): [linked, n] for y, n, linked in by_year.iter_rows()},
        "matched_by": dict(
            people["college_match"].drop_nulls().value_counts().sort("college_match").iter_rows()
        ),
    }


def _shifts(repo: str, tag: str, folder: Path) -> Callable[[int], pl.DataFrame]:
    """``season -> that season's shifts file`` of the impact release, through the download folder."""

    def load(season: int) -> pl.DataFrame:
        (path,) = fetch(repo, tag, [f"{SHIFTS_STEM}_{season}.parquet"], folder)
        return pl.read_parquet(path)

    return load


def load(folder: Path, repo: str, last: int) -> dict[str, pl.DataFrame]:
    """Every input release, stacked over its seasons, through a download folder."""
    out = {}
    for name, (tag, pattern, first) in INPUTS.items():
        stop = last + 1 if name == "draft" else last
        files = (
            [pattern] if first is None else [pattern.format(y=y) for y in range(first, stop + 1)]
        )
        frames = [pl.read_parquet(p) for p in fetch(repo, tag, files, folder)]
        if name == "impact":  # careers are described by the ratings as built, before centering
            frames = [as_built(f, _shifts(repo, tag, folder)) for f in frames]
        out[name] = pl.concat(frames, how="diagonal_relaxed")
    return out


def run(args: Any) -> int:
    """CLI body of ``nba_model_publish college-to-pro``."""
    now = dt.datetime.now(dt.timezone.utc)
    last = args.last_season or last_finished_season(now.date())
    out = Path(args.out) / TAG
    out.mkdir(parents=True, exist_ok=True)
    people, seasons, conflicts = build(load(Path(args.inputs), args.repo, last), last)
    card = {
        "dataset": TAG,
        "producer": "hoopR-nba-stats-data/python/nba_model_publish college-to-pro",
        "last_season": last,
        **check(people, seasons, conflicts),
        "built_at": now.isoformat(timespec="seconds"),
    }
    for name, frame in ((PEOPLE, people), (SEASONS, seasons)):
        frame.write_parquet(out / f"{name}.parquet")
        frame.write_csv(out / f"{name}.csv")
        write_rds(frame, out / f"{name}.rds", cls=list(RDS_CLASS))
    (out / f"{TAG}_card.json").write_text(json.dumps(card, indent=2), encoding="utf-8")
    print(f"{TAG}: rows {card['rows']}, matched by {card['matched_by']}")
    return publish(out, TAG, _NOTES, args)
