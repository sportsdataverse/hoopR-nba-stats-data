#!/usr/bin/env bash
# The leagues' own transaction logs, every day of the year: NBA, G League, WNBA.
#
#   1. hoopR-nba-stats-raw stage 17 saves the three files and stage 40 commits them
#   2. nba_data_build.transactions_cli -> {nba,nbagl,wnba}_stats_transactions,
#      uploading only the seasons that changed
#
# A job of its own because the season jobs rest: the NBA's in August and September
# (training-camp signings), the WNBA's from November to April (free agency). Under a
# minute. It waits for the raw archive's lock, which the 08:00 capture holds for hours.
#
# Cron (droplet, ET): 40 9 * * *
#
#   bash scripts/daily_transactions.sh       # save, build, publish
#   bash scripts/daily_transactions.sh -n    # build what is saved and plan, upload nothing
set -uo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR" || exit 1
RAW_ROOT="${NBA_RAW_CHECKOUT:-/mnt/sdv_repos/hoopR-nba-stats-raw}"
MODE="--publish"; [ "${1:-}" = "-n" ] && MODE="--dry-run"
PY="${HOOPR_NBA_STATS_PYBIN:-.venv/bin/python}"
export PYTHONPATH="${REPO_DIR}/python" PYTHONUNBUFFERED=1
rc=0

if [ "$MODE" = "--publish" ]; then
  # Two calls: a league that failed in 17 must not keep the others out of the commit.
  for stage in 17 40; do
    flock -o -w 7200 /tmp/sdv_nba_archive.lock bash "${RAW_ROOT}/scripts/run_pipeline.sh" -k "$stage" || rc=1
  done
fi

# A league that could not be saved today is rebuilt from what is there: nothing changed, no upload.
"$PY" -m nba_data_build.transactions_cli --raw-root "${RAW_ROOT}/nba_stats/json" "$MODE" || rc=1

if [ "$MODE" = "--publish" ]; then
  # shellcheck source=scripts/_commit.sh
  source "${REPO_DIR}/scripts/_commit.sh"
  sdv_commit_push "Transactions update [skip ci]" nba_stats/transactions nbagl_stats/transactions wnba_stats/transactions || rc=1
fi
echo "=== daily transactions finished $(date -u +'%F %T')Z EXIT=${rc} ==="
exit "$rc"
