#!/usr/bin/env python3
"""Exercise the built room image's stock command, without services or host code."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import uuid


PROBE = r'''
import importlib
import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

assert os.getuid() != 0, 'The room must run as its configured non-root user'
assert not Path('/run/secrets/proxy_ca').exists(), 'Build-only CA must not persist'
for name in ('memory_api', 'actor_context', 'request_signing', 'gates_memory',
             'rig_brain_client', 'chassis.user_assertion', 'rigbox.three_d.asgi'):
    module = importlib.import_module(name)
    assert Path(module.__file__).is_relative_to('/app'), name
from gates_memory import memory_enabled
from rig_brain_client import brain_enabled
from rigbox.three_d.forge import photo_sources
assert not memory_enabled() and not brain_enabled()
assert photo_sources() == ['scan'], 'TRELLIS must remain disabled'

def get(path):
    try:
        response = urlopen('http://127.0.0.1:8000' + path, timeout=2)
    except HTTPError as error:
        response = error
    with response:
        return response.status, response.read()

deadline = time.monotonic() + 30
while True:
    try:
        status, body = get('/health/configuration')
        break
    except URLError:
        if time.monotonic() >= deadline:
            raise
        time.sleep(0.1)
assert status == 200
configuration = json.loads(body)
assert configuration['startup'] == {'ready': False, 'missing_settings': ['DATABASE_URL']}
assert 'TANK_KEY' in configuration['routing']['missing_settings']
status, body = get('/health')
assert status == 503 and json.loads(body)['missing_settings'] == ['DATABASE_URL']
for path in ('/3d/', '/3d/wall'):
    status, body = get(path)
    assert status == 200 and b'Start a new build' in body, path
for path in ('/3d/terminal.js', '/3d/terminal.css'):
    status, body = get(path)
    assert status == 200 and body, path
status, body = get('/3d/config')
assert status == 200
assert json.loads(body) == {'publishable_key': '', 'photo_key': '', 'product_id': '',
                            'kiosk_id': None, 'configured': False}
assert not Path('/data/rig-3d-page.json').exists()
print(json.dumps({'runtime_imports': 'passed', 'stock_command_startup': 'passed',
                  'day_zero_terminal_and_wall': 'passed', 'missing_settings_guard': 'passed',
                  'memory_brain_trellis': 'disabled', 'network': 'none'}))
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', help='Locally built Rig room image ID or tag')
    args = parser.parse_args()
    env = dict(os.environ)
    for name in ('DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH'):
        env.pop(name, None)

    def docker(*arguments, check=True, **kwargs):
        return subprocess.run(['docker', '--host=unix:///var/run/docker.sock', *arguments],
                              env=env, check=check, text=True, timeout=60, **kwargs)

    metadata = json.loads(docker('image', 'inspect', args.image, capture_output=True).stdout)[0]
    expected = ['uvicorn', 'rigbox.three_d.asgi:app', '--host', '0.0.0.0', '--port', '8000',
                '--no-proxy-headers', '--no-access-log']
    assert metadata['Config']['Cmd'] == expected, 'Test the configured production command'
    name = Path(__file__).resolve().parents[1].name + '-room-check-' + uuid.uuid4().hex[:10]
    started = False
    try:
        # Keep a failed process's logs until finally removes this one container.
        docker('run', '--detach', '--name', name, '--label', 'tervory.test=1',
               '--network', 'none', '--read-only', '--cap-drop', 'ALL',
               '--security-opt', 'no-new-privileges', '--tmpfs', '/tmp:rw,nosuid,nodev',
               '--tmpfs', '/data:rw,nosuid,nodev,uid=1000,gid=1000',
               '--env', 'PYTHONDONTWRITEBYTECODE=1', metadata['Id'], capture_output=True)
        started = True
        print('Image: ' + metadata['Id'], flush=True)
        docker('exec', '--interactive', name, 'python', '-', input=PROBE)
    except subprocess.CalledProcessError:
        if started:
            docker('logs', '--tail', '60', name, check=False)
        raise
    finally:
        if started:
            docker('rm', '--force', name, check=False, capture_output=True)


if __name__ == '__main__':
    main()
