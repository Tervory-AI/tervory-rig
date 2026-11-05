#!/usr/bin/env python3
"""Verify vendored bytes/modes through Git trees to the exact SOURCE commit."""
import base64
import hashlib
import json
from pathlib import Path
import stat

ROOT = Path(__file__).resolve().parents[1]


def object_id(kind, value):
    return hashlib.sha1(kind.encode() + b' ' + str(len(value)).encode() + b'\0' + value).hexdigest()


def verify(root=ROOT):
    vendor = root / 'vendor/tervory-tank'
    source = (vendor / 'SOURCE').read_text().strip()
    proof = json.loads((vendor / 'SOURCE-PROOF.json').read_text())
    commit = base64.b64decode(proof['commit'], validate=True)
    if object_id('commit', commit) != source:
        raise ValueError('SOURCE does not match the original Git commit object')
    first = commit.splitlines()[0]
    if not first.startswith(b'tree '):
        raise ValueError('Missing source tree')
    root_tree = first.split()[1].decode()
    trees = {}
    for oid, encoded in proof['trees'].items():
        raw = base64.b64decode(encoded, validate=True)
        if object_id('tree', raw) != oid:
            raise ValueError('Invalid Git tree proof')
        entries = {}
        offset = 0
        while offset < len(raw):
            end = raw.index(b'\0', offset)
            mode, name = raw[offset:end].split(b' ', 1)
            child = raw[end + 1:end + 21].hex()
            entries[name.decode()] = (mode.decode(), child)
            offset = end + 21
        trees[oid] = entries
    expected = set(json.loads((root / 'scripts/vendor-paths.json').read_text()))
    if expected != set(proof['files']):
        raise ValueError('Vendor path list and proof disagree')
    actual = {str(p.relative_to(vendor)) for p in vendor.rglob('*') if p.is_file() or p.is_symlink()}
    if actual != expected | {'SOURCE', 'SOURCE-PROOF.json'}:
        raise ValueError('Missing or unexpected vendored files: ' + repr(actual ^ (expected | {'SOURCE', 'SOURCE-PROOF.json'})))
    for name in sorted(expected):
        parts = Path(name).parts
        if Path(name).is_absolute() or '..' in parts:
            raise ValueError('Unsafe vendor path')
        tree = root_tree
        for part in parts[:-1]:
            mode, tree = trees[tree][part]
            if mode != '40000':
                raise ValueError('Path does not traverse a Git directory: ' + name)
        mode, blob = trees[tree][parts[-1]]
        path = vendor / name
        if path.is_symlink() or object_id('blob', path.read_bytes()) != blob:
            raise ValueError('Vendor bytes differ from SOURCE: ' + name)
        if bool(path.stat().st_mode & stat.S_IXUSR) != (mode == '100755'):
            raise ValueError('Vendor executable bit differs from SOURCE: ' + name)
        if proof['files'][name] != {'mode': mode, 'oid': blob}:
            raise ValueError('Vendor manifest differs from source tree: ' + name)
    print(f'Verified {len(expected)} vendored files against Tank {source}.')


if __name__ == '__main__':
    verify()
