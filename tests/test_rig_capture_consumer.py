"""Private handoff integrity and existing forge result validation, no providers."""
import hashlib
import json
from uuid import uuid4
import pytest
from pydantic import ValidationError
from test_rig_3d_engine import rig
from fixtures.rig_three_d.sample import TENANT, WITHOUT_3D
from fixtures.rig_three_d.forge import StubForge
from rigbox.service import RigError
from rigbox.three_d.capture_consumer import CaptureConsumer, PrivateCaptureBackend, Handoff
from rigbox.three_d.contracts import Result

class Fixture(PrivateCaptureBackend):
    evidence_kind='deterministic-fixture'
    def __init__(self):
        self.forge=StubForge();self.staged={};self.calls=0;self.pending=False;self.wrong=False;self.corrupt=False;self.interrupt=False
    async def stage(self,job,photos):
        values=tuple((name,photo.sha256,data) for name,photo,data in photos)
        key=(job.tenant_id,job.id)
        assert self.staged.setdefault(key,values)==values
    async def submit(self,job):
        self.calls+=1
        if self.interrupt:
            self.interrupt=False
            raise ConnectionError('Synthetic lost acknowledgement')
        return await self.forge.submit(job)
    async def poll(self,job):
        if self.pending:return Result(id=job.id,tenant_id=job.tenant_id,status='running')
        result=await self.forge.poll(job)
        return result.model_copy(update={'tenant_id':WITHOUT_3D}) if self.wrong else result
    async def artifact(self,job):return b'corrupt' if self.corrupt else await self.forge.artifact(job)


def source():
    capture=uuid4();photos=[];data={}
    for slot in range(64):
        upload=uuid4();raw=b'synthetic-photo-'+str(slot).encode();data[upload]=raw
        photos.append(dict(slot=slot,upload_id=str(upload),revision=slot+1,sha256=hashlib.sha256(raw).hexdigest(),size_bytes=len(raw),width=1200,height=1200,warning='',ring=1 if slot<24 else 2 if slot<48 else 3,position=slot+1 if slot<24 else slot-23 if slot<48 else slot-47))
    manifest=dict(format='rig-capture-handoff/1',capture_id=str(capture),product_id='part-a',source_revision=64,dimensions_mm=[40,40,40],photos=photos,coverage_reviewed=True,quality_reviewed=True,model_reconstructed=False,model_approved=False)
    async def read(tenant,found,photo):
        assert tenant==TENANT and found==capture
        return data[photo.upload_id]
    return capture,manifest,data,read


def digest(manifest):return hashlib.sha256(json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()).hexdigest()


@pytest.mark.parametrize('change',['missing','order','duplicate','future','ring','extra','dimensions'])
def test_invalid_handoff_never_enters_forge(change):
    _,m,_,_=source()
    if change=='missing':m['photos'].pop()
    elif change=='order':m['photos'].reverse()
    elif change=='duplicate':m['photos'][1]['sha256']=m['photos'][0]['sha256']
    elif change=='future':m['photos'][0]['revision']=65
    elif change=='ring':m['photos'][0]['ring']=3
    elif change=='extra':m['tenant_id']=str(WITHOUT_3D)
    else:m['dimensions_mm']=[0,40,40]
    with pytest.raises(ValidationError):Handoff.model_validate(m)


@pytest.mark.asyncio
async def test_verified_inputs_provenance_retry_and_default_forge_isolation(rig):
    engine,pool,client,_=rig;backend=Fixture();consumer=CaptureConsumer(engine,backend)
    capture,m,data,read=source();sha=digest(m)
    backend.interrupt=True
    with pytest.raises(ConnectionError):await consumer.prepare(TENANT,capture,1,sha,m,read)
    backend.pending=True
    pending=await consumer.prepare(TENANT,capture,1,sha,m,read)
    assert pending['status']=='queued' and len(backend.staged)==1
    assert (await engine.poll(TENANT,pending['id']))['status']=='queued'
    backend.pending=False
    saved=await CaptureConsumer(engine,backend).prepare(TENANT,capture,1,sha,m,read)
    assert saved['id']==pending['id'] and saved['status']=='draft'
    calls=backend.calls
    assert (await consumer.prepare(TENANT,capture,1,sha,m,read))==saved
    assert backend.calls==calls
    assert saved['capture_provenance']['manifest_sha256']==sha
    assert saved['capture_provenance']['evidence_kind']=='deterministic-fixture'
    dashboard=await engine.store.jobs(TENANT)
    assert next(row for row in dashboard if str(row['id'])==saved['id'])['capture_provenance']==saved['capture_provenance']
    row=await engine.store.job(TENANT,saved['id'])
    assert row['review'] is None and row['approved_at'] is None
    from rigbox.three_d.contracts import Job
    with pytest.raises(RigError):await engine.submit(TENANT,Job.model_validate(row['request']))
    data[next(iter(data))]=b'corrupt'
    with pytest.raises(ValueError,match='Photo integrity'):await consumer.prepare(TENANT,capture,1,sha,m,read)
    assert backend.calls==calls


@pytest.mark.asyncio
async def test_bad_identity_hash_and_result_fail_closed(rig):
    engine,_,_,_=rig;backend=Fixture();consumer=CaptureConsumer(engine,backend)
    capture,m,data,read=source();sha=digest(m)
    with pytest.raises(ValueError):await consumer.prepare(TENANT,capture,0,sha,m,read)
    with pytest.raises(ValueError):await consumer.prepare(TENANT,uuid4(),1,sha,m,read)
    with pytest.raises(ValueError):await consumer.prepare(TENANT,capture,1,'0'*64,m,read)
    with pytest.raises(RigError):await consumer.prepare(WITHOUT_3D,capture,1,sha,m,read)
    assert backend.calls==0 and not backend.staged
    key=next(iter(data));original=data[key];data[key]=b'altered before intake'
    with pytest.raises(ValueError,match='Photo integrity'):await consumer.prepare(TENANT,capture,1,sha,m,read)
    del data[key]
    with pytest.raises(KeyError):await consumer.prepare(TENANT,capture,1,sha,m,read)
    assert backend.calls==0 and not backend.staged
    data[key]=original
    backend.wrong=True
    with pytest.raises(RigError):await consumer.prepare(TENANT,capture,1,sha,m,read)
    row=await engine.store.job(TENANT,consumer.job_id(TENANT,capture,1,sha));assert row['status']=='queued'
    backend.wrong=False;backend.corrupt=True
    failed=await consumer.prepare(TENANT,capture,1,sha,m,read)
    assert failed['status']=='failed'
    with pytest.raises(ValueError):CaptureConsumer(engine,StubForge())
