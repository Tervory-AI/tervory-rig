#!/usr/bin/env python3
"""Run unchanged Rig tests in their original layout using the verified vendor copy."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / 'vendor/tervory-tank'


def main():
    output = ROOT / '.checks'
    output.mkdir(exist_ok=True)
    # Materialize a disposable test tree: many existing tests use ROOT / 'tank'
    # or ROOT / 'workspace'. Product files retain their exact original paths.
    # Source stays under vendor; no sibling Tank checkout is read or changed.
    with tempfile.TemporaryDirectory(prefix='rig-check-') as folder:
        tree = Path(folder)
        for name in json.loads((ROOT / 'scripts/vendor-paths.json').read_text()):
            destination = tree / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(VENDOR / name, destination)
        moved = (ROOT / 'MOVED-PATHS.txt').read_text().splitlines()
        for name in moved:
            source = ROOT / name
            if source.is_dir():
                shutil.copytree(source, tree / name, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns('node_modules', '__pycache__', '*.pyc'))
            elif source.is_file():
                (tree / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, tree / name)
        # Validate shared patches only in this disposable test tree. Tank and
        # the source-verified vendor snapshot remain untouched.
        # Rig's additive command/routes patch also updates Tank's frozen registry.
        for source, name in [('registry-base.golden', 'registry_frozen.golden'),
                             ('registry_snapshot.py', 'test_registry_frozen.py')]:
            shutil.copy2(ROOT / 'scripts' / source, tree / 'tests' / name)
        # Gates 7+8: hermes is not in Rig's vendor subset. Copy the pinned Tank
        # hermes package into the disposable tree for offline MemoryClient contracts.
        tank_source = Path(os.environ.get('TANK_SOURCE_DIR', '/workspace/tank-src-69832'))
        source_pin = (VENDOR / 'SOURCE').read_text().strip()
        hermes_src = tank_source / 'hermes'
        if hermes_src.is_dir():
            import subprocess as _sp
            head = _sp.check_output(['git', '-C', str(tank_source), 'rev-parse', 'HEAD'], text=True).strip()
            if head != source_pin:
                raise SystemExit(f'TANK_SOURCE_DIR HEAD {head} does not match vendor SOURCE {source_pin}')
            shutil.copytree(hermes_src, tree / 'hermes', dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            # Hermes Docker copies zenas.pii detect.py to hermes/pii.py; mirror that offline.
            pii_src = tank_source / 'tank/skills/zenas.pii/1.0.0/detect.py'
            if not pii_src.is_file():
                pii_src = VENDOR / 'tank/skills/zenas.pii/1.0.0/detect.py'
            if pii_src.is_file():
                shutil.copy2(pii_src, tree / 'hermes' / 'pii.py')
            # Pin file for contract tests that read vendor SOURCE from the check tree.
            (tree / 'SOURCE').write_text(source_pin + '\n')
            (tree / 'vendor' / 'tervory-tank').mkdir(parents=True, exist_ok=True)
            (tree / 'vendor' / 'tervory-tank' / 'SOURCE').write_text(source_pin + '\n')
        elif not (tree / 'hermes' / 'service.py').is_file():
            raise SystemExit('hermes/service.py required: set TANK_SOURCE_DIR to Tank @ vendor SOURCE')
        for patch in sorted((ROOT / 'tank-patches').glob('*.patch')):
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
