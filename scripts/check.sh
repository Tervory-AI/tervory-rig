#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
python scripts/check_vendor.py
python scripts/test_vendor.py
python scripts/test_source.py
command -v gitleaks >/dev/null || { echo 'Install Gitleaks 8.30.1 before running checks.'; exit 1; }
mkdir -p .checks
# Scan the complete current tree, including copied dependencies; no allow-list.
python scripts/scan_sources.py
python scripts/run_tests.py "$@"
