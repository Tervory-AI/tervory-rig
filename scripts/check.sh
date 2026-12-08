#!/usr/bin/env bash
set -euo pipefail
# One Tank: Tank's source arrives at run time (scripts/tank.sh); this repo holds no copy of it.
export TANK_SOURCE_DIR="$("$(dirname "$0")/tank.sh")"
export TANK_SOURCE_REPO="$TANK_SOURCE_DIR"
python3 "$(dirname "$0")/check_one_tank.py"
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
# Studio renders take minutes at full size; their own test turns them on at 256 px.
export RIG_FORGE_STUDIO=off
python scripts/product_dockerfiles.py
source scripts/prepare_check.sh
command -v gitleaks >/dev/null || { echo 'Install Gitleaks 8.30.1 before running checks.'; exit 1; }
mkdir -p .checks
# Scan the complete current tree; no allow-list.
python scripts/scan_sources.py
# Preserve callers that already supply disposable databases. run_tests.py
# validates both hosts before executing any tests in its temporary tree.
if [[ -n ${POOL_SCHEMA_DATABASE_URL:-} && -n ${RIG_TEST_DATABASE_URL:-} ]]; then
  exec python scripts/run_tests.py "$@"
fi
exec python scripts/with_postgres.py scripts/run_tests.py "$@"
