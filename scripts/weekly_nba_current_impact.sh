#!/usr/bin/env bash
# Current-season nba_current_impact (BB-D39) from a local raw store: build and publish.
#
# Superseded as a schedule by .github/workflows/daily_nba_current_impact.yml, which
# publishes the same file every day in season (owner decision 2026-12-22). Kept to run
# the build by hand from the droplet's raw store; the Tuesday cron below is to be removed.
#
# The product is one row per player per as-of date: opening night, every 7 days
# after it (Tuesdays in 2026-27), the latest game day and the day after it, each from the
# games BEFORE that date. Each run
# rebuilds the whole season up to today, so a missed week loses nothing; the next
# run writes every as-of date again.
#
# Store-backed and read-only: it reads the committed hoopR-nba-stats-raw store
# (--raw-store-dir) and never calls stats.nba.com, so it needs no proxy. It is
# heavy in CPU and memory (the box-prior filter compiles every season from 2006),
# so the cron runs it under a memory cap and outside the 10:00-14:10 ET window.
#
# Old cron (droplet, ET): 0 15 * 1-6,11,12 2 -- Tuesday afternoon, after the 08:00 raw
# capture has stored Monday's games. Late-October Tuesdays are skipped on purpose:
# a day-of-month field would OR with the weekday and run daily. The first November
# run writes the October as-of dates too.
#
# Before the opener the season's game log is captured with 0 rows: the run builds
# nothing and exits 0. Past Nov 15 of the start year an empty log is a data fault and
# the run exits 1 (cron_alert fires). A season that opens later than that (2011-12 on
# Dec 25, 2020-21 on Dec 22) alerts every Tuesday until its opener; that is expected.
#
#   0 15 * 1-6,11,12 2 cd /mnt/sdv_repos/hoopR-nba-stats-data && mkdir -p logs && systemd-run --scope -q -p MemoryMax=12G bash scripts/weekly_nba_current_impact.sh --publish >> logs/cron_weekly_current_impact_$(date -u +\%Y\%m\%d).log 2>&1 || /mnt/sdv_repos/bin/cron_alert.sh sportsdataverse/hoopR-nba-stats-data weekly-current-impact logs/cron_weekly_current_impact_$(date -u +\%Y\%m\%d).log
#
# Release only, no commit: the published 2007-2026 assets live on the
# nba_current_impact tag and nowhere in the tree (models/REGISTRY.md).
#
# Usage: weekly_nba_current_impact.sh [SEASON] [--publish | --dry-run] [extra CLI args]
#   SEASON is an optional END year (2027 = 2026-27); it defaults to the current season.
#   Without --publish it builds only (the CLI's default for this family).
set -uo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR" || exit 1

# Sync the venv to uv.lock first, as nightly_nba_impact.sh does: this job runs .venv's
# python directly, so a merged sportsdataverse pin bump would never reach it otherwise.
if [ -z "${HOOPR_NBA_STATS_PYBIN:-}" ] && command -v uv >/dev/null; then
  uv sync -q --frozen --inexact || { echo "FATAL: uv sync --frozen failed" >&2; echo "EXIT=1"; exit 1; }
fi

PY="${HOOPR_NBA_STATS_PYBIN:-}"
if [ -z "${PY}" ]; then
  for cand in .venv/Scripts/python.exe .venv/bin/python; do
    if [ -x "${cand}" ]; then PY="${cand}"; break; fi
  done
fi
[ -n "${PY}" ] || { echo "FATAL: no venv python (uv sync first, or set HOOPR_NBA_STATS_PYBIN)" >&2; echo "EXIT=1"; exit 1; }

# NBA seasons are END years with an October rollover (same rule as nightly_nba_impact.sh).
if [[ "${1:-}" =~ ^[0-9]{4}$ ]]; then
  SEASON="$1"; shift
else
  YEAR=$(date -u +%Y); MONTH=$(date -u +%m)
  if [ "$MONTH" -ge 10 ]; then SEASON=$((YEAR + 1)); else SEASON=$YEAR; fi
fi

RAW_STORE="${NBA_RAW_STORE:-/mnt/sdv_repos/hoopR-nba-stats-raw/nba_stats/json}"
[ -d "${RAW_STORE}" ] || { echo "FATAL: raw store ${RAW_STORE} not found (set NBA_RAW_STORE)" >&2; echo "EXIT=1"; exit 1; }
# Possession cache: the CLI default (~/.sdv_py_nba_cache/possessions), the same one
# nightly_nba_impact.sh uses, so this season's games are already compiled each night and
# only older seasons fill on the first run. Set SDV_PY_NBA_CACHE_DIR, or pass --cache-dir,
# to use another. (/data/nba_possessions on the droplet held 342 old games on 2026-12-02.)

# One run at a time: a manual run during the cron's run would race it on the same
# release assets. Non-blocking, so an overlapping run skips instead of queueing.
if command -v flock >/dev/null; then
  exec 9>"${TMPDIR:-/tmp}/nba_current_impact.lock"
  flock -n 9 || { echo "another current-impact run holds the lock; skipping"; echo "EXIT=0"; exit 0; }
fi

# A scratch dir, never a repo path: nothing from this build is committed.
OUT_DIR="$(mktemp -d "${TMPDIR:-/tmp}/nba_current_impact_${SEASON}.XXXXXX")"
trap 'rm -rf "${OUT_DIR}"' EXIT

echo "[$(date -u +%FT%TZ)] current-impact season=${SEASON} raw=${RAW_STORE} cache=${SDV_PY_NBA_CACHE_DIR:-cli-default} args=$*"
"$PY" -m nba_model_publish current-impact \
  --seasons "$SEASON" \
  --out "$OUT_DIR" \
  --raw-store-dir "$RAW_STORE" \
  --repo sportsdataverse/sportsdataverse-data \
  --tag nba_current_impact \
  "$@"
rc=$?
echo "[$(date -u +%FT%TZ)] current-impact done rc=${rc}"
echo "EXIT=$rc"
exit "$rc"
