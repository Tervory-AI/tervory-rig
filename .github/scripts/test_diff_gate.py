"""Diff gate: hash-locked pip files and CI scripts need the founder (Tank #913, 26 Nov 2026).

Standard library only, so the diff-gate job runs it before checking the diff:
    python3 -m unittest discover -s .github/scripts -p test_diff_gate.py
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
spec = importlib.util.spec_from_file_location("diff_gate", HERE / "diff_gate.py")
gate = importlib.util.module_from_spec(spec)
sys.modules["diff_gate"] = gate
spec.loader.exec_module(gate)

LOCK = "pytest==9.0.1 \\\n    --hash=sha256:" + "a" * 64 + "\n"
BUMPED = LOCK.replace("9.0.1", "9.0.2").replace("a" * 64, "b" * 64)

NEW_PATTERNS = [
    "tank/requirements.lock",                     # requirements*.lock
    "tank/requirements-dev.lock",                 # requirements*.lock
    "agents/base/requirements.browser.lock",      # requirements*.lock, nested
    "agents/rig/forge/gpu/meshroom-requirements.lock",  # *-requirements*.lock
    ".github/requirements-tests.lock",            # .github/requirements-*.lock
    "locks/engine.lock",                          # locks/*.lock
    "scripts/locks/router.lock",                  # **/locks/*.lock
    "tools/pins.lock",                            # any *.lock holding --hash= lines
    ".github/scripts/security_scan.py",           # .github/scripts/*
    ".github/scripts/install-security-tools.sh",  # .github/scripts/*
]
UNRELATED = ["Cargo.lock", "web/Gemfile.lock", "flake.lock", "composer.lock",
             "ops/run/deploy.lock", "scripts/lockstep.lock", ".github/actions.lock"]


class GateRepo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        self._cwd = os.getcwd()
        self._git("init", "-q", "-b", "main")
        self._git("config", "user.email", "placeholder@example.invalid")
        self._git("config", "user.name", "placeholder")
        self._git("config", "commit.gpgsign", "false")
        os.chdir(self.repo)

    def tearDown(self):
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def _git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, text=True,
                              check=True).stdout.strip()

    def _commit(self, files: dict[str, str | None]) -> str:
        for name, text in files.items():
            path = self.repo / name
            if text is None:
                path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self._git("add", "-A")
        self._git("commit", "-q", "--allow-empty", "-m", "change")
        return self._git("rev-parse", "HEAD")

    def _run(self, before, after, unlocked=False):
        base = self._commit(before)
        head = self._commit(after)
        rep = gate.check(base, head)
        _, code = gate.receipt(rep, unlocked)
        return rep, code

    def test_hash_locks_and_ci_scripts_need_the_founder(self):
        for path in NEW_PATTERNS:
            with self.subTest(path=path):
                rep, code = self._run({path: LOCK}, {path: BUMPED})
                self.assertEqual(code, 1)
                self.assertTrue(any(f"{path}: protected file changed" in u for u in rep.unlockable), rep.unlockable)
                _, code = gate.receipt(rep, True)
                self.assertEqual(code, 0)

    def test_deleting_or_renaming_a_hash_lock_needs_the_founder(self):
        rep, code = self._run({"tools/pins.lock": LOCK}, {"tools/pins.lock": None, "tools/pins2.lock": "pytest\n"})
        self.assertEqual(code, 1)
        self.assertTrue(any("tools/pins.lock: protected file deleted" in u for u in rep.unlockable))

    def test_unrelated_lock_files_pass(self):
        for path in UNRELATED:
            with self.subTest(path=path):
                rep, code = self._run({path: "a\n"}, {path: "b\n"})
                self.assertEqual(code, 0)
                self.assertFalse(rep.unlockable)

    def test_existing_manifests_stay_protected(self):
        for path in ["agents/x/requirements.txt", "package.json", ".github/workflows/protect.yml"]:
            with self.subTest(path=path):
                rep, code = self._run({path: "a\n"}, {path: "b\n"})
                self.assertEqual(code, 1)
                self.assertTrue(rep.unlockable)


class Workflow(unittest.TestCase):
    def test_workflow_unlock_trusts_only_the_founder_label(self):
        text = (ROOT / ".github/workflows/protect.yml").read_text(encoding="utf-8")
        self.assertIn(".actor.login", text)
        self.assertIn("FOUNDER_UNLOCK=1", text)
        self.assertIn('"$who" = "$FOUNDER"', text)
        self.assertIn("unlabeled", text)
        self.assertIn("test_diff_gate.py", text)


if __name__ == "__main__":
    unittest.main()
