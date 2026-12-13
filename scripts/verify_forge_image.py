#!/usr/bin/env python3
"""Opt-in, offline evidence for an already-built genuine Meshroom image.

This is not an admission check or a build/publish command. No engine version
interface has yet been accepted for the pinned bundle: that gate fails closed.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
FORGE = "agents/rig/forge/"
LOCK = FORGE + "gpu/meshroom.lock.json"
DEPENDENCIES = FORGE + "gpu/meshroom-requirements.lock"
DOCKER = ["docker", "--host", "unix:///var/run/docker.sock"]

# Runs in the actual image, with no mounts, credentials, devices or network.
# The pinned upstream CLI documents --help, not --version. A successful help
# command is startup evidence only and is deliberately NOT version evidence.
PROBE = r'''
import hashlib, json, subprocess, tempfile
from pathlib import Path

expected = json.loads(__import__('sys').stdin.read())
files = {}
for name, wanted in expected.items():
    path = Path('/opt/forge/gpu') / name
    actual = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    files[name] = {'sha256': actual, 'matches_source': actual == wanted}

def startup(command, env):
    # Keep diagnostic bytes inside the bounded container tmpfs. Report only
    # byte count/hash, status and timeout; never forward raw native output.
    with tempfile.TemporaryFile() as output:
        timed_out = False
        try:
            result = subprocess.run(command, stdout=output, stderr=output,
                                    timeout=60, check=False, env=env)
            status = result.returncode
        except subprocess.TimeoutExpired:
            status, timed_out = None, True
        except OSError:
            return {'state': 'unavailable', 'exit_code': None}
        output.seek(0)
        digest, size = hashlib.sha256(), 0
        while chunk := output.read(65536):
            digest.update(chunk)
            size += len(chunk)
        return {'state': 'observed', 'exit_code': status, 'timed_out': timed_out,
                'output_bytes': size, 'output_sha256': digest.hexdigest()}

env = {'PATH': '/usr/bin:/bin', 'HOME': '/tmp', 'XDG_CACHE_HOME': '/tmp/cache',
       'QT_QPA_PLATFORM': 'offscreen', 'PYTHONDONTWRITEBYTECODE': '1',
       'CUDA_VISIBLE_DEVICES': '', 'NVIDIA_VISIBLE_DEVICES': 'void'}
meshroom = startup(['/opt/meshroom/meshroom_batch', '--help'], env)
# Match the pinned upstream setupInitScriptUnix.py library search paths.
env['LD_LIBRARY_PATH'] = ':'.join('/opt/meshroom/' + p for p in
                                ('lib', 'aliceVision/lib', 'aliceVision/lib64'))
alicevision = startup(['/opt/meshroom/aliceVision/bin/aliceVision_cameraInit', '--help'], env)
print(json.dumps({'copied_source_files': files, 'startup': {
    'meshroom': meshroom, 'alicevision': alicevision}, 'installed_versions': {
    'meshroom': {'state': 'unverified', 'value': None, 'reason': 'No accepted native version interface'},
    'alicevision': {'state': 'unverified', 'value': None, 'reason': 'No accepted native version interface'}}}, sort_keys=True))
'''


class EvidenceError(ValueError):
    """Safe, fixed diagnostic text without command output or credentials."""


def run(command, **kwargs):
    return subprocess.run(command, check=True, capture_output=True, timeout=180, **kwargs).stdout


def git(*args):
    return run(["git", "-C", str(ROOT), *args]).decode().strip()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inspect(args, receipt):
    if not re.fullmatch(r"[a-f0-9]{40}", args.git_sha):
        raise EvidenceError("An exact full git SHA is required")
    if git("rev-parse", "HEAD") != args.git_sha or git("status", "--porcelain", "--untracked-files=all"):
        raise EvidenceError("Verification requires the exact clean source checkout")
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", args.image_config_id):
        raise EvidenceError("A local image config ID is required, never a mutable tag")

    lock = (ROOT / LOCK).read_bytes()
    dependencies = (ROOT / DEPENDENCIES).read_bytes()
    receipt['source'] = {'git_sha': args.git_sha, 'meshroom_lock_sha256': sha(lock),
                         'python_lock_sha256': sha(dependencies)}
    recipe = json.loads(lock)
    receipt['declared_versions_only'] = {'meshroom': recipe['version'], 'alicevision': recipe['alicevision']}
    # Only inspect non-secret metadata, never serialize Config.Env or history.
    metadata = json.loads(run(DOCKER + ['image', 'inspect', args.image_config_id, '--format',
        '{{json .Id}}']).decode())
    if metadata != args.image_config_id:
        raise EvidenceError('Image config identity changed')
    receipt['image']['local_config_digest'] = metadata

    if args.oci_manifest:
        # A caller may supply existing local raw OCI manifest bytes. This does
        # not fetch a registry, authenticate a publisher or prove publication.
        manifest_path = Path(args.oci_manifest)
        if manifest_path.stat().st_size > 1024 * 1024:
            raise EvidenceError('OCI manifest exceeds the evidence limit')
        raw = manifest_path.read_bytes()
        manifest = json.loads(raw)
        if (manifest.get('schemaVersion') != 2
                or manifest.get('mediaType') != 'application/vnd.oci.image.manifest.v1+json'
                or manifest.get('config', {}).get('digest') != metadata):
            raise EvidenceError('OCI manifest does not bind the inspected image config')
        receipt['image']['supplied_oci_manifest_digest'] = 'sha256:' + sha(raw)
        receipt['image']['oci_config_binding'] = 'matched'

    # These are the actual files COPYed by Dockerfile.meshroom, including the
    # two locks, recipe, entrypoint, worker and shared capture binding helper.
    names = git('ls-files', '-z', FORGE + 'gpu/').split('\0')
    expected = {name.removeprefix(FORGE + 'gpu/'): sha((ROOT / name).read_bytes())
                for name in names if name}
    expected['capture_binding.py'] = sha((ROOT / FORGE / 'capture_binding.py').read_bytes())
    receipt['source']['copied_files_sha256'] = sha(json.dumps(expected, sort_keys=True).encode())
    # Pin execution to the inspected local ID, prohibit implicit pulls and
    # force runc so a daemon's default NVIDIA runtime cannot attach a GPU.
    name = 'rig-forge-evidence-' + __import__('uuid').uuid4().hex
    try:
        result = run(DOCKER + ['run', '--name', name, '--rm', '-i', '--pull=never',
            '--runtime=runc', '--network=none', '--cap-drop=ALL',
            '--security-opt=no-new-privileges', '--read-only', '--pids-limit=128',
            '--memory=1g', '--cpus=1', '--user=1000:1000',
            '--tmpfs=/tmp:rw,nosuid,nodev,size=128m,mode=1777',
            '--entrypoint=/opt/forge/venv/bin/python', metadata, '-c', PROBE],
            input=json.dumps(expected).encode())
        receipt['readback'] = json.loads(result)
    finally:
        # Best-effort local cleanup, not an engine or network retry. A timed-out
        # docker client otherwise leaves the evidence container running.
        subprocess.run(DOCKER + ['rm', '-f', name], capture_output=True, timeout=30, check=False)
    observed = receipt['readback']['copied_source_files']
    if set(observed) != set(expected) or not all(
            row['sha256'] == expected[name] and row['matches_source'] is True
            for name, row in observed.items()):
        raise EvidenceError('Installed bridge, build recipe or dependency locks differ from source')
    receipt['source']['copied_files_binding'] = 'matched'
    for component, row in receipt['readback']['startup'].items():
        if row.get('state') != 'observed' or row.get('timed_out') or row.get('exit_code') != 0:
            raise EvidenceError('Native startup did not pass; inspect the separate startup readbacks')
    # Upstream AliceVision help may return nonzero; preserve its actual status,
    # never reinterpret it as a version string or silently accept it as green.
    raise EvidenceError('Installed engine versions remain unverified: no accepted native version interface')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--enable', action='store_true', help='Explicitly opt into local image inspection')
    parser.add_argument('--git-sha', required=True)
    parser.add_argument('--image-config-id', required=True)
    parser.add_argument('--oci-manifest', help='Optional existing local raw OCI image manifest; never an index')
    parser.add_argument('--receipt', required=True, help='New JSON file outside the source checkout')
    args = parser.parse_args()
    if not args.enable:
        parser.error('Disabled by default; explicit --enable is required')
    destination = Path(args.receipt).resolve()
    if destination.is_relative_to(ROOT) or destination.exists():
        parser.error('Receipt must be a new file outside the source checkout')
    receipt = {'format': 'rig-forge-image-evidence/1', 'admitted': False,
               'result': 'unverified', 'image': {'local_config_digest': None,
               'supplied_oci_manifest_digest': None, 'registry_manifest_digest': None,
               'registry_publication': 'not_verified'}}
    try:
        inspect(args, receipt)
    except EvidenceError as error:
        receipt['failure'] = str(error)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError):
        # No raw process output, paths, inherited environment or credentials.
        receipt['failure'] = 'Image/source/startup/version verification incomplete; see recorded evidence'
    with destination.open('x') as output:
        json.dump(receipt, output, indent=2, sort_keys=True)
        output.write('\n')
    print('Unverified evidence recorded; this image is not admitted.')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
