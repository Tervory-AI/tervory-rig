#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
python scripts/check_vendor.py
python scripts/test_vendor.py
python scripts/product_dockerfiles.py
source scripts/prepare_check.sh
command -v gitleaks >/dev/null || { echo 'Install Gitleaks 8.30.1 before running checks.'; exit 1; }
mkdir -p .checks
# Scan the complete current tree, including copied dependencies; no allow-list.
python scripts/scan_sources.py
# Preserve callers that already supply disposable databases. run_tests.py
# validates both hosts before executing any tests in its temporary tree.
if [[ -n ${POOL_SCHEMA_DATABASE_URL:-} && -n ${RIG_TEST_DATABASE_URL:-} ]]; then
  exec python scripts/run_tests.py "$@"
fi
exec python scripts/with_postgres.py scripts/run_tests.py "$@"
