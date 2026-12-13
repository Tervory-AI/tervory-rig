"""Source contracts only: no reconstruction, provider call, image or browser run."""
import ast
import copy
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import HTTPException
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'agents/rig'))
sys.path.insert(0, str(ROOT / 'agents/rig/forge'))

from capture_binding import digest, validate_request, verify_grant
from rigbox.three_d.capture_brain import BrainCaptureConsumer
from rigbox.three_d.contracts import Job, CaptureProvenance
from rigbox.three_d.forge import BrainForge, wire_job
from rigbox.three_d.assets import ForgeFiles, PhotoInputError
from agents.rig.rig_brain import forge as brain
from agents.rig.forge.gpu import GPU

ROOT = Path(__file__).resolve().parents[1]


def source():
    tenant, capture = uuid4(), uuid4()
    photos, data = [], []
    for slot in range(64):
        raw = b'\x89PNG\r\n\x1a\n' + b'contract-only-light-photo-' + str(slot).encode()
        data.append(raw)
        photos.append(dict(slot=slot, upload_id=str(uuid4()), revision=slot+1,
            sha256=hashlib.sha256(raw).hexdigest(), size_bytes=len(raw), width=1200, height=1200,
            warning='', ring=1 if slot<24 else 2 if slot<48 else 3,
            position=slot+1 if slot<24 else slot-23 if slot<48 else slot-47))
    manifest=dict(format='rig-capture-handoff/1',capture_id=str(capture), product_id='studio-light',
        source_revision=64, dimensions_mm=[20,30,40],photos=photos,coverage_reviewed=True,
        quality_reviewed=True,model_reconstructed=False,model_approved=False)
    return tenant,capture,manifest,data


@pytest_asyncio.fixture
async def compiled(monkeypatch):
    tenant,capture,manifest,data=source()
    # Only the existing authorization/catalogue lookups are isolated; no engine
    # output, reconstruction or approval is supplied by these test doubles.
    async def require(value): assert value==tenant
    async def product(value,identifier): assert value==tenant and identifier=='studio-light'
    consumer=object.__new__(BrainCaptureConsumer)
    consumer.engine=SimpleNamespace(require=require,catalogue=SimpleNamespace(product=product))
    monkeypatch.setattr('rigbox.three_d.capture_brain.require_owner',lambda value: require_owner(value,tenant))
    params=dict(anchors={'mount': {'position_mm':[0,0,0],'quaternion':[0,0,0,1]}},
                image='registry/rig-meshroom@sha256:'+'a'*64,cost_cap_usd=1,timeout_seconds=600)
    job, handoff, binding=await consumer.plan(tenant,capture,1,digest(manifest),manifest,**params)
    assert binding['approval_id'] is None  # Proposal has no execution authority.
    second=await consumer.plan(tenant,capture,1,digest(manifest),manifest,approval_id=uuid4(),**params)
    assert second[0].id==job.id
    binding['approval_id']=str(uuid4())
    job.inputs=[f'{tenant}/uploads/{p.upload_id}.png' for p in handoff.photos]
    body=wire_job(job);body['cost_cap_usd']='1';body['unit_mm']=1.0
    binding.update(photos=[dict(name=n.rsplit('/',1)[-1],sha256=p.sha256,size_bytes=p.size_bytes)
        for n,p in zip(job.inputs,handoff.photos)],request_sha256=digest(body))
    job.capture_binding=binding
    job.capture_provenance=CaptureProvenance(capture_id=capture,handoff_version=1,source_revision=64,
        manifest_sha256=digest(manifest),evidence_kind='brain-photogrammetry')
    return Job.model_validate(job.model_dump()), data, consumer, manifest, params


def require_owner(value,tenant):
    if value!=tenant: raise PermissionError('Foreign owner')


@pytest.mark.asyncio
async def test_exact_plan_and_drift_denials(compiled):
    job,data,consumer,manifest,params=compiled
    body=wire_job(job);validate_request(body)
    assert brain.Approval.model_validate(body).capture_binding==job.capture_binding
    for field,value in [('tenant_id',str(uuid4())),('job_id',str(uuid4())),('cost_cap_usd','2'),
                        ('dimensions_mm',[21,30,40]),('timeout_seconds',700)]:
        with pytest.raises(ValueError):validate_request({**body,field:value})
    for change in ({'anchors':{}},{'cost_cap_usd':0},{'image':'registry/rig:latest'},{'cost_cap_usd':0.0000001}):
        with pytest.raises(ValueError):
            await consumer.plan(job.tenant_id,manifest['capture_id'],1,digest(manifest),manifest,**{**params,**change})
    with pytest.raises(PermissionError):
        await consumer.plan(uuid4(),manifest['capture_id'],1,digest(manifest),manifest,**params)
    with pytest.raises(ValueError):
        await consumer.plan(job.tenant_id,manifest['capture_id'],1,'0'*64,manifest,**params)
    # Anchor edits produce a different stable admission job, not an overwrite.
    changed=copy.deepcopy(params);changed['anchors']['mount']['position_mm']=[1,0,0]
    new=await consumer.plan(job.tenant_id,manifest['capture_id'],1,digest(manifest),manifest,**changed)
    assert new[0].id!=job.id


@pytest.mark.asyncio
async def test_staging_verifies_all_inputs_before_writes_and_retry(compiled):
    job,data,*_=compiled
    files=object.__new__(ForgeFiles);objects={};puts=[]
    files.prefix=lambda value:f'forge/{value.tenant_id}/{value.id}/'
    files._prefix=lambda *args,**kwargs:'unused/'
    files._bucket='contract-only';files._host='objects.invalid'
    files._signed_digest=lambda *args:{};files._sign=lambda *args:{}
    class Stream(httpx.AsyncByteStream):
        def __init__(self,data):self.data=data
        async def __aiter__(self):yield self.data
    async def transport(request):
        key=request.url.path
        if request.method=='PUT':
            payload=await request.aread();puts.append(key)
            if key in objects:return httpx.Response(412)
            objects[key]=payload;return httpx.Response(200)
        return httpx.Response(200,stream=Stream(objects[key])) if key in objects else httpx.Response(404)
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        files._http=client
        async def bad(index):return data[index]+b'changed' if index==63 else data[index]
        with pytest.raises(PhotoInputError):await files.stage(job,read_capture=bad)
        assert not puts
        async def read(index):return data[index]
        await files.stage(job,read_capture=read)
        await files.verify_capture(job)
        await files.stage(job,read_capture=read)
        assert len(objects)==64 and len(puts)==128
        objects[next(iter(objects))]=b'\x89PNG\r\n\x1a\nchanged'
        with pytest.raises(PhotoInputError):await files.verify_capture(job)
        with pytest.raises(Exception):await files.stage(job,read_capture=read)


@pytest.mark.asyncio
async def test_room_and_brain_default_off_and_exact_existing_admission(compiled,monkeypatch):
    job,*_=compiled
    calls=[]
    class Files:
        async def verify_capture(self, value):calls.append('read')
    forge=BrainForge(None,'contract-only',Files())
    with pytest.raises(Exception):await forge.submit(job)
    assert not calls
    approval=brain.Approval.model_validate(wire_job(job))
    brain.bind_capture_bridge()
    with pytest.raises(HTTPException) as denied:await brain.check_capture_admission(approval,'contract-only')
    assert denied.value.status_code==503
    state={'state':'approved','run_id':str(job.id)}
    grant=dict(tenant_id=str(job.tenant_id),job_id=str(job.id),method='photogrammetry',
        image=job.capture_binding['image'],timeout_seconds=job.timeout_seconds,
        paid_step_approval_id=job.capture_binding['approval_id'])
    from fastapi.responses import JSONResponse
    async def forward(method,base,path,**kwargs):
        calls.append((method,path))
        if method=='GET':
            assert kwargs['params']=={'tenant_id':str(job.tenant_id)}
            return JSONResponse(state)
        assert path=='/v1/agents/rig/forge/reserve'
        assert kwargs['json']['cost_cap_usd']=='1' # Original typed budget, not zero cost.
        return JSONResponse(grant)
    monkeypatch.setattr(brain,'forward',forward)
    brain.bind_capture_bridge(enabled=True)
    try:
        await brain.check_capture_admission(approval,'contract-only')
        for replacement in ('denied','pending'):
            state['state']=replacement;calls.clear()
            with pytest.raises(HTTPException):await brain.check_capture_admission(approval,'contract-only')
            assert len(calls)==1 # No reserve/claim/launch on absent current approval.
        state['state']='approved';state['run_id']=str(uuid4())
        with pytest.raises(HTTPException):await brain.check_capture_admission(approval,'contract-only')
        state['run_id']=str(job.id)
        for key,value in [('image','registry/other@sha256:'+'b'*64),('paid_step_approval_id',str(uuid4())),
                          ('tenant_id',str(uuid4())),('job_id',str(uuid4())),('timeout_seconds',61)]:
            original=grant[key];grant[key]=value
            with pytest.raises(HTTPException):await brain.check_capture_admission(approval,'contract-only')
            grant[key]=original
    finally:brain.bind_capture_bridge()
    assert not any(path.endswith(('/claim','/launch')) for _,path in calls)


@pytest.mark.asyncio
async def test_gpu_mismatch_stops_before_claim_or_provider(compiled):
    job,*_=compiled;calls=[]
    async def relay(action,body):
        calls.append(action)
        return dict(tenant_id=str(job.tenant_id),job_id=str(job.id),image='registry/wrong@sha256:'+'b'*64,
                    timeout_seconds=600,method='photogrammetry',paid_step_approval_id=job.capture_binding['approval_id'])
    async def save(value):raise AssertionError('No provider')
    with pytest.raises(ValueError):
        await GPU().run({'tenant_id':str(job.tenant_id),'job_id':str(job.id),'home_region':'us-east'},
            'photogrammetry',transfers={'manifest':wire_job(job)},timeout=600,cap='1',relay=relay,
            save_provider=save,namespace='contract-only')
    assert calls==['reserve']


def test_packaging_and_cpu_contract_static():
    # No CPU imports are substituted: boto3 is absent in the resident test venv.
    source=ROOT/'agents/rig/forge/capture_binding.py'
    for path in ('agents/rig/Dockerfile','agents/rig/Dockerfile.brain','agents/rig/forge/gpu/Dockerfile.meshroom'):
        assert 'capture_binding.py' in (ROOT/path).read_text()
    assert source.is_file()
    tree=ast.parse((ROOT/'agents/rig/forge/service.py').read_text())
    job=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='Job')
    assert any(isinstance(n,ast.AnnAssign) and n.target.id=='capture_binding' for n in job.body)
    assert 'validate_request(self.model_dump' in ast.unparse(job)
    for path in ('agents/rig/forge/gpu/entrypoint.py','agents/rig/rig_brain/forge.py'):
        ast.parse((ROOT/path).read_text())


@pytest.mark.asyncio
async def test_consumer_stops_before_submission_if_approval_missing_or_photo_changes(compiled):
    job,data,consumer,manifest,params=compiled
    consumer.enabled=True
    consumer.forge=SimpleNamespace(capture_enabled=True)
    reads=[]
    async def read(tenant,capture,photo):
        reads.append(photo.slot)
        return data[photo.slot] + (b'changed' if photo.slot==63 else b'')
    with pytest.raises(ValueError,match='execution approval'):
        await consumer.prepare(job.tenant_id,manifest['capture_id'],1,digest(manifest),manifest,read,**params)
    assert reads==[]
    with pytest.raises(ValueError,match='Photo integrity'):
        await consumer.prepare(job.tenant_id,manifest['capture_id'],1,digest(manifest),manifest,read,
                               approval_id=job.capture_binding['approval_id'],**params)
    assert len(reads)==64


@pytest.mark.asyncio
async def test_consumer_compiles_exact_png_request_without_submitting_a_job(compiled):
    job,data,consumer,manifest,params=compiled
    consumer.enabled=True
    staged=[]
    class Files:
        async def stage(self,actual,*,read_capture):
            validate_request(wire_job(actual))
            assert actual.id==job.id
            assert actual.capture_binding==job.capture_binding
            for i in range(64):assert await read_capture(i)==data[i]
            staged.append(actual)
    consumer.forge=SimpleNamespace(capture_enabled=True,files=Files())
    class StopBeforeSubmission(Exception):pass
    async def previous(tenant,identifier):return None
    async def stop(tenant,actual):raise StopBeforeSubmission()
    consumer.engine.store=SimpleNamespace(job=previous)
    consumer.engine.submit=stop
    async def read(tenant,capture,photo):return data[photo.slot]
    with pytest.raises(StopBeforeSubmission):
        await consumer.prepare(job.tenant_id,manifest['capture_id'],1,digest(manifest),manifest,read,
                               approval_id=job.capture_binding['approval_id'],**params)
    assert len(staged)==1


@pytest.mark.asyncio
async def test_gpu_worker_rejects_changed_photo_before_native_command(compiled,monkeypatch):
    job,data,*_=compiled
    spec=importlib.util.spec_from_file_location('capture_entry',ROOT/'agents/rig/forge/gpu/entrypoint.py')
    entry=importlib.util.module_from_spec(spec);spec.loader.exec_module(entry)
    names=[p['name'] for p in job.capture_binding['photos']]
    prefix=f'/tervory-rig/forge/{job.tenant_id}/{job.id}/'
    def url(folder,name):return 'https://'+'a'*32+'.r2.cloudflarestorage.com'+prefix+folder+'/'+name+'?contract-only'
    transfer={'manifest':wire_job(job),'get':{name:url('inputs',name) for name in names},
              'put':{name:url('gpu',name) for name in ['result.glb','source.zip']}}
    monkeypatch.setenv('FORGE_TRANSFERS',json.dumps(transfer))
    monkeypatch.setenv('FORGE_TENANT_ID',str(job.tenant_id));monkeypatch.setenv('FORGE_JOB_ID',str(job.id))
    def download(url,path,limit):path.write_bytes(data[names.index(path.name)]+b'changed')
    monkeypatch.setattr(entry,'download',download)
    def forbidden(*args,**kwargs):raise AssertionError('Native execution or upload is forbidden in this check')
    monkeypatch.setattr(entry.subprocess,'run',forbidden);monkeypatch.setattr(entry,'upload',forbidden)
    with pytest.raises(ValueError,match='before reconstruction'):entry.main('photogrammetry')


@pytest.mark.asyncio
async def test_actual_brain_route_off_admitted_retry_and_revoked_launch(compiled,monkeypatch,tmp_path):
    job,*_=compiled
    monkeypatch.setenv('TANK_KEY','ephemeral-contract-key');monkeypatch.setenv('TANK_REGION','us-east')
    monkeypatch.setenv('DATA_DIR',str(tmp_path))
    async def peers():return {'10.0.0.2'}
    monkeypatch.setattr(brain,'forge_addresses',peers)
    calls=[];status={'state':'approved','run_id':str(job.id)}
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    async def forward(method,base,path,**kwargs):
        calls.append((method,path))
        if method=='GET':return JSONResponse(status)
        if path.endswith('/reserve'):
            return JSONResponse(dict(tenant_id=str(job.tenant_id),job_id=str(job.id),method='photogrammetry',
                image=job.capture_binding['image'],timeout_seconds=job.timeout_seconds,
                paid_step_approval_id=job.capture_binding['approval_id']))
        assert path=='/jobs' # Never call Tank claim or launch in this contract check.
        assert kwargs['json']['capture_binding']==job.capture_binding
        return JSONResponse({'status':'queued'},status_code=202)
    monkeypatch.setattr(brain,'forward',forward)
    app=FastAPI();app.include_router(brain.router)
    body=wire_job(job)
    brain.bind_capture_bridge()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app,client=('10.0.0.2',1)),base_url='http://brain') as client:
        assert (await client.post('/forge/jobs',json=body)).status_code==401
        headers={'X-Tank-Key':'ephemeral-contract-key'}
        assert (await client.post('/forge/jobs',json=body,headers=headers)).status_code==503
        assert calls==[]
        brain.bind_capture_bridge(enabled=True)
        try:
            for _ in range(2):assert (await client.post('/forge/jobs',json=body,headers=headers)).status_code==202
            import sqlite3
            with sqlite3.connect(tmp_path/'forge-approvals.sqlite3') as db:
                assert db.execute('SELECT count(*) FROM jobs').fetchone()[0]==1
                saved=json.loads(db.execute('SELECT request FROM jobs').fetchone()[0])
                assert saved['capture_binding']==job.capture_binding
            status['state']='denied';calls.clear()
            scope={key:body[key] for key in ('tenant_id','job_id','home_region')}
            launch={**scope,'namespace':'contract-only','transfers':{'manifest':body}}
            assert (await client.post('/forge/relay/launch',json=launch)).status_code==403
            assert len(calls)==1 and calls[0][0]=='GET'
            assert (await client.post('/forge/relay/claim',json=scope)).status_code==403
        finally:brain.bind_capture_bridge()
