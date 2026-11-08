#!/usr/bin/env python3
"""Run all Rig tests against Head’s pinned core and the proposed shared delta."""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / 'vendor/tervory-tank'
# Keep the review baseline immutable; never replay proposals over current main.
CORE = '77c5c3fe4b739b5187af1bb0a78bade31448d507'
TANK_REPOSITORY = 'https://github.com/Tervory-AI/tervory-tank.git'


def pinned_source():
    override = os.environ.get('TANK_SOURCE_DIR')
    source = Path(override).resolve() if override else ROOT / '.checks/tank-source.git'
    if not override and not source.exists():
        source.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(['git', 'init', '--bare', '--quiet', str(source)], check=True)

    def verified():
        result = subprocess.run(['git', '-C', str(source), 'rev-parse', '--verify', CORE + '^{commit}'],
                                capture_output=True, text=True, timeout=30)
        return result.returncode == 0 and result.stdout.strip() == CORE

    if not verified():
        if override:
            raise SystemExit('TANK_SOURCE_DIR does not contain pinned Tank commit ' + CORE)
        try:
            subprocess.run(['git', '-C', str(source), 'fetch', '--no-tags', '--depth=1',
                            TANK_REPOSITORY, CORE], check=True, capture_output=True, timeout=120)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            raise SystemExit('Cannot fetch pinned Tank test commit ' + CORE) from None
        if not verified():
            raise SystemExit('Fetched Tank test source does not match ' + CORE)
    return source


def materialize_core(tree):
    source = pinned_source()
    # Archive the verified object, never a checkout's potentially changed files.
    with tempfile.TemporaryFile() as archive:
        subprocess.run(['git', '-C', str(source), 'archive', CORE], stdout=archive,
                       check=True, timeout=120)
        archive.seek(0)
        with tarfile.open(fileobj=archive) as bundle:
            bundle.extractall(tree, filter='data')


def main():
    output = ROOT / '.checks'
    output.mkdir(exist_ok=True)
    # Materialize a disposable test tree: many existing tests use ROOT / 'tank'
    # or ROOT / 'workspace'. Product files retain their exact original paths.
    # Vendor integrity is checked separately; the Tank source is read via git archive.
    with tempfile.TemporaryDirectory(prefix='rig-check-') as folder:
        tree = Path(folder)
        # Current shared core is immutable and separate from the split vendor.
        # Never apply the retired lifecycle/t51 proposals over the fixed verifier.
        materialize_core(tree)
        moved = (ROOT / 'MOVED-PATHS.txt').read_text().splitlines()
        for name in moved:
            source = ROOT / name
            if source.is_dir():
                shutil.copytree(source, tree / name, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns('node_modules', '__pycache__', '*.pyc'))
            elif source.is_file():
                (tree / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, tree / name)
        shutil.copy2(tree / 'tank/skills/zenas.pii/1.0.0/detect.py', tree / 'hermes/pii.py')
        source_pin = (VENDOR / 'SOURCE').read_text().strip()
        (tree / 'SOURCE').write_text(CORE + '\n')
        (tree / 'vendor/tervory-tank').mkdir(parents=True, exist_ok=True)
        (tree / 'vendor/tervory-tank/SOURCE').write_text(source_pin + '\n')
        for name in ('gates-7-8-current-core.patch', 'gates-7-8-runtime-config.patch',
                     'gates-7-8-rig-adapter.patch', 'gates-7-8-audit-cleanup.patch'):
            patch = ROOT / 'tank-patches' / name
            subprocess.run(['git', 'apply', '--check', str(patch)], cwd=tree, check=True)
            subprocess.run(['git', 'apply', str(patch)], cwd=tree, check=True)
        # Node tests need installed packages, never a second source checkout.
        for name in ('workspace', 'agents/rig/forge'):
            candidates = [ROOT / name / 'node_modules', VENDOR / name / 'node_modules']
            if name == 'workspace':
                candidates.insert(0, ROOT / '.checks/workspace-node/node_modules')
            source = next((p for p in candidates if p.is_dir()), None)
            if source is None:
                raise SystemExit('Missing locked Node dependencies for ' + name + '; install with npm ci --ignore-scripts')
            (tree / name / 'node_modules').symlink_to(source.resolve(), target_is_directory=True)
        env = dict(os.environ)
        env.setdefault('MEMORY_TEST_DATABASE_URL', env.get('RIG_TEST_DATABASE_URL', ''))
        env['PYTHONPATH'] = ':'.join(map(str, [tree / 'tank', tree / 'tests', tree / 'agents/_chassis',
                                             tree / 'agents/rig', tree / 'agents',
                                             VENDOR / 'tank', VENDOR / 'agents/_chassis', VENDOR, tree]))
        env.setdefault('READ1_CHROMIUM_EXECUTABLE', shutil.which('chromium') or '/usr/bin/chromium')
        env['RIG_SCREENSHOT_DIR'] = str(output / 'screenshots')
        env['PATH'] = str(tree / 'agents/rig/forge/node_modules/.bin') + ':' + env['PATH']
        browser_tools = ROOT / 'scripts/browser-check/node_modules'
        for module, variable in [('esbuild', 'RIG_ESBUILD_PATH'), ('playwright', 'RIG_PLAYWRIGHT_PATH')]:
            if not (browser_tools / module).is_dir():
                raise SystemExit('Install browser tools with npm ci --ignore-scripts --prefix scripts/browser-check')
            env[variable] = str(browser_tools / module)
        for name in ('POOL_SCHEMA_DATABASE_URL', 'RIG_TEST_DATABASE_URL'):
            if not env.get(name):
                raise SystemExit(name + ' must name a disposable local PostgreSQL database')
        from urllib.parse import urlsplit
        for name in ('POOL_SCHEMA_DATABASE_URL', 'RIG_TEST_DATABASE_URL'):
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
                  '--timeout=120']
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
