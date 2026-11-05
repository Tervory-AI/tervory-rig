#!/usr/bin/env python3
"""Ensure source verification rejects file, metadata and path tampering."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import shutil
import tempfile
import unittest

from check_vendor import ROOT, verify


class VendorIntegrity(unittest.TestCase):
    def test_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory(prefix='rig-vendor-test-') as folder:
            root = Path(folder)
            shutil.copytree(ROOT / 'vendor', root / 'vendor')
            (root / 'scripts').mkdir()
            shutil.copyfile(ROOT / 'scripts/vendor-paths.json', root / 'scripts/vendor-paths.json')
            with redirect_stdout(io.StringIO()):
                verify(root)
            source = root / 'vendor/tervory-tank/SOURCE'
            original_source = source.read_bytes()
            source.write_text('0' * 40 + '\n')
            with self.assertRaisesRegex(ValueError, 'commit object'):
                verify(root)
            source.write_bytes(original_source)
            code = root / 'vendor/tervory-tank/tank/main.py'
            original = code.read_bytes()
            code.write_bytes(original + b'\n# unexpected local modification\n')
            with self.assertRaisesRegex(ValueError, 'bytes differ'):
                verify(root)
            code.write_bytes(original)
            extra = root / 'vendor/tervory-tank/unexpected.py'
            extra.write_text('pass\n')
            with self.assertRaisesRegex(ValueError, 'unexpected vendored files'):
                verify(root)


if __name__ == '__main__':
    unittest.main()
