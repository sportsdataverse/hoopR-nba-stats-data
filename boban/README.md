# BOBAN

What the build needs for the three `boban_*` columns (`python/nba_model_publish/boban.py`).

| file | what it is |
|---|---|
| `history.parquet` | the three columns of every finished season, 1998 on |
| `pack_<season>.zip` | everything fitted before that season: settings, aging curve, models of box stats, each player's rating |
| `rate.py` | rates the season in progress from its pack, the released files and the raw store |
| `pyproject.toml`, `uv.lock` | the environment `rate.py` runs in |

`rate.py` has its own environment because it needs a later sportsdataverse than the one the other columns of
`nba_player_impact` were published with. The package versions are exact: a pack holds fitted scikit-learn models, which
load only in the version that saved them.

## No height or listed position

The pack here was fitted with `SDV_JOINT_IMPACT_HEIGHT_FREE=1`: every player is given the same height and listed
position, the box priors are trained without the two inputs, and the settings that read height are held at 0. Set the
variable for every stage below, or the new pack reads height again. `rate.py` needs no flag: the pack says which it is.

## Before each October

The nightly build stops with an error when the new season's pack is missing. Make it once the last season is over, in
a checkout of sportsdataverse-py:

```sh
python tools/models/joint_impact/every_step.py --help   # the stages; `pack` writes the file
```

1. Fit the settings again with the finished season included (stages `seasons` to `more`, then `height.py` and
   `margin_lineup.py` beside it), or keep the old ones.
2. Run the `pack` stage for the new season, with `--season-games` set to the regular-season games the season is
   scheduled to have (1,230). It writes `pack_<season>.zip` and `ratings_before_<season>.parquet`. With the count,
   a first-year player's possessions are read at the season's pace while the season is under way; without it they
   are read as they are, and every first-year player starts the season rated as one who barely plays.
3. Copy the pack here, and the three columns of `ratings_before_<season>.parquet` over `history.parquet`.
4. Move the sportsdataverse commit in `pyproject.toml` to the one that made the pack and run `uv lock --project boban`.
5. Publish the finished seasons again only on purpose: a full rebuild with `nba_models.yml` reads `history.parquet`.
