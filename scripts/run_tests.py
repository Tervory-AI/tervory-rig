#!/usr/bin/env python3
"""Run unchanged Rig tests in their original layout, over Tank's source as it is at run time.

One Tank: this repo holds no copy of Tank. TANK_SOURCE_DIR (scripts/check.sh sets it from
scripts/tank.sh) is a git checkout of Tervory-AI/tervory-tank; the Tank in use is its HEAD."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


def tank_source() -> Path:
    path = os.environ.get('TANK_SOURCE_DIR')
    if not path:
        raise SystemExit('TANK_SOURCE_DIR is not set; run scripts/check.sh, which sets it from scripts/tank.sh')
    return Path(path).resolve()


def main():
    output = ROOT / '.checks'
    output.mkdir(exist_ok=True)
    tank = tank_source()
    commit = subprocess.check_output(['git', '-C', str(tank), 'rev-parse', 'HEAD'], text=True).strip()
    print(f'Tank {commit}', flush=True)
    # Materialize a disposable test tree: many existing tests use ROOT / 'tank'
    # or ROOT / 'workspace'. Product files retain their exact original paths.
    # Tank's files are its committed tree at HEAD; the checkout is read, never changed.
    with tempfile.TemporaryDirectory(prefix='rig-check-') as folder:
        tree = Path(folder)
        archive = subprocess.Popen(['git', '-C', str(tank), 'archive', '--format=tar', 'HEAD'], stdout=subprocess.PIPE)
        with tarfile.open(fileobj=archive.stdout, mode='r|') as tar:
            tar.extractall(tree, filter='data')
        if archive.wait() != 0:
            raise SystemExit('Could not read Tank at ' + commit)
        moved = (ROOT / 'MOVED-PATHS.txt').read_text().splitlines()
        # Rig's paths come from this repo only: Tank's mirror of them is removed first, so a
        # file deleted here is not read from the mirror.
        for name in moved:
            stale = tree / name
            if name.strip() and (stale.is_dir() and not stale.is_symlink()):
                shutil.rmtree(stale)
            elif name.strip() and (stale.is_file() or stale.is_symlink()):
                stale.unlink()
        for name in moved:
            source = ROOT / name
            if source.is_dir():
                shutil.copytree(source, tree / name, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns('node_modules', '__pycache__', '*.pyc'))
            elif source.is_file():
                (tree / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, tree / name)
        # Node tests need installed packages, never a second source checkout.
        for name in ('workspace', 'agents/rig/forge'):
            candidates = [ROOT / name / 'node_modules']
            if name == 'workspace':
                candidates.insert(0, ROOT / '.checks/workspace-node/node_modules')
            source = next((p for p in candidates if p.is_dir()), None)
            if source is None:
                raise SystemExit('Missing locked Node dependencies for ' + name + '; install with npm ci --ignore-scripts')
            (tree / name / 'node_modules').symlink_to(source.resolve(), target_is_directory=True)
        env = dict(os.environ)
        env['PYTHONPATH'] = ':'.join(map(str, [tree / 'tank', tree / 'tests', tree / 'agents/_chassis',
                                             tree]))
        env.setdefault('READ1_CHROMIUM_EXECUTABLE', shutil.which('chromium') or '/usr/bin/chromium')
        env['RIG_SCREENSHOT_DIR'] = str(output / 'screenshots')
        env['PATH'] = str(tree / 'agents/rig/forge/node_modules/.bin') + ':' + env['PATH']
        browser_tools = ROOT / 'scripts/browser-check/node_modules'
        for module, variable in [('esbuild', 'RIG_ESBUILD_PATH'), ('playwright', 'RIG_PLAYWRIGHT_PATH')]:
            if not (browser_tools / module).is_dir():
                raise SystemExit('Install browser tools with npm ci --ignore-scripts --prefix scripts/browser-check')
            env[variable] = str(browser_tools / module)
        # Gate 7/8's real Hermes/SQL stack uses the same disposable database (as in Tank's CI).
        if env.get('POOL_SCHEMA_DATABASE_URL'):
            env.setdefault('MEMORY_TEST_DATABASE_URL', env['POOL_SCHEMA_DATABASE_URL'])
        for name in ('POOL_SCHEMA_DATABASE_URL', 'RIG_TEST_DATABASE_URL', 'MEMORY_TEST_DATABASE_URL'):
            if not env.get(name):
                raise SystemExit(name + ' must name a disposable local PostgreSQL database')
        from urllib.parse import urlsplit
        for name in ('POOL_SCHEMA_DATABASE_URL', 'RIG_TEST_DATABASE_URL', 'MEMORY_TEST_DATABASE_URL'):
            if urlsplit(env[name]).hostname not in ('localhost', '127.0.0.1', '::1'):
                raise SystemExit(name + ' must use loopback TCP (the tests derive database URLs)')
        tests = json.loads((ROOT / 'scripts/test-files.json').read_text())
        discovered = sorted(str(p.relative_to(ROOT)) for p in (ROOT / 'tests').rglob('test_*.py'))
        if sorted(tests) != discovered:
            raise SystemExit('Test manifest is stale; include every product test file')
        baseline = json.loads((ROOT / 'scripts/baseline-tests.json').read_text())
        standalone_code = 0
        for check in baseline['standalone']:
            result = subprocess.run(check['command'], cwd=tree, env=env, capture_output=True, text=True, timeout=120)
            log = result.stdout + result.stderr
            name = Path(check['command'][-1]).name
            (output / (name + '.log')).write_text(log)
            if result.returncode == 0:
                print(f'Standalone check passed: {name}', flush=True)
            elif (result.returncode == check.get('baseline_returncode')
                  and check.get('baseline_error', '') in log and check.get('baseline_error')):
                print(f'Existing Tank failure reproduced: {name}: {check["baseline_error"]}', flush=True)
            else:
                print(log, flush=True)
                standalone_code = result.returncode
        common = [sys.executable, '-m', 'pytest', '-q', '-ra', '-n', '2', '--dist=loadfile',
                  '--disable-socket', '--allow-unix-socket', '--allow-hosts=127.0.0.1,localhost,::1',
                  # Tank's offline suite gives each test 300 seconds (SUITE_TEST_TIMEOUT); the L1
                  # golden acceptance runs a nested 578-record suite that needs more than 120 on CI.
                  '--timeout=300']
        # As in Tank's separate forge-image job, the actual CPU tool pipeline
        # runs without collecting Tank fixtures that set placeholder API keys.
        forge = ['tests/test_rig_forge_pipeline.py']
        main = [test for test in tests if test not in forge]
        code = subprocess.run([*common, '--junitxml=' + str(output / 'pytest.xml'), *main, *sys.argv[1:]], cwd=tree, env=env).returncode
        forge_env = dict(env, RIG_FORGE_TOOL_ROOT=str(tree / 'agents/rig/forge'))
        for key in ('TANK_KEY', 'TANK_KEY_RIG', 'TANK_API_KEY'):
            forge_env.pop(key, None)
        forge_code = subprocess.run([*common, '--junitxml=' + str(output / 'forge.xml'), *forge, *sys.argv[1:]], cwd=tree, env=forge_env).returncode
        seen, skipped = set(), set()
        for report in ('pytest.xml', 'forge.xml'):
            for case in ET.parse(output / report).iter('testcase'):
                identity = case.get('classname') + '::' + case.get('name')
                seen.add(identity)
                if case.find('skipped') is not None:
                    skipped.add(identity)
        missing = set(baseline['cases']) - seen
        new_skips = skipped - set(baseline['conditional_skips'])
        if missing or new_skips:
            print('Missing baseline tests:', sorted(missing))
            print('Newly skipped tests:', sorted(new_skips))
            return 1
        print(f'Baseline coverage preserved: {len(seen)} cases, {len(skipped)} existing conditional skips, no new skips.')
        return standalone_code or code or forge_code


if __name__ == '__main__':
    raise SystemExit(main())
