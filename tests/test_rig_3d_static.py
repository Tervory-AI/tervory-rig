"""Only public code modules get anonymous cross-origin embed access."""
import sys
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'agents/rig'))
from rigbox.three_d.static import ViewerFiles  # noqa: E402


@pytest.mark.asyncio
async def test_public_viewer_modules_allow_embed_imports_but_not_model_files(tmp_path):
    (tmp_path / 'widget-entry.js').write_text('export const fixture = true;')
    (tmp_path / 'model.glb').write_bytes(b'fixture')
    app = FastAPI()
    app.mount('/3d', ViewerFiles(directory=tmp_path))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://fixture.test') as client:
        code = await client.get('/3d/widget-entry.js', headers={'Origin': 'https://store.test'})
        assert code.headers['access-control-allow-origin'] == '*'
        assert code.headers['x-content-type-options'] == 'nosniff'
        model = await client.get('/3d/model.glb')
        assert 'access-control-allow-origin' not in model.headers
        assert (await client.get('/3d/../secret')).status_code == 404


def test_packaged_info_point_tap_and_model_local_pick():
    from playwright.sync_api import sync_playwright

    root = Path(__file__).resolve().parents[1]
    runtime = root / 'agents/rig/rigbox/three_d/widget/preview/runtime.js'
    fixture = root / 'tests/fixtures/rig_three_d/models/centre.glb'
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path='/usr/bin/chromium', args=[
            '--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'])
        page = browser.new_page()
        page.route('http://fixture.test/', lambda route: route.fulfill(content_type='text/html',
                   body='<div class="rig-3d-viewport"><canvas style="width:400px;height:300px"></canvas></div>'))
        page.route('http://fixture.test/runtime.js', lambda route: route.fulfill(path=runtime, content_type='text/javascript'))
        page.route('http://fixture.test/model.glb', lambda route: route.fulfill(path=fixture))
        page.goto('http://fixture.test/')
        result = page.evaluate('''async () => {
            const runtime = await import('/runtime.js');
            const bytes = await (await fetch('/model.glb')).arrayBuffer();
            const model = {role:'centre', mount:null, info_points:[{position_mm:[25,10,15],
              title:'Eyecup', text:'Fold down for use with glasses.'}]};
            const canvas = document.querySelector('canvas');
            window.stage = await runtime.createStage(canvas, [model], [bytes], true);
            const rect = canvas.getBoundingClientRect();
            return [stage.pickPoint(rect.left + rect.width / 2, rect.top + rect.height / 2),
                    stage.pickPoint(rect.left - 1, rect.top)];
        }''')
        assert len(result[0]) == 3 and all(abs(n) <= 100 for n in result[0])
        assert result[1] is None
        pin = page.get_by_role('button', name='1. Eyecup')
        pin.click()
        assert page.get_by_role('status').inner_text() == 'Eyecup\nFold down for use with glasses.'
        before = pin.evaluate('(button) => button.style.left')
        page.evaluate('stage.rotate(0.5)')
        assert pin.evaluate('(button) => button.style.left') != before
        page.evaluate('stage.dispose()')
        assert pin.count() == 0
        browser.close()


def test_shipped_studio_lighting_lifecycle_in_chromium():
    import subprocess

    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(['node', 'tests/fixtures/rig_three_d/studio-lighting-browser.mjs'], cwd=root,
                            capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stdout + result.stderr
