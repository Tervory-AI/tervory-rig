#!/usr/bin/env python3
"""Scan all tracked and non-ignored source files without generated test artifacts."""
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
files = subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'], cwd=ROOT).decode().split('\0')
with tempfile.TemporaryDirectory(prefix='rig-gitleaks-') as folder:
    target = Path(folder)
    for name in sorted(set(files) - {''}):
        source = ROOT / name
        if source.is_symlink():
            raise SystemExit('Unexpected source symlink: ' + name)
        if source.is_file():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / name)
    result = subprocess.run(['gitleaks', 'dir', str(target), '--redact', '--no-banner', '--report-format', 'json',
                             '--report-path', str(ROOT / '.checks/gitleaks.json')], cwd=target)
raise SystemExit(result.returncode)
