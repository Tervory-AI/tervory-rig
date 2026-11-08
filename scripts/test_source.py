"""Offline real-Git checks for the immutable, checkout-independent test source."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import run_tests


class PinnedSourceTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.remote = self.root / 'upstream'
        self.remote.mkdir()
        self.git('init', '--quiet')
        (self.remote / 'source.py').write_text('version = 1\n')
        self.git('add', 'source.py')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '--quiet', '-m', 'first')
        self.pin = self.git('rev-parse', 'HEAD').strip()
        (self.remote / 'source.py').write_text('version = 2\n')
        self.git('add', 'source.py')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '--quiet', '-m', 'later')
        for guard in (patch.object(run_tests, 'ROOT', self.root / 'product'),
                      patch.object(run_tests, 'CORE', self.pin),
                      patch.object(run_tests, 'TANK_REPOSITORY', str(self.remote)),
                      patch.dict(os.environ)):
            guard.start()
            self.addCleanup(guard.stop)
        os.environ.pop('TANK_SOURCE_DIR', None)

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.remote), *args], text=True)

    def materialize(self, name):
        target = self.root / name
        target.mkdir()
        run_tests.materialize_core(target)
        self.assertEqual((target / 'source.py').read_text(), 'version = 1\n')

    def test_clean_checkout_fetches_exact_pin_and_reuses_cache_offline(self):
        self.materialize('first')
        self.assertEqual(run_tests.pinned_source(), self.root / 'product/.checks/tank-source.git')
        self.remote.rename(self.root / 'unavailable')
        self.materialize('cached')

    def test_explicit_source_archives_pin_not_dirty_worktree_or_tip(self):
        os.environ['TANK_SOURCE_DIR'] = str(self.remote)
        (self.remote / 'source.py').write_text('version = "uncommitted"\n')
        self.materialize('override')
        self.assertFalse((self.root / 'product/.checks').exists())

    def test_wrong_override_is_rejected_without_mutation_or_fallback(self):
        os.environ['TANK_SOURCE_DIR'] = str(self.remote)
        with patch.object(run_tests, 'CORE', '0' * 40):
            with self.assertRaisesRegex(SystemExit, 'does not contain pinned Tank commit'):
                run_tests.pinned_source()
        self.assertFalse((self.remote / '.git/FETCH_HEAD').exists())
        self.assertFalse((self.root / 'product/.checks').exists())

    def test_unavailable_pin_does_not_fall_back_to_latest(self):
        with patch.object(run_tests, 'CORE', '0' * 40):
            with self.assertRaisesRegex(SystemExit, 'Cannot fetch pinned Tank test commit'):
                run_tests.pinned_source()


if __name__ == '__main__':
    unittest.main()
