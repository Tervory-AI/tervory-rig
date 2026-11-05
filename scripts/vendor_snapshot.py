#!/usr/bin/env python3
"""Copy reviewed shared paths and their Git object proofs from Tank."""
import argparse
import base64
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source_repo', type=Path)
    parser.add_argument('commit')
    args = parser.parse_args()
    def git(*argv):
        return subprocess.check_output(['git', '-C', str(args.source_repo), *argv])
    commit = git('rev-parse', args.commit + '^{commit}').decode().strip()
    target = ROOT / 'vendor/tervory-tank'
    if target.exists():
        raise SystemExit('Snapshot already exists; preserve it before refreshing.')
    target.mkdir(parents=True)
    proof = {'commit': base64.b64encode(git('cat-file', 'commit', commit)).decode(), 'trees': {}, 'files': {}}
    paths = json.loads((ROOT / 'scripts/vendor-paths.json').read_text())
    for name in paths:
        path = Path(name)
        if path.is_absolute() or '..' in path.parts:
            raise SystemExit('Unsafe vendor path: ' + name)
        info = git('ls-tree', commit, '--', name).decode().strip().split()
        mode, kind, oid = info[:3]
        if kind != 'blob' or mode not in ('100644', '100755'):
            raise SystemExit('Unsupported vendor entry: ' + name)
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(git('cat-file', 'blob', oid))
        destination.chmod(0o755 if mode == '100755' else 0o644)
        proof['files'][name] = {'mode': mode, 'oid': oid}
        for directory in [Path('.'), *reversed(path.parents[:-1])]:
            suffix = '' if directory == Path('.') else str(directory)
            tree = git('rev-parse', commit + ':' + suffix).decode().strip()
            if tree not in proof['trees']:
                proof['trees'][tree] = base64.b64encode(git('cat-file', 'tree', tree)).decode()
    (target / 'SOURCE').write_text(commit + '\n')
    (target / 'SOURCE-PROOF.json').write_text(json.dumps(proof, indent=2, sort_keys=True) + '\n')
    print(f'Copied {len(paths)} files from Tank {commit}.')


if __name__ == '__main__':
    main()
