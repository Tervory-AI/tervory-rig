"""Disposable R2 browser corridor. Real Next actions, Tank router, Rig and Postgres.

Identity-provider login and Tank's infrastructure dependencies are fixture adapters;
no live identities, credentials, network services or model providers are used.
Run under scripts/with_postgres.py with R2_WORKSPACE and R2_RECEIPT_DIR.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time
from types import SimpleNamespace
from uuid import UUID, uuid4
from urllib.parse import urlsplit

import asyncpg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
import httpx
import uvicorn
from rig_three_d import build_router
from rigbox.api import mount as public_mount
from rigbox.three_d.api import mount
from rigbox.three_d.contracts import Job, Review
from rigbox.three_d.static import ViewerFiles
from fixtures.rig_three_d.sample import TENANT, WITHOUT_3D, PUBLIC_KEY, seed

ROOT = Path(__file__).resolve().parents[3]


async def run():
    workspace = Path(os.environ['R2_WORKSPACE']).resolve()
    receipt = Path(os.environ['R2_RECEIPT_DIR']).resolve()
    receipt.mkdir(parents=True, exist_ok=True)
    database = os.environ['RIG_TEST_DATABASE_URL']
    parsed = urlsplit(database)
    if parsed.hostname not in {'127.0.0.1', 'localhost', '::1'} or parsed.path != '/rig_test':
        raise ValueError('Use scripts/with_postgres.py and its disposable rig_test database')
    pool = await asyncpg.create_pool(database)
    with tempfile.TemporaryDirectory(prefix='studio-points-') as folder:
        config_path = Path(folder) / 'session.json'
        room_key, service_key, assertion_key, session_key = [secrets.token_urlsafe(32) for _ in range(4)]
        os.environ['TANK_KEY'] = room_key
        engine, _ = await seed(pool, Path(folder) / 'models', approve_models=False)
        await engine.store.set_entitlement(WITHOUT_3D, True, None, 'USD')
        await pool.execute("UPDATE agent_rig.products SET name='Studio LED panel' WHERE tenant_id=$1 AND sku='part-a'", TENANT)
        job = Job(id=uuid4(), tenant_id=TENANT, product_id='part-a', source='scan',
                  inputs=[f'{TENANT}/uploads/fixture-{n}.jpg' for n in range(50)], dimensions_mm=[40,40,40], cost_cap_usd=0)
        await engine.submit(str(TENANT), job)
        await engine.poll(str(TENANT), job.id)
        await engine.approve(str(TENANT), job.id, Review(scale=True, appearance=True, attachment_points=True), 'fixture-reviewer')
        model = await engine.store.job(TENANT, job.id)
        app = FastAPI(docs_url=None, redoc_url=None)
        public_mount(app); mount(app)
        app.state.rig, app.state.rig_three_d = engine.catalogue, engine
        @app.middleware('http')
        async def record_calls(request: Request, call_next):
            response = await call_next(request)
            with (receipt / 'fixture-http.jsonl').open('a') as trace:
                trace.write(json.dumps({'method': request.method, 'path': request.url.path, 'status': response.status_code}) + '\n')
            return response

        room = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://rig.fixture')

        async def require_key(request: Request):
            if request.headers.get('x-tank-key') != service_key:
                raise HTTPException(401)
            if request.url.path == '/v1/trigger-signin/config':
                return
            try:
                encoded, signature = request.headers['x-tervory-user-assertion'].split('.')
                expected = hmac.new(assertion_key.encode(), ('tervory-user-v1\n' + encoded).encode(), hashlib.sha256).hexdigest()
                assert hmac.compare_digest(signature, expected)
                identity = json.loads(base64.urlsafe_b64decode(encoded + '=' * (-len(encoded) % 4)))
                assert identity['method'] == request.method and identity['target'] == request.url.path
                assert identity['body_sha256'] == hashlib.sha256(await request.body()).hexdigest()
                assert abs(identity['iat'] - time.time()) < 60 and identity['role'] == 'org:admin'
                assert identity['tenant_id'] == request.headers['x-tervory-tenant']
                assert identity['user_id'] == request.headers['x-tervory-user']
                request.state.fixture_tenant = identity['tenant_id']
            except (KeyError, ValueError, AssertionError):
                raise HTTPException(403) from None

        async def body(request):
            raw = await request.body()
            if len(raw) > 8192: raise HTTPException(413)
            return json.loads(raw)

        def tenant(request, value=None):
            chosen = (value or {}).get('tenant_id') or request.query_params.get('tenant_id')
            if chosen != request.state.fixture_tenant: raise HTTPException(403)
            return UUID(chosen)

        async def room_call(method, path, params, content, *, timeout):
            return await room.request(method, path, params=params, content=content,
                                      headers={'X-Tank-Key': room_key, 'Content-Type': 'application/json'})

        app.include_router(build_router(SimpleNamespace(require_key=require_key, _rig_body=body, _rig_tenant=tenant,
            _rig_call=room_call, _rig_response=lambda response, tenant: Response(response.content, status_code=response.status_code, media_type='application/json'))))

        @app.get('/v1/trigger-signin/config')
        async def signin_config(request: Request):
            await require_key(request)
            return {'regions': {'us-east': {'issuer': 'https://auth.tervory.com', 'client_id': 'fixture',
                'workspace_client_id': 'fixture', 'project_id': 'fixture', 'organisations': {'1': str(TENANT), '2': str(WITHOUT_3D)}, 'founders': []}}}

        @app.get('/v1/tenants/{tenant_id}/home')
        async def home(tenant_id: str, request: Request):
            await require_key(request)
            if request.state.fixture_tenant != tenant_id: raise HTTPException(403)
            return {'tenant_id': tenant_id, 'home_region': 'us-east'}

        @app.get('/fixture/receipt')
        async def saved():
            row = await engine.store.job(TENANT, job.id)
            return {'model_id': str(job.id), 'model_sha256': row['report']['sha256'], 'points': row['info_points']}

        @app.get('/fixture/viewer')
        async def viewer():
            return HTMLResponse('''<!doctype html><html lang="en"><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>Studio model viewer</title></head>
<body style="margin:0"><main id="viewer"></main><script type="module">
import {mount} from '/3d/widget-entry.js';
window.closeViewer = await mount(document.querySelector('#viewer'), location.origin, 'rk_pub_rig5_sample', {product_id:'part-a'}, null, {productName:'Studio LED panel',storeName:'Studio fixture'});
</script></body></html>''')

        app.mount('/3d', ViewerFiles(directory=ROOT / 'agents/rig/rigbox/three_d/widget', html=True))
        config_path.write_text(json.dumps({'secret': session_key, 'model_id': str(job.id), 'model_sha256': model['report']['sha256'],
                                          'tenants': [str(TENANT), str(WITHOUT_3D)]}))
        config_path.chmod(0o600)
        server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=8035, log_level='warning'))
        task = asyncio.create_task(server.serve())
        while not server.started: await asyncio.sleep(.05)
        # Supply only test-scoped settings; never inherit configured service credentials.
        env = {name: os.environ[name] for name in ('PATH', 'LANG', 'NODE_EXTRA_CA_CERTS') if name in os.environ}
        env.update(TANK_URL='http://127.0.0.1:8035', TANK_API_KEY=service_key,
                   TANK_WORKSPACE_ASSERTION_KEY=assertion_key, TRIGGER_SIGNIN_WORKSPACE_SECRET=session_key,
                   NEXTAUTH_URL='https://app.tervory.com', NEXT_TELEMETRY_DISABLED='1',
                   R2_FIXTURE_CONFIG=str(config_path), R2_RECEIPT_DIR=str(receipt))
        log = (receipt / 'next-server.log').open('w')
        next_server = subprocess.Popen(['node', 'node_modules/next/dist/bin/next', 'start', '-p', '3100', '-H', '127.0.0.1'], cwd=workspace / 'workspace', env=env, stdout=log, stderr=log)
        try:
            async with httpx.AsyncClient() as probe:
                for _ in range(120):
                    try:
                        if (await probe.get('http://127.0.0.1:3100/api/health')).status_code < 500: break
                    except httpx.HTTPError: pass
                    await asyncio.sleep(.5)
                else: raise RuntimeError('Next did not start')
            process = await asyncio.create_subprocess_exec('node', 'tests/browser/rig-info-points-roundtrip.cjs', cwd=workspace, env=env)
            code = await process.wait()
            if code: raise RuntimeError('Browser round trip failed')
        finally:
            next_server.terminate(); next_server.wait(timeout=20); log.close()
            server.should_exit = True
            await task
            await room.aclose()
            await pool.close()


if __name__ == '__main__':
    asyncio.run(run())
