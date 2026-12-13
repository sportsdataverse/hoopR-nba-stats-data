#!/usr/bin/env bash
# Droplet runner for the value stages 10-13 (shot-value, tracking-value, playtype,
# play-context): offline builds from this repo's committed shots tree and the
# committed hoopR-nba-stats-raw store, opt-in publish. No stats.nba.com call.
#
#   scripts/run_value_stages.sh [--stages a,b] [--seasons 2025|1997:2026]
#                               [--raw-store-dir DIR] [--publish] [--dry-run]
#
# --stages    default all four. --seasons default: the current season (END year,
#             October rollover) with --allow-partial, the in-season nightly shape:
#             its row floors are waived only until Nov 15 of the start year, then
#             count floors scale with the games played; level checks always run, and
#             a season with no input past Nov 15 fails the run. A season whose game
#             log is full (1230 games; fewer in short seasons) is held to the
#             complete-season checks.
#             A range is clamped per stage to its first season (tracking 2014,
#             playtype 2016) and run WITHOUT --allow-partial: every season is held
#             to the row floors.
# --raw-store-dir  the raw repo root or its nba_stats/json (default
#             $NBA_RAW_STORE, else /mnt/sdv_repos/hoopR-nba-stats-raw).
# --publish / --dry-run pass through; neither = build + card only, nothing uploaded,
#             and the build dir is kept (its path is printed) for inspection. A stage
#             that fails also keeps its build dir.
# Env: VALUE_STAGES_TIMEOUT (default 4h per stage; set 0 = none for a history rebuild,
#             such as play-context over 1997:2026), NBA_PC_CACHE_DIR
# (play-context: per-game possession cache root; the stage keeps its own subdir keyed by the
# sdv-py commit and the raw store's last rewrite, under $SDV_PY_NBA_CACHE_DIR when unset),
# HOOPR_NBA_STATS_PYBIN.
#
# Cron (droplet, ET; NOT installed, add by hand once a manual --publish run is
# checked), after nightly_nba_impact.sh on the same NBA window:
#   30 5 * 10-12,1-6 * cd /mnt/sdv_repos/hoopR-nba-stats-data && scripts/run_value_stages.sh --publish
set -uo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR" || exit 1

STAGES="shot-value,tracking-value,playtype,play-context"
SEASONS=""
RAW="${NBA_RAW_STORE:-/mnt/sdv_repos/hoopR-nba-stats-raw}"
PASS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --stages) STAGES="$2"; shift 2 ;;
    --seasons) SEASONS="$2"; shift 2 ;;
    --raw-store-dir) RAW="$2"; shift 2 ;;
    --publish|--dry-run) PASS+=("$1"); shift ;;
    *) echo "FATAL: unknown arg '$1'" >&2; exit 2 ;;
  esac
done
[ -d "${RAW}/nba_stats/json" ] && RAW="${RAW}/nba_stats/json"
[ -d "${RAW}" ] || { echo "FATAL: raw store ${RAW} not found" >&2; exit 1; }

PARTIAL=()
if [ -z "${SEASONS}" ]; then
  YEAR=$(date -u +%Y); MONTH=$(date -u +%m)
  if [ "$MONTH" -ge 10 ]; then SEASONS=$((YEAR + 1)); else SEASONS=$YEAR; fi
  PARTIAL=(--allow-partial)
fi

# Same venv setup as nightly_nba_impact.sh.
if [ -z "${HOOPR_NBA_STATS_PYBIN:-}" ] && command -v uv >/dev/null; then
  uv sync -q --frozen --inexact || { echo "FATAL: uv sync --frozen failed" >&2; exit 1; }
fi
PY="${HOOPR_NBA_STATS_PYBIN:-}"
if [ -z "${PY}" ]; then
  for cand in .venv/Scripts/python.exe .venv/bin/python; do
    if [ -x "${cand}" ]; then PY="${cand}"; break; fi
  done
fi
[ -n "${PY}" ] || { echo "FATAL: no venv python (uv sync first, or set HOOPR_NBA_STATS_PYBIN)" >&2; exit 1; }

mkdir -p logs
LOG="logs/value_stages_$(date -u +%Y%m%dT%H%M%SZ).log"
exec > >(tee -a "${LOG}") 2>&1
echo "value stages: stages=${STAGES} seasons=${SEASONS} raw=${RAW} ${PARTIAL[*]} ${PASS[*]} log=${LOG}"

TO="${VALUE_STAGES_TIMEOUT:-4h}"
WRAP=(nice -n 10)
[ "${TO}" != "0" ] && command -v timeout >/dev/null && WRAP=(timeout "${TO}" nice -n 10)

IFS=',' read -ra LIST <<< "${STAGES}"
for st in "${LIST[@]}"; do  # validate every name before any stage runs
  case "$st" in
    shot-value|tracking-value|playtype|play-context) ;;
    *) echo "FATAL: unknown stage '$st'" >&2; exit 2 ;;
  esac
done

rc_all=0
for st in "${LIST[@]}"; do
  case "$st" in
    tracking-value) first=2014 ;;
    playtype) first=2016 ;;
    *) first=1997 ;;
  esac
  s="${SEASONS}"
  if [[ "$s" == *:* ]]; then
    lo="${s%%:*}"; hi="${s##*:}"
    [ "$lo" -lt "$first" ] && lo="$first"
    [ "$lo" -gt "$hi" ] && { echo "${st}: no season in ${SEASONS} on or after ${first}; skipped"; continue; }
    s="${lo}:${hi}"
  elif [ "$s" -lt "$first" ]; then
    echo "${st}: season ${s} predates ${first}; skipped"; continue
  fi
  args=(--seasons "$s")
  args+=(--raw-store-dir "${RAW}")
  [ "$st" = "shot-value" ] && args+=(--shots-dir nba_stats/shots/parquet)
  [ "$st" = "play-context" ] && [ -n "${NBA_PC_CACHE_DIR:-}" ] && args+=(--cache-dir "${NBA_PC_CACHE_DIR}")
  if ! out="$(mktemp -d "/tmp/nba_${st}.XXXXXX")" || [ -z "${out}" ]; then
    echo "== ${st} rc=1 (mktemp failed; stage skipped)"; rc_all=1; continue
  fi
  echo "== ${st} ${s} -> ${out}"
  PYTHONPATH=python "${WRAP[@]}" "${PY}" -m nba_model_publish "$st" "${args[@]}" --out "${out}" \
    "${PARTIAL[@]}" "${PASS[@]}"
  rc=$?
  if [ ${#PASS[@]} -gt 0 ] && [ ${rc} -eq 0 ]; then rm -rf "${out}"; else echo "== ${st} build kept in ${out}"; fi
  echo "== ${st} rc=${rc}"
  [ "$rc" -ne 0 ] && rc_all=$rc
done
exit "${rc_all}"
