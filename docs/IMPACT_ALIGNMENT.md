# NBA regular-season release alignment

The model publisher now verifies the parquet files before the first impact
upload, including dry runs. A plain build remains local. The nightly default
reads the published possessions, and an explicit alternate lineup build is
checked against that same public contract. The producer card
`nba_player_impact_card.json` stores `seasons[].alignment` with SHA-256 over
the exact possession, schedule and impact bytes, the producer commit, lineup
choice, source, penalty, game IDs, last date and fit diagnostics. Hashes are
validation inputs. Only `fit_source=release` also checks that the fit read the
same possession bytes. Older rows without this entry remain unverified.

The three tags can change independently. Consumers should reject a changed
hash and retry a consistent snapshot. A failed impact upload withholds the
new card. Neither the diagnostic commands nor a failed preflight publishes
or backfills data. Release approval is separate. Playoff rows are covered by
the file digest, not by the regular-season statistical comparison.

From the repository root, use local captures in flat directories. The public
directory must contain `nba_schedule_YEAR.parquet`,
`nba_possessions_YEAR.parquet` and `nba_player_impact_YEAR.parquet`.
The retained directory needs only the earlier possessions.

```sh
PYTHONPATH=python uv run --frozen python -m nba_model_publish.history_audit PUBLIC RETAINED new-report.json
PYTHONPATH=python uv run --frozen python -m nba_model_publish.coverage PUBLIC 2027 --through 2026-12-19
```

The first command writes a new report with digests, game deltas, player-set
differences, count discrepancies and rating errors. The second prints both
fits and deliberately exits nonzero on partial coverage. The 2026-12-22
snapshot held 20 games beyond that date (0022600400 through 0022600419).
Excluding 3,927 rows for those games matched all 499 players, both totals and
the rating limits. That result cannot certify a later schedule.

## Publishing safely

On a direct release fit every player's possession counts must match.
A separate raw compile can use different on-floor assignments. In that case
the contract requires identical players, both aggregate totals, the same
correlation and error limits, and records any individual count differences.

The manual workflow serializes its runs. The nightly and manual workflows
check release digests before data, before sidecars, and after both writes.
A stale base or replacement asset fails the job. GitHub allows no atomic
transaction across these tags. Avoid overlapping independent publishers.
After a failed write or a concurrent run, reconcile all affected seasons
together with `impact --publish`, including the preflight and both sidecars.
Generic upload and D38 append cannot replace the canonical release. Stage
D38 changes locally and upload to a separate tag if needed.

## Audit before the 2026-12-22 20:28 UTC refresh

Hold schedule, ratings, calculation code and NBA ridge penalty
(2682.6957952797247) fixed and swap only the possessions. Use the end year.
The release and retained columns give the signed difference from published
player appearances **per side**. The games column counts changes to
complete-lineup row counts between the two possession files. Player counts
are for shared IDs whose totals differ on either side under the retained
input. The final column is the largest absolute offensive or defensive
rating error among shared IDs for that same input.

| Year | Release | Retained | Games | Players | Max error |
|---|---:|---:|---:|---:|---:|
| 1997 | 565 | 105 | 141 | 139 | 0.6586 |
| 1998 | 815 | 0 | 149 | 137 | 0.2086 |
| 1999 | 250 | 0 | 68 | 115 | 0.2500 |
| 2000 | 320 | 0 | 86 | 147 | 0.2179 |
| 2001 | -5 | -35 | 51 | 358 | 0.2749 |
| 2002 | 305 | 0 | 73 | 149 | 0.3070 |
| 2003 | 280 | 0 | 69 | 143 | 0.2316 |
| 2004 | 155 | 0 | 57 | 149 | 0.2384 |
| 2005 | -10 | 0 | 74 | 151 | 0.3110 |
| 2006 | 155 | 0 | 70 | 193 | 0.3166 |
| 2007 | -210 | 0 | 71 | 194 | 0.2371 |
| 2008 | -555 | 0 | 93 | 170 | 0.2941 |
| 2009 | 60 | 0 | 82 | 134 | 0.3273 |
| 2010 | 245 | 0 | 91 | 127 | 0.2321 |
| 2011 | 90 | 0 | 84 | 142 | 0.2494 |
| 2012 | 185 | 0 | 74 | 165 | 0.2529 |
| 2013 | -245 | 0 | 111 | 228 | 0.3753 |
| 2014 | 25 | 0 | 81 | 234 | 0.3589 |
| 2015 | -705 | 0 | 107 | 210 | 0.3269 |
| 2016 | 385 | 0 | 82 | 4 | 0.0696 |
| 2017 | 240 | 0 | 76 | 2 | 0.0682 |
| 2018 | 100 | 0 | 36 | 0 | 0.0000 |
| 2019 | -55 | 0 | 47 | 2 | 0.0348 |
| 2020 | 80 | 0 | 25 | 0 | 0.0000 |
| 2021 | 50 | 0 | 32 | 2 | 0.0969 |
| 2022 | 20 | 0 | 25 | 2 | 0.1154 |
| 2023 | 110 | 0 | 42 | 0 | 0.0000 |
| 2024 | 90 | 0 | 26 | 0 | 0.0000 |
| 2025 | 60 | 0 | 16 | 4 | 0.0431 |
| 2026 | 0 | 0 | 0 | 6 | 0.0355 |

The retained files restore both totals in 28 seasons. Only ten also meet
identity and numerical limits (both correlations at least 0.9999 and
absolute gaps no greater than 0.1). Treat these historical extensions of the
2025–26 comparison as diagnostics. Do not backfill on the strength of totals.

* In 1997 and 2001 even the retained files differ by +21 and −7 possessions.
  Their retained regular rows have no incomplete lineups. The first changed
  games between snapshots are 0029600002 (165 versus 164 complete rows) and
  0020000017 (182 versus 181). The largest 1997 rating discrepancy belongs
  to player 291. The raw event history is needed before attributing the gaps.
* Four published players disappear from both fitted rosters. For 2000 it is
  1872 (one offensive and two defensive appearances), for 2001 it is 1950
  (zero and one), for 2002 it is 54 (seven and six), and for 2014 it is
  203147 (six and four). Check substitutions and the original lineup provider.
* In 2022 only two retained player counts differ. Player 1630596 has four
  extra possessions on each side and 1630698 is short by four on each side.
  The latter has a 0.115431 defensive gap. A lineup attribution difference
  remains possible even with identical season totals. Original fitted
  lineups are required to localize the substitution.
* In 2025 the public file adds a net 12 possessions. Changing only the
  input restores both totals and lowers maximum errors from 0.136/0.172
  to 0.032/0.043 on the same 569 players. Four player counts still differ.
  The public 2026 control passes on 582 players.

No penalty tuning or player substitutions were used. Without the original
training inputs these observations cannot establish a unique historical
cause. Compare game-level lineups against the producer archives and reproduce
the complete fit before proposing a correction.

## After the 2026-12-22 refresh

A second check of 93 SHA-256 verified files found all 31 fits through
2026–27 now matched, with zero player-count differences and maximum rating
error below 6e-15. The active season now includes the Dec 20–21 games.
Coverage still blocks three historical seasons. Possession points disagree
with the schedule for 0029600070, 0029600332, 0029600370 and 0020300778.
Game 0021201214 has no possession rows. Resolve those source differences
before including the affected years in a complete republication.

## Rehearse a local card and recovery

Download a consistent season snapshot into a separate folder. Include the three
parquet files above and the original model card. Capture four independent asset
digests from the matching GitHub release metadata as a single JSON object keyed
by filename, each value the complete `sha256:...` string. The digest inventory
must come from a trusted snapshot, never from hashing the files being checked.

```sh
PYTHONPATH=python uv run --frozen python -m nba_model_publish.rehearse snapshot digests.json 2027 pilot
# In a separate sportsdataverse-py checkout at 4baa610a9cb7c7359804d90562a67074d8587dd8
# The producer SDK pin predates this reader. Keep that pin unchanged.
python -m tools.verified_nba_release /absolute/path/to/pilot 2027
```

The command verifies all four digests, row count, game coverage, cutoff,
player IDs, every player's possession counts, the fixed-penalty RAPM fit and
factor sums. It writes only into a new directory. A card marked
`local_rehearsal` and `fit_source=local-replay` identifies the replay revision.
It cannot establish which inputs a historical build read and must never be
uploaded. The original card digest identifies that separate source.

On stale or partial inputs, retain the previous verified directory. Retrieve
the entire snapshot and digest inventory again and retry into a fresh folder.
On an interrupted write, ignore the new directory until the card is present
and the reader succeeds. This command never calls the upload path.

The 2026-12-22 rehearsal used the 2027 producer files through December 21.
The card under `tests/fixtures/impact_replay` comes from the
`sportsdataverse/sportsdataverse-data` release tag `nba_player_impact`,
SHA-256 `f3b133474254473712393e77d3771efe59f28049d31a74c581d9f3679e1b42ca`.

## Release controls and the retained archive

The parquets committed to this repository are not a synchronized copy of
three GitHub releases. In particular, the December 22 impact refresh replaced
the 2025 impact parquet while the earlier possessions remained. That pair
has 60 fewer possessions per side in the refit, and 424 players have different
counts. The archive check requires that exact pair to fail, then rechecks the
previously matching impact bytes from `c7fe6bef`. The retained positive fixture
in `tests/fixtures/impact_replay` is the unchanged file from that commit at
`nba_stats/player_impact/parquet/nba_player_impact_2025.parquet`. When either
retained input changes the positive check uses the repository files directly.

Also exercise the actual published snapshots independently of the repository
archive. Supply one flat folder with the shared release card, all three
parquets for each of 2025, 2026 and 2027, and `digests.json` covering those
ten files as described above.

```sh
NBA_IMPACT_SNAPSHOT=/absolute/path/to/snapshot uv run --frozen pytest -q tests/test_impact_alignment.py
```

Both completed years must retain 1,230 games and the expected player counts.
Every season must match the captured release bytes, full regular-season
coverage, per-player counts and the fixed-penalty fit before staging succeeds.

For the negative historical comparison, the 2022 fixture in the same folder
selects `season`, `season_type`, `player_id`, `off_poss`, `def_poss`, `o_rapm`
and `d_rapm` from the original 2022 impact at `6ff22eab`. Original SHA-256
`fc817bb1f50f4254814322f027ae36ccd448c930751aa1b31df8ab485b22c72d`.
The 2022 test still requires equal aggregate possession counts, two individual
count differences and a failed fit. Later impact-only refreshes changed the
nature of the disagreement.
