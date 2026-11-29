#!/usr/bin/env python3
"""Bounded offline runtime checks against Tank's chassis as it is at run time (TANK_SOURCE_DIR)."""
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
# Reuse exact versions and wheel hashes from the existing checked-in lock.
# This closure excludes the model, browser and GPU tooling used by the full suite.
PACKAGES = set("""
annotated-doc annotated-types anyio asyncpg boto3 botocore certifi charset-normalizer defusedxml fastapi h11 httpcore
fasteners httpx idna iniconfig jmespath opentelemetry-api packaging pluggy pydantic pydantic-core
pgserver platformdirs psutil pygments pytest pytest-asyncio pytest-socket pytest-timeout pyyaml regex requests
python-dateutil s3transfer six starlette tiktoken typing-extensions typing-inspection urllib3
""".split())
TESTS = [
    "tests/test_rig_vendor_clients.py",
    "tests/test_rig_gate6.py::test_recorded_catalogue_calls_use_code_with_zero_model_tokens",
    "tests/test_rig_gate6.py::test_cache_is_tenant_content_and_time_scoped",
    "tests/test_rig_gate6.py::test_actual_catalogue_journey_failure_empty_receipt_and_tenant_scope",
    "tests/test_rig_gate6.py::test_outbox_retries_only_delivery_handles_unpriced_and_rejects_foreign_reply",
    "tests/test_rig_gate6.py::test_command_room_tools_auth_identity_admin_and_same_receipts",
    "tests/test_rig_r3d_page.py::test_no_file_serves_empty_defaults_without_auth_or_writes",
    "tests/test_rig_r3d_page.py::test_first_admin_save_creates_settings_checks_tenant_and_survives_reload",
    "tests/test_rig_r3d_page.py::test_existing_invalid_settings_fail_closed_without_overwrite",
]


def requirements():
    lock = (ROOT / "scripts/requirements-check.lock").read_text()
    found = set()
    output = []
    for block in re.split(r"(?=^[A-Za-z0-9][A-Za-z0-9_.-]*==)", lock, flags=re.MULTILINE):
        match = re.match(r"([A-Za-z0-9_.-]+)==", block)
        if match and (name := re.sub(r"[-_.]+", "-", match[1]).lower()) in PACKAGES:
            if name in found or "--hash=sha256:" not in block:
                raise ValueError("Invalid runtime lock entry: " + name)
            found.add(name)
            output.append(block)
    if found != PACKAGES:
        raise ValueError("Missing runtime lock entries: " + ", ".join(sorted(PACKAGES - found)))
    return "".join(output)


def main():
    if sys.argv[1:] == ["--requirements"]:
        print(requirements(), end="")
        return 0
    if sys.argv[1:]:
        raise SystemExit("Usage: check_runtime.py [--requirements]")
    # One Tank: no copy in this repo. scripts/tank.sh names the Tank checkout in use.
    tank = Path(subprocess.check_output([str(ROOT / "scripts/tank.sh")], text=True).strip())
    subprocess.run([sys.executable, str(ROOT / "scripts/check_one_tank.py")], cwd=ROOT, check=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
               TANK_SOURCE_DIR=str(tank), TANK_SOURCE_REPO=str(tank))
    env["PYTHONPATH"] = os.pathsep.join(map(str, (
        ROOT / "agents/rig", tank / "agents/_chassis", ROOT / "tests")))
    (ROOT / ".checks").mkdir(exist_ok=True)
    pytest = ["-m", "pytest", "-q", "-ra", "-c", "/dev/null", "--rootdir", str(ROOT),
              "-p", "pytest_asyncio.plugin", "-p", "pytest_socket", "-p", "pytest_timeout",
              "--disable-socket", "--allow-unix-socket", "--timeout=30"]
    subprocess.run([sys.executable, *pytest, "--junitxml=.checks/runtime.xml",
                    *TESTS, "tests/test_rig_forge_seal.py"], cwd=ROOT, env=env,
                   timeout=180, check=True)
    # The requirements-list mode runs before pgserver is installed.
    from with_postgres import temporary_database
    with temporary_database() as urls:
        return subprocess.run([sys.executable, *pytest, "--allow-hosts=127.0.0.1",
                               "--junitxml=.checks/schema-lock.xml",
                               "tests/test_rig_schema_lock_timeout.py"],
                              cwd=ROOT, env=env | urls, timeout=180).returncode


if __name__ == "__main__":
    raise SystemExit(main())
