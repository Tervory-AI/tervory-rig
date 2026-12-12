"""RIG-5 state transitions, tenant boundaries and real empty/reapplied Postgres."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT / "agents/rig", ROOT / "agents/_chassis"):
    sys.path.insert(0, str(folder))

from rigbox.api import mount as public_mount  # noqa: E402
from rigbox.service import RigError, hash_key  # noqa: E402
from rigbox.three_d.api import mount  # noqa: E402
from rigbox.three_d.contracts import Assembly, Job, Review, Report  # noqa: E402
from rigbox.three_d.engine import check_artifact  # noqa: E402
from rigbox.three_d.forge import BrainForge  # noqa: E402
from fixtures.rig_three_d.sample import TENANT, WITHOUT_3D, PUBLIC_KEY, PLAIN_KEY, seed  # noqa: E402


@pytest.mark.asyncio
async def test_workspace_corridor_requires_room_key_tenant_and_review(rig, monkeypatch):
    engine, pool, client, _ = rig
    room_key = secrets.token_urlsafe(32)
    monkeypatch.setenv("TANK_KEY", room_key)
    headers = {"X-Tank-Key": room_key}
    body = {"tenant_id": str(TENANT), "actor": "reviewer-fixture", "payload": {}}
    root = "/v1/rig/internal/3d/workspace/"
    assert (await client.post(root + "dashboard", json=body)).status_code == 401
    assert (await client.post(root + "dashboard", headers={"X-Rig-Key": PUBLIC_KEY}, json=body)).status_code == 401
    assert (await client.post(root + "dashboard", headers=headers, json={**body, "actor": ""})).status_code == 403
    assert (await client.post(root + "dashboard", headers=headers, json={**body, "tenant_id": str(WITHOUT_3D)})).status_code == 403
    caps = await client.post(root + "capabilities", headers=headers, json={**body, "actor": ""})
    assert caps.json()["rig_3d"] is True
    assert (await client.post(root + "entitlement", headers=headers, json=body)).status_code == 422
    request = job()
    submitted = await client.post(root + "submit", headers=headers, json={**body, "payload": request.model_dump(mode="json")})
    assert submitted.status_code == 200
    dashboard = (await client.post(root + "dashboard", headers=headers, json=body)).json()
    assert dashboard["jobs"][0]["status"] == "draft"
    preview = await client.post(root + "preview", headers=headers, json={**body, "payload": {"id": str(request.id)}})
    assert preview.content[:4] == b"glTF" and "no-store" in preview.headers["cache-control"]
    review = {"id": str(request.id), "review": {"scale": True, "appearance": True}}
    assert (await client.post(root + "approve", headers=headers, json={**body, "payload": review})).status_code == 422
    review["review"]["attachment_points"] = True
    assert (await client.post(root + "approve", headers=headers, json={**body, "payload": review})).status_code == 200
    actor = await pool.fetchval("SELECT reviewed_by FROM agent_rig.rig_3d_jobs WHERE tenant_id=$1 AND id=$2", TENANT, request.id)
    assert actor == "reviewer-fixture"
    assert (await client.post(root + "runtime", headers=headers, json={**body, "payload": {"name": "../api.py"}})).status_code == 422
    runtime = await client.post(root + "runtime", headers=headers, json={**body, "payload": {"name": "runtime.js"}})
    assert runtime.status_code == 200 and "no-store" in runtime.headers["cache-control"]
    kiosk = str(uuid4())
    reset = await client.post(root + "reset", headers=headers, json={**body, "payload": {"id": kiosk}})
    assert reset.json()["revision"] == 1
    assert await engine.store.kiosk(WITHOUT_3D, kiosk) == 0


@pytest.mark.asyncio
async def test_tank_proxy_does_not_accept_unscoped_or_entitlement_writes(rig, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", os.environ.get("RIG_TEST_DATABASE_URL") or os.environ["POOL_SCHEMA_DATABASE_URL"])
    monkeypatch.setenv("LITELLM_MASTER_KEY", secrets.token_urlsafe(32))
    monkeypatch.setenv("TANK_API_KEY", secrets.token_urlsafe(32))
    import main as tank
    from rig_three_d import build_router
    _, _, room, _ = rig
    room_key, workspace_key = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    monkeypatch.setenv("TANK_KEY", room_key)
    monkeypatch.setenv("TANK_KEY_RIG", room_key)
    monkeypatch.setenv("TANK_API_KEY", workspace_key)
    monkeypatch.setattr(tank, "TANK_API_KEY", workspace_key)
    monkeypatch.setattr(tank, "_http", room)
    monkeypatch.setattr(tank, "RIG_AGENT_URL", "http://rig.test")
    app = FastAPI(); app.include_router(build_router(tank))
    headers = {"X-Tank-Key": workspace_key, "X-Tervory-User": "reviewer-fixture"}
    body = {"tenant_id": str(TENANT), "payload": {}}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://tank.test") as client:
        root = "/v1/rig/3d/workspace/"
        assert (await client.post(root + "capabilities", json=body)).status_code == 401
        assert (await client.post(root + "capabilities", headers=headers, json=body)).json()["rig_3d"] is True
        assert (await client.post(root + "dashboard", headers={"X-Tank-Key": workspace_key}, json=body)).status_code == 403
        assert (await client.post(root + "dashboard", headers=headers, json={})).status_code == 400
        assert (await client.post(root + "entitlement", headers=headers, json=body)).status_code == 404
        assert (await client.post(root + "dashboard?tenant_id=" + str(WITHOUT_3D), headers=headers, json=body)).status_code == 403
        foreign = job().model_dump(mode="json"); foreign["tenant_id"] = str(WITHOUT_3D)
        assert (await client.post(root + "submit", headers=headers, json={**body, "payload": foreign})).status_code == 403
        request = job().model_dump(mode="json")
        assert (await client.post(root + "submit", headers=headers, json={**body, "payload": request})).status_code == 200
        assert (await client.post(root + "dashboard", headers=headers, json=body)).json()["jobs"][0]["status"] == "draft"
        data = await client.post(root + "preview", headers=headers, json={**body, "payload": {"id": request["id"]}})
        assert data.content[:4] == b"glTF" and "no-store" in data.headers["cache-control"]


@pytest_asyncio.fixture
async def rig(tmp_path):
    url = os.environ.get("RIG_TEST_DATABASE_URL") or os.environ.get("POOL_SCHEMA_DATABASE_URL")
    if not url:
        if os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
            pytest.fail("RIG-5 requires the CI Postgres service")
        pytest.skip("Set RIG_TEST_DATABASE_URL for the real database checks")
    name = "rig3d_" + uuid4().hex
    admin = await asyncpg.connect(url)
    await admin.execute(f'CREATE DATABASE "{name}"')
    parts = urlsplit(url)
    database = urlunsplit((parts.scheme, parts.netloc, "/" + name, "", ""))
    pool = await asyncpg.create_pool(database, min_size=1, max_size=4)
    try:
        engine, key = await seed(pool, tmp_path, approve_models=False)
        # Apply the entire room schema again, as the real app does on every boot.
        await engine.catalogue.store.apply_schema()
        app = FastAPI()
        public_mount(app); mount(app)
        app.state.rig, app.state.rig_three_d = engine.catalogue, engine
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://rig.test") as client:
            yield engine, pool, client, key
    finally:
        await pool.close()
        await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        await admin.close()


def job(product="centre", **changes):
    dimensions = {"centre": (160,70,110), "part-a": (40,40,40), "part-b": (40,60,40), "part-tall": (40,70,40)}
    value = dict(id=uuid4(), tenant_id=TENANT, product_id=product, source="scan",
                 inputs=[f"{TENANT}/uploads/photo-{n}.jpg" for n in range(50)], dimensions_mm=dimensions[product], cost_cap_usd=0)
    return Job(**(value | changes))


async def approve_all(engine):
    for product in ("centre", "part-a", "part-b", "part-tall"):
        request = job(product)
        await engine.submit(str(TENANT), request)
        assert (await engine.poll(str(TENANT), request.id))["status"] == "draft"
        await engine.approve(str(TENANT), request.id, Review(scale=True, appearance=True, attachment_points=True), "test-reviewer")
    for part, anchor in [("part-a", "left"), ("part-tall", "left"), ("part-b", "right")]:
        await engine.mount_points(str(TENANT), part, "centre", anchor, "attach")


@pytest.mark.asyncio
async def test_draft_hidden_until_all_human_checks_and_idempotent_submission(rig):
    engine, _, client, admin = rig
    request = job()
    response = await client.post("/v1/rig/admin/3d/jobs", headers={"X-Rig-Key": admin}, json=request.model_dump(mode="json"))
    assert response.status_code == 202
    assert (await engine.submit(str(TENANT), request))["id"] == str(request.id)
    assert (await engine.poll(str(TENANT), request.id))["status"] == "draft"
    path = f"/v1/rig/3d/assets/{request.id}"
    assert (await client.get(path, headers={"X-Rig-Key": PUBLIC_KEY})).status_code == 404
    assert (await client.get(f"/v1/rig/admin/3d/preview/{request.id}", headers={"X-Rig-Key": admin})).status_code == 200
    route = f"/v1/rig/admin/3d/jobs/{request.id}/approve"
    assert (await client.post(route, headers={"X-Rig-Key": admin}, json={"scale": True, "appearance": True})).status_code == 422
    checks = {"scale": True, "appearance": True, "attachment_points": True}
    assert (await client.post(route, headers={"X-Rig-Key": PUBLIC_KEY}, json=checks)).status_code == 403
    assert (await client.post(route, headers={"X-Rig-Key": admin}, json=checks)).status_code == 200
    assert (await client.post(route, headers={"X-Rig-Key": admin}, json=checks)).status_code == 409
    result = await client.get(path, headers={"X-Rig-Key": PUBLIC_KEY})
    assert result.status_code == 200 and result.content[:4] == b"glTF"
    assert int(result.headers["content-length"]) == len(result.content)
    assert result.headers["content-type"] == "model/gltf-binary"
    # Approved bytes never change, so the browser keeps them (no second download).
    assert result.headers["cache-control"] == "private, max-age=31536000, immutable"


@pytest.mark.parametrize("field,value,reason", [
    ("outward_faces", False, "inward"), ("watertight", False, "holes"),
    ("real_size", False, "dimensions"), ("gltf_valid", False, "validation"),
    ("triangles", 100_001, "budget"), ("size_bytes", 5_000_001, "budget"),
    ("dimensions_mm", (1,1,1), "millimetres"),
])
@pytest.mark.asyncio
async def test_failed_automatic_checks_never_enter_review(rig, field, value, reason):
    engine, _, _, _ = rig
    request = job(); await engine.submit(str(TENANT), request)
    original = engine.forge.poll
    async def invalid(request):
        result = await original(request)
        result.report = result.report.model_copy(update={field: value})
        return result
    engine.forge.poll = invalid
    result = await engine.poll(str(TENANT), request.id)
    assert result["status"] == "failed" and reason in result["reason"]
    assert await engine.store.review_queue(TENANT) == []
    with pytest.raises(RigError):
        await engine.approve(str(TENANT), request.id, Review(scale=True, appearance=True, attachment_points=True), "reviewer")


@pytest.mark.asyncio
async def test_assembly_approved_mounts_swap_current_fit_and_single_total(rig):
    engine, pool, client, _ = rig
    await approve_all(engine)
    body = {"product_id": "centre"}
    response = await client.post("/v1/rig/3d/assembly", headers={"X-Rig-Key": PUBLIC_KEY}, json=body)
    assert response.status_code == 200
    assembly = response.json()
    assert assembly["available"] and len(assembly["models"]) == 3
    assert assembly["total"] == {"amount": 150, "currency": "USD", "indicative": True}
    assert {m["mount"]["parent"] for m in assembly["models"][1:]} == {"left", "right"}
    assert "receipt_ids" not in response.text and "cost_cap" not in response.text
    body["choices"] = {"module": "part-tall"}
    swapped = await client.post("/v1/rig/3d/assembly", headers={"X-Rig-Key": PUBLIC_KEY}, json=body)
    assert swapped.status_code == 200 and swapped.json()["total"]["amount"] == 155
    await pool.execute("UPDATE agent_rig.fits SET approved=false WHERE tenant_id=$1 AND part_sku='part-tall'", TENANT)
    assert (await client.post("/v1/rig/3d/assembly", headers={"X-Rig-Key": PUBLIC_KEY}, json=body)).status_code == 422
    # A stale browser cannot quote the revoked assembly either.
    quote = {"assembly": body, "name": "Sample Shopper", "email": "sample@example.test"}
    assert (await client.post("/v1/rig/3d/quote", headers={"X-Rig-Key": PUBLIC_KEY}, json=quote)).status_code == 422
    assert await pool.fetchval("SELECT count(*) FROM agent_rig.quotes WHERE tenant_id=$1", TENANT) == 0


@pytest.mark.asyncio
async def test_missing_model_falls_back_without_any_asset_address(rig):
    engine, _, _, _ = rig
    result = await engine.assembly(str(TENANT), Assembly(product_id="centre"))
    assert result["available"] is False and result["models"] == []


@pytest.mark.asyncio
async def test_all_admin_routes_reject_public_keys_and_foreign_tenants(rig, monkeypatch):
    engine, pool, client, admin = rig
    await approve_all(engine)
    model = await engine.store.approved(TENANT, "centre")
    await engine.store.set_entitlement(WITHOUT_3D, True, None, "USD")
    foreign_admin = secrets.token_urlsafe(32)
    await pool.execute("INSERT INTO agent_rig.keys (tenant_id,key_hash,kind) VALUES ($1,$2,'admin')", WITHOUT_3D, hash_key(foreign_admin))
    assert (await client.get(f"/v1/rig/3d/assets/{model['id']}", headers={"X-Rig-Key": PLAIN_KEY})).status_code == 404
    assert (await client.get(f"/v1/rig/admin/3d/jobs/{model['id']}", headers={"X-Rig-Key": foreign_admin})).status_code == 404
    assert (await client.get("/v1/rig/admin/3d/review", headers={"X-Rig-Key": PUBLIC_KEY})).status_code == 403
    assert (await client.post("/v1/rig/admin/3d/jobs", headers={"X-Rig-Key": foreign_admin}, json=job().model_dump(mode="json"))).status_code == 403
    assert (await client.get("/v1/rig/3d/capabilities", headers={"X-Rig-Key": PUBLIC_KEY, "Origin": "https://unrelated.example"})).status_code == 403
    monkeypatch.setenv("TANK_KEY", secrets.token_urlsafe(32))
    body = {"tenant_id": str(TENANT), "enabled": True}
    for key in (PUBLIC_KEY, admin):
        assert (await client.post("/v1/rig/internal/3d/entitlement", headers={"X-Rig-Key": key}, json=body)).status_code == 401


@pytest.mark.asyncio
async def test_entitlement_revocation_blocks_assets_jobs_and_assembly(rig):
    engine, _, client, _ = rig
    await approve_all(engine)
    model = await engine.store.approved(TENANT, "centre")
    await engine.store.set_entitlement(TENANT, False, None, "USD")
    headers = {"X-Rig-Key": PUBLIC_KEY}
    assert (await client.get("/v1/rig/3d/capabilities", headers=headers)).json()["rig_3d"] is False
    assert (await client.get(f"/v1/rig/3d/assets/{model['id']}", headers=headers)).status_code == 403
    assert (await client.post("/v1/rig/3d/assembly", headers=headers, json={"product_id": "centre"})).status_code == 403


@pytest.mark.asyncio
async def test_remote_reset_is_tenant_scoped_and_quote_is_stored(rig):
    engine, pool, client, admin = rig
    await approve_all(engine)
    kiosk = uuid4()
    path = f"/v1/rig/admin/3d/kiosks/{kiosk}/reset"
    assert (await client.post(path, headers={"X-Rig-Key": PUBLIC_KEY})).status_code == 403
    assert (await client.post(path, headers={"X-Rig-Key": admin})).json() == {"revision": 1}
    assert await engine.store.kiosk(WITHOUT_3D, kiosk) == 0
    body = {"assembly": {"product_id": "centre"}, "name": "Sample Shopper", "email": "sample@example.test"}
    response = await client.post("/v1/rig/3d/quote", headers={"X-Rig-Key": PUBLIC_KEY}, json=body)
    assert response.status_code == 200 and response.json()["request_id"]
    assert await pool.fetchval("SELECT count(*) FROM agent_rig.quotes WHERE tenant_id=$1", TENANT) == 1


@pytest.mark.asyncio
async def test_corrupted_model_cannot_be_approved_or_served(rig):
    engine, _, _, _ = rig
    request = job(); await engine.submit(str(TENANT), request); await engine.poll(str(TENANT), request.id)
    engine.assets.path(TENANT, request.id).write_bytes(b"damaged model")
    with pytest.raises(RigError, match="check report"):
        await engine.approve(str(TENANT), request.id, Review(scale=True, appearance=True, attachment_points=True), "reviewer")


@pytest.mark.asyncio
async def test_forge_relay_contract_and_failure_do_not_leak_upstream(rig):
    from rigbox.three_d.contracts import Anchor
    from rigbox.three_d.forge import wire_job
    request = job(cost_cap_usd=1, anchors={"reviewed": Anchor(position_mm=(0,0,0), quaternion=(0,0,0,1))})
    fixture = (ROOT / "tests/fixtures/rig_three_d/models/centre.glb").read_bytes()
    calls = []
    class Files:
        async def stage(self, value):
            assert value == request
        async def draft(self, value):
            assert value == request
            return fixture
    def handler(call):
        calls.append(call)
        if call.method == "POST":
            return httpx.Response(202, json={"tenant_id": str(TENANT), "job_id": str(request.id), "status": "queued"})
        return httpx.Response(200, json={"tenant_id": str(TENANT), "job_id": str(request.id), "status": "draft",
            "asset_key": f"forge/{TENANT}/{request.id}/drafts/model.glb",
            "report": {"passed": True, "checks": dict.fromkeys(["finite", "watertight", "outward", "manifold", "dimensions", "budget", "gltf_validator"], True),
                       "bytes": len(fixture), "triangles": 12, "dimensions_mm": [160,70,110]},
            "receipts": [{"tenant_id": str(TENANT), "task_id": str(request.id), "ledger_id": str(uuid4()),
                          "stage": stage, "outcome": "delivered"} for stage in ("model_check", "validate", "upload")]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        relay = BrainForge(client, secrets.token_urlsafe(32), Files())
        assert (await relay.submit(request)).id == request.id
        result = await relay.poll(request)
        artifact = await relay.artifact(request)
        assert result.tenant_id == TENANT and check_artifact(artifact, result.report) is None
    sent = json.loads(calls[0].content)
    assert set(sent) == {"tenant_id", "job_id", "home_region", "method", "inputs", "unit_mm", "dimensions_mm", "max_triangles", "max_bytes", "timeout_seconds", "cost_cap_usd"}
    assert sent["cost_cap_usd"] == "1" and sent["inputs"] == [f"photo-{n}.jpg" for n in range(50)] and sent["method"] == "photogrammetry"
    assert calls[1].url.params["tenant_id"] == str(TENANT) and calls[1].url.params["home_region"] == "us-east"
    assert all("x-tank-key" in call.headers and "key" not in call.url.query.decode() for call in calls)
    for source, method in [("ai", "trellis2"), ("scan", "photogrammetry")]:
        value = request.model_copy(update={"source": source})
        assert wire_job(value)["method"] == method
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(503, text="private upstream detail"))) as client:
        with pytest.raises(RigError) as error:
            await BrainForge(client, secrets.token_urlsafe(32), Files()).submit(request)
        assert "private upstream" not in str(error.value)


@pytest.mark.parametrize("source,count", [("ai",1),("ai",4),("scan",50),("scan",70)])
def test_source_modes(source, count):
    suffix = "jpg"
    value = job().model_dump(); value.update(source=source, inputs=[f"{TENANT}/uploads/photo-{n}.{suffix}" for n in range(count)])
    assert Job.model_validate(value).source == source


@pytest.mark.parametrize("change", [
    {"source":"unsupported"}, {"inputs":["https://example.test/model.jpg"]},
    {"inputs":[f"{WITHOUT_3D}/uploads/model.jpg"]}, {"dimensions_mm":[0,1,1]},
    {"dimensions_mm":[float("nan"),1,1]}, {"cost_cap_usd":-1}, {"max_bytes":5_000_001},
    {"inputs":[f"{TENANT}/uploads/../model.jpg"]},
])
def test_reject_unsafe_source_and_budget(change):
    value = job().model_dump(); value.update(change)
    with pytest.raises(ValidationError): Job.model_validate(value)


@pytest.mark.parametrize("suffix", ["step", "stp", "iges", "igs", "stl", "obj", "fbx", "gltf", "glb", "3dm", "dwg"])
def test_photos_only_rejects_cad_and_model_suffixes(suffix):
    """Founder rule: 3D comes from photos only — never accept CAD/mesh upload names."""
    value = job().model_dump()
    value["inputs"] = [f"{TENANT}/uploads/part.{suffix}"]
    with pytest.raises(ValidationError):
        Job.model_validate(value)


def test_fixture_glbs_match_their_report_and_are_compressed():
    root = ROOT / "tests/fixtures/rig_three_d/models"
    for path in root.glob("*.glb"):
        data = path.read_bytes()
        report = Report(**json.loads(path.with_suffix(".json").read_text()), sha256=hashlib.sha256(data).hexdigest(),
                        size_bytes=len(data), receipt_ids=[uuid4()])
        assert check_artifact(data, report) is None


@pytest.mark.asyncio
async def test_unavailable_forge_changes_nothing(rig):
    engine, pool, _, _ = rig
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(503))) as client:
        engine.forge = BrainForge(client, secrets.token_urlsafe(32))
        with pytest.raises(RigError):
            await engine.submit(str(TENANT), job())
    assert await pool.fetchval("SELECT count(*) FROM agent_rig.rig_3d_jobs WHERE tenant_id=$1", TENANT) == 0


@pytest.mark.asyncio
async def test_stand_in_does_not_silently_replace_requested_attachment_points(rig):
    from rigbox.three_d.contracts import Anchor
    engine, pool, _, _ = rig
    request = job(anchors={"different": Anchor(position_mm=(1,2,3), quaternion=(0,0,0,1))})
    with pytest.raises(RigError):
        await engine.submit(str(TENANT), request)
    assert await pool.fetchval("SELECT count(*) FROM agent_rig.rig_3d_jobs WHERE tenant_id=$1", TENANT) == 0


@pytest.mark.asyncio
async def test_unapproved_fit_cannot_gain_mounts_or_enter_assembly(rig):
    engine, pool, _, _ = rig
    await approve_all(engine)
    with pytest.raises(RigError):
        await engine.mount_points(str(TENANT), "part-a", "centre", "unknown-anchor", "attach")
    await pool.execute("UPDATE agent_rig.fits SET approved=false WHERE tenant_id=$1 AND part_sku='part-a'", TENANT)
    with pytest.raises(RigError):
        await engine.mount_points(str(TENANT), "part-a", "centre", "left", "attach")
    result = await engine.assembly(str(TENANT), Assembly(product_id="centre"))
    assert "part-a" not in {model["product_id"] for model in result["models"]}


def test_glb_cannot_cause_external_fetch_even_with_a_matching_checksum():
    import struct
    path = ROOT / "tests/fixtures/rig_three_d/models/centre.glb"
    data = path.read_bytes(); length = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20:20+length]); doc["images"] = [{"uri": "https://invalid.example/texture.png"}]
    encoded = json.dumps(doc).encode(); encoded += b" " * (-len(encoded) % 4)
    tail = data[20+length:]
    modified = struct.pack("<4sIIII", b"glTF", 2, 20+len(encoded)+len(tail), len(encoded), 0x4E4F534A) + encoded + tail
    report = Report(**json.loads(path.with_suffix(".json").read_text()),
                    size_bytes=len(modified), sha256=hashlib.sha256(modified).hexdigest(), receipt_ids=[uuid4()])
    assert check_artifact(modified, report) == "The model contains an external resource"


@pytest.mark.asyncio
@pytest.mark.parametrize('source', ['ai', 'scan'])
async def test_every_live_photo_method_needs_a_positive_budget(source, monkeypatch):
    monkeypatch.setenv('RIG_FORGE_TRELLIS_ENABLED', 'true')
    count = 1 if source == 'ai' else 50
    request = job(source=source, inputs=[f'{TENANT}/uploads/{n}.jpg' for n in range(count)],
                  anchors={'attach': {'position_mm': [0, 0, 0], 'quaternion': [0, 0, 0, 1]}})
    class Files:
        async def stage(self, job):
            pytest.fail('No storage or paid work before budget validation')
    async with httpx.AsyncClient() as client:
        with pytest.raises(RigError, match='positive cost limit'):
            await BrainForge(client, secrets.token_urlsafe(32), Files()).submit(request)


@pytest.mark.asyncio
async def test_few_photo_preparation_is_hidden_and_rejected_until_enabled(rig, monkeypatch):
    engine, _, _, _ = rig
    monkeypatch.delenv('RIG_FORGE_TRELLIS_ENABLED', raising=False)
    assert (await engine.capabilities(TENANT))['photo_sources'] == ['scan']
    request = job(source='ai', inputs=[f'{TENANT}/uploads/one.png'], cost_cap_usd=1,
                  anchors={'attach': {'position_mm': [0, 0, 0], 'quaternion': [0, 0, 0, 1]}})
    async with httpx.AsyncClient() as client:
        with pytest.raises(RigError, match='not available yet'):
            await BrainForge(client, secrets.token_urlsafe(32), object()).submit(request)
    monkeypatch.setenv('RIG_FORGE_TRELLIS_ENABLED', 'true')
    assert (await engine.capabilities(TENANT))['photo_sources'] == ['scan', 'ai']


@pytest.mark.asyncio
async def test_family_mount_write_matches_read_and_stays_scoped(rig):
    engine, pool, client, admin = rig
    await approve_all(engine)
    await pool.execute("UPDATE agent_rig.products SET family='sample-family' WHERE tenant_id=$1 AND sku='centre'", TENANT)
    await pool.execute("UPDATE agent_rig.fits SET fits_sku='', fits_family='sample-family', mount_points='{}' WHERE tenant_id=$1 AND part_sku='part-a'", TENANT)
    for tenant, family, approved in [(TENANT, 'different-family', True), (TENANT, 'pending-family', False),
                                      (WITHOUT_3D, 'sample-family', True)]:
        await pool.execute("INSERT INTO agent_rig.fits (tenant_id,part_sku,fits_family,approved,source) VALUES ($1,'part-a',$2,$3,'sample')", tenant, family, approved)
    response = await client.post('/v1/rig/admin/3d/mounts', headers={'X-Rig-Key': admin}, json={
        'part': 'part-a', 'centre': 'centre', 'centre_anchor': 'left', 'part_anchor': 'attach'})
    assert response.status_code == 200
    rows = await engine.store.mounts(TENANT, 'part-a', 'centre', 'sample-family')
    assert rows[0]['mount_points'] == {'centre': 'left', 'part': 'attach'}
    built = await engine.assembly(str(TENANT), Assembly(product_id='centre'))
    assert built['available'] and 'part-a' in {m['product_id'] for m in built['models']}
    for tenant, family in [(TENANT, 'different-family'), (TENANT, 'pending-family'), (WITHOUT_3D, 'sample-family')]:
        assert json.loads(await pool.fetchval("SELECT mount_points FROM agent_rig.fits WHERE tenant_id=$1 AND part_sku='part-a' AND fits_family=$2", tenant, family)) == {}
    await pool.execute("UPDATE agent_rig.fits SET approved=false WHERE tenant_id=$1 AND part_sku='part-a'", TENANT)
    with pytest.raises(RigError, match='no approved fit'):
        await engine.mount_points(str(TENANT), 'part-a', 'centre', 'left', 'attach')


@pytest.mark.asyncio
async def test_quote_accepts_phone_only_and_rejects_missing_or_invalid_contacts(rig):
    engine, pool, client, _ = rig
    await approve_all(engine)
    base = {'assembly': {'product_id': 'centre'}, 'name': 'Sample Shopper'}
    path, headers = '/v1/rig/3d/quote', {'X-Rig-Key': PUBLIC_KEY}
    for contact in ({}, {'phone': 'letters'}, {'email': 'invalid'}, {'phone': '123'}, {'phone': '1'*16}):
        assert (await client.post(path, headers=headers, json=base | contact)).status_code == 422
    response = await client.post(path, headers=headers, json=base | {'phone': '+1 202 555 0100'})
    assert response.status_code == 200
    row = await pool.fetchrow('SELECT tenant_id, contact FROM agent_rig.quotes WHERE id=$1', response.json()['request_id'])
    assert row['tenant_id'] == TENANT
    assert json.loads(row['contact']) == {'name': 'Sample Shopper', 'phone': '+1 202 555 0100'}


@pytest.mark.asyncio
async def test_wave4_room_entitlement_grant_review_revoke_and_restore(rig, monkeypatch):
    """Existing approval path works without Figma, billing or a GPU service."""
    engine, pool, client, admin = rig
    monkeypatch.delenv('RIG_FORGE_TRELLIS_ENABLED', raising=False)
    room_key = secrets.token_urlsafe(32)
    monkeypatch.setenv('TANK_KEY', room_key)
    tenant = str(TENANT)
    public = {'X-Rig-Key': PUBLIC_KEY}
    internal = '/v1/rig/internal/3d/entitlement'
    room = {'X-Tank-Key': room_key}
    await engine.store.set_entitlement(TENANT, False, None, 'ZAR')
    request = job()
    submit = '/v1/rig/admin/3d/jobs'
    assert (await client.post(submit, headers={'X-Rig-Key': admin}, json=request.model_dump(mode='json'))).status_code == 403
    assert await engine.store.job(tenant, request.id) is None
    body = {'tenant_id': tenant, 'enabled': True, 'currency': 'ZAR'}
    assert (await client.post(internal, headers={'X-Tank-Key': 'wrong'}, json=body)).status_code == 401
    assert (await client.post(internal, headers=room, json=body)).status_code == 200
    capabilities = (await client.get('/v1/rig/3d/capabilities', headers=public)).json()
    assert capabilities['rig_3d'] is True
    assert capabilities['photo_sources'] == ['scan']
    assert (await client.get('/v1/rig/3d/capabilities', headers={'X-Rig-Key': PLAIN_KEY})).json()['rig_3d'] is False
    await approve_all(engine)  # Local stand-in, validated GLBs, all three review checks.
    model = await engine.store.approved(TENANT, 'centre')
    assert model['reviewed_by'] == 'test-reviewer' and model['approved_at']
    assert model['review'] == {'scale': True, 'appearance': True, 'attachment_points': True}
    assembly = '/v1/rig/3d/assembly'
    built = (await client.post(assembly, headers=public, json={'product_id': 'centre'})).json()
    assert built['available'] is True and built['models']
    asset = f"/v1/rig/3d/assets/{model['id']}"
    assert (await client.get(asset, headers=public)).status_code == 200
    assert (await client.post(internal, headers=room, json={**body, 'enabled': False})).status_code == 200
    assert (await client.get(asset, headers=public)).status_code == 403
    assert (await client.post(assembly, headers=public, json={'product_id': 'centre'})).status_code == 403
    assert (await client.post(internal, headers=room, json=body)).status_code == 200
    restored = await engine.store.approved(TENANT, 'centre')
    assert restored['id'] == model['id'] and restored['approved_at'] == model['approved_at']
    assert (await client.get(asset, headers=public)).status_code == 200


@pytest.mark.asyncio
async def test_kiosk_quote_requires_current_displayed_notice_and_records_receipt(rig):
    engine, pool, client, _ = rig
    await approve_all(engine)
    await engine.catalogue.store.put_retailer(str(TENANT), 'fixture-store', None, None,
        quote_notice={'text': 'Fixture privacy notice', 'url': 'https://example.test/privacy'})
    headers = {'X-Rig-Key': PUBLIC_KEY}
    configured = (await client.get('/v1/rig/privacy-notice', headers=headers)).json()['notice']
    body = {'assembly': {'product_id': 'centre'}, 'name': 'Fixture Shopper', 'phone': '+12025550123'}
    assert (await client.post('/v1/rig/3d/quote', headers=headers, json=body)).status_code == 409
    assert await pool.fetchval('SELECT count(*) FROM agent_rig.quotes WHERE tenant_id=$1', TENANT) == 0
    body['notice_version'] = configured['version']
    response = await client.post('/v1/rig/3d/quote', headers=headers, json=body)
    assert response.status_code == 200
    payload = await pool.fetchval('SELECT payload FROM agent_rig.quotes WHERE id=$1', response.json()['request_id'])
    saved = json.loads(payload) if isinstance(payload, str) else payload
    assert saved['notice_receipt']['version'] == configured['version']
    assert saved['notice_receipt']['submitted_at']
    await engine.catalogue.store.put_retailer(str(TENANT), 'fixture-store', None, None,
        quote_notice={'text': 'Changed fixture notice', 'url': 'https://example.test/privacy'})
    assert (await client.post('/v1/rig/3d/quote', headers=headers, json=body)).status_code == 409


@pytest.mark.asyncio
async def test_store_finishes_reach_the_shopper_view_and_only_admins_change_them(rig):
    engine, pool, client, admin = rig
    await approve_all(engine)
    finishes = {"product_id": "centre", "finishes": [
        {"id": "od-green", "name": "OD Green", "color": "#4b5320", "metalness": 0.1, "roughness": 0.6, "materials": []},
        {"id": "black", "name": "Graphite Black", "color": "#1c1c1c", "metalness": 0.2, "roughness": 0.5, "materials": ["slide"]}]}
    assert (await client.put("/v1/rig/admin/3d/finishes", headers={"X-Rig-Key": PUBLIC_KEY}, json=finishes)).status_code == 403
    saved = await client.put("/v1/rig/admin/3d/finishes", headers={"X-Rig-Key": admin}, json=finishes)
    assert saved.status_code == 200 and saved.json()["finishes"] == 2
    shown = (await client.post("/v1/rig/3d/assembly", headers={"X-Rig-Key": PUBLIC_KEY}, json={"product_id": "centre"})).json()
    assert [f["id"] for f in shown["finishes"]] == ["od-green", "black"]
    read = await client.get("/v1/rig/admin/3d/finishes/centre", headers={"X-Rig-Key": admin})
    assert read.status_code == 200 and read.json()["finishes"][1]["materials"] == ["slide"]
    for bad in ({**finishes["finishes"][0], "color": "green"}, {**finishes["finishes"][0], "metalness": 2},
                {**finishes["finishes"][0], "name": "OD\tGreen"}):
        body = {"product_id": "centre", "finishes": [bad]}
        assert (await client.put("/v1/rig/admin/3d/finishes", headers={"X-Rig-Key": admin}, json=body)).status_code == 422
    duplicate = {"product_id": "centre", "finishes": [finishes["finishes"][0]] * 2}
    assert (await client.put("/v1/rig/admin/3d/finishes", headers={"X-Rig-Key": admin}, json=duplicate)).status_code == 422
    # Clearing finishes removes the choice; the shop keeps its original look.
    await client.put("/v1/rig/admin/3d/finishes", headers={"X-Rig-Key": admin}, json={"product_id": "centre", "finishes": []})
    shown = (await client.post("/v1/rig/3d/assembly", headers={"X-Rig-Key": PUBLIC_KEY}, json={"product_id": "centre"})).json()
    assert shown["finishes"] == []


@pytest.mark.asyncio
async def test_studio_media_are_kept_with_the_model_and_admin_only(rig, monkeypatch):
    from rigbox.three_d.contracts import STUDIO_FILES
    engine, pool, client, admin = rig
    media = {name: (b"\x89PNG\r\n\x1a\n" if name.endswith(".png") else b"\xff\xd8\xff" if name.endswith(".jpg") else b"\0\0\0\x18ftypmp42") + name.encode()
             for name in STUDIO_FILES}
    original = type(engine.forge).poll
    async def poll_with_studio(self, value):
        result = await original(self, value)
        result.report.studio = [*STUDIO_FILES[:2], "turntable.mp4"]
        return result
    async def studio(value, name):
        if name == "front.jpg":
            raise RigError("storage", "missing", 503)  # A lost file is dropped, never fatal.
        return media[name]
    monkeypatch.setattr(type(engine.forge), "poll", poll_with_studio)
    monkeypatch.setattr(engine.forge, "studio", studio, raising=False)
    request = job()
    await engine.submit(str(TENANT), request)
    assert (await engine.poll(str(TENANT), request.id))["status"] == "draft"
    row = await engine.store.job(TENANT, request.id)
    assert row["report"]["studio"] == ["front.png", "turntable.mp4"]
    got = await client.get(f"/v1/rig/admin/3d/studio/{request.id}/front.png", headers={"X-Rig-Key": admin})
    assert got.status_code == 200 and got.content == media["front.png"] and got.headers["content-type"] == "image/png"
    assert got.headers["cache-control"] == "private, no-store"
    video = await client.get(f"/v1/rig/admin/3d/studio/{request.id}/turntable.mp4", headers={"X-Rig-Key": admin})
    assert video.status_code == 200 and video.headers["content-type"] == "video/mp4"
    assert (await client.get(f"/v1/rig/admin/3d/studio/{request.id}/front.jpg", headers={"X-Rig-Key": admin})).status_code == 404
    assert (await client.get(f"/v1/rig/admin/3d/studio/{request.id}/report.json", headers={"X-Rig-Key": admin})).status_code == 404
    assert (await client.get(f"/v1/rig/admin/3d/studio/{request.id}/front.png", headers={"X-Rig-Key": PUBLIC_KEY})).status_code == 403


def test_reports_without_studio_media_still_validate():
    from rigbox.three_d.contracts import Report
    base = json.loads((ROOT / "tests/fixtures/rig_three_d/models/centre.json").read_text())
    value = Report(**base, sha256="0" * 64, size_bytes=10, receipt_ids=[uuid4()])
    assert value.studio == []
    with pytest.raises(ValueError):
        Report(**base, sha256="0" * 64, size_bytes=10, receipt_ids=[uuid4()], studio=["../secret.png"])


@pytest.mark.asyncio
async def test_capture_photo_upload_needs_room_key_admin_and_real_images(rig, monkeypatch):
    engine, pool, client, _ = rig
    saved = {}
    async def upload(tenant, name, data):
        from rigbox.three_d.assets import ForgeFiles
        probe = object.__new__(ForgeFiles)
        probe.region = "us-east"
        async def put(t, category, n, d):
            saved[(t, category, n)] = d
        probe.put = put
        return await ForgeFiles.upload_photo(probe, tenant, name, data)
    class Assets:
        pass
    engine.assets = Assets()
    async def wrapped(tenant, name, data):
        from chassis.storage import StorageError
        try:
            return await upload(tenant, name, data)
        except StorageError as exc:
            raise RigError("uploads", str(exc), 422) from None
    engine.assets.upload = wrapped
    room = secrets.token_urlsafe(32)
    monkeypatch.setenv("TANK_KEY", room)
    headers = {"X-Tank-Key": room}
    query = f"?tenant_id={TENANT}&actor=reviewer-fixture"
    photo = b"\xff\xd8\xff\xe0" + b"0" * 2048
    base = "/v1/rig/internal/3d/workspace/upload/"
    url = base + "ring1-01.jpg" + query
    assert (await client.post(url, headers={"X-Tank-Key": "wrong"}, content=photo)).status_code == 401
    assert (await client.post(base + "ring1-01.jpg?tenant_id=" + str(TENANT), headers=headers, content=photo)).status_code == 403
    assert (await client.post(url, headers=headers, content=b"<svg/>")).status_code == 422
    assert (await client.post(base + "ring1-01.png" + query, headers=headers, content=photo)).status_code == 422
    assert (await client.post(base + "..jpg" + query, headers=headers, content=photo)).status_code in {404, 422}
    ok = await client.post(url, headers=headers, content=photo)
    assert ok.status_code == 200 and saved[(str(TENANT), "uploads", "ring1-01.jpg")] == photo
    other = base + f"ring1-01.jpg?tenant_id={WITHOUT_3D}&actor=reviewer-fixture"
    assert (await client.post(other, headers=headers, content=photo)).status_code == 403


@pytest.mark.asyncio
async def test_approved_models_are_published_to_the_cloud_cache_by_digest(rig):
    engine, _, client, _ = rig
    engine.model_base = "https://app.tervory.test/rig-models"
    await approve_all(engine)
    shown = (await client.post("/v1/rig/3d/assembly", headers={"X-Rig-Key": PUBLIC_KEY},
                               json={"product_id": "centre"})).json()
    assert shown["available"] and len(shown["models"]) == 3
    for model in shown["models"]:
        assert model["url"] == f"https://app.tervory.test/rig-models/{model['sha256']}.glb"
        published = engine.assets.root / "published/rig-3d/models" / f"{model['sha256']}.glb"
        assert hashlib.sha256(published.read_bytes()).hexdigest() == model["sha256"]
    # A swap keeps the base rifle's address, so only the changed part is fetched.
    swapped = (await client.post("/v1/rig/3d/assembly", headers={"X-Rig-Key": PUBLIC_KEY},
                                 json={"product_id": "centre", "choices": {"module": "part-tall"}})).json()
    assert swapped["models"][0]["url"] == shown["models"][0]["url"]
    assert {m["url"] for m in swapped["models"]} != {m["url"] for m in shown["models"]}


@pytest.mark.asyncio
async def test_failed_cloud_copy_keeps_rigs_own_route(rig, monkeypatch):
    engine, _, client, _ = rig
    engine.model_base = "https://app.tervory.test/rig-models"
    async def broken(*_):
        raise OSError("storage outage")
    monkeypatch.setattr(engine.assets, "publish", broken)
    await approve_all(engine)
    shown = (await client.post("/v1/rig/3d/assembly", headers={"X-Rig-Key": PUBLIC_KEY},
                               json={"product_id": "centre"})).json()
    assert shown["available"]
    assert all(m["url"] == f"/v1/rig/3d/assets/{m['id']}" for m in shown["models"])


def test_model_base_accepts_only_plain_https():
    from rigbox.three_d.engine import model_base
    assert model_base({}) == ""
    assert model_base({"RIG_3D_MODEL_BASE": "https://app.tervory.com/rig-models/"}) == "https://app.tervory.com/rig-models"
    for bad in ("http://app.tervory.com/rig-models", "https://user:pw@app.tervory.com/x",
                "https://app.tervory.com/x?y=1", "https://app.tervory.com/a b"):
        with pytest.raises(ValueError):
            model_base({"RIG_3D_MODEL_BASE": bad})


@pytest.mark.asyncio
async def test_chained_part_mounts_on_its_parent_part_in_3d(rig):
    engine, pool, client, _ = rig
    # The end module now fits onto the side module, not onto the centre.
    await pool.execute("UPDATE agent_rig.fits SET fits_sku='part-a' WHERE tenant_id=$1 AND part_sku='part-b'", TENANT)
    await pool.execute("UPDATE agent_rig.fits SET approved=false WHERE tenant_id=$1 AND part_sku='part-tall'", TENANT)
    for product in ("centre", "part-a", "part-b"):
        request = job(product)
        await engine.submit(str(TENANT), request)
        await engine.poll(str(TENANT), request.id)
        await engine.approve(str(TENANT), request.id, Review(scale=True, appearance=True, attachment_points=True), "test-reviewer")
    await engine.mount_points(str(TENANT), "part-a", "centre", "left", "attach")
    await engine.mount_points(str(TENANT), "part-b", "part-a", "attach", "attach")
    shown = (await client.post("/v1/rig/3d/assembly", headers={"X-Rig-Key": PUBLIC_KEY},
                               json={"product_id": "centre"})).json()
    assert shown["available"] and [m["role"] for m in shown["models"]] == ["centre", "module", "end"]
    end = shown["models"][2]
    assert end["mount"]["on"] == "module" and end["mount"]["parent"] == "attach"
    assert "on" not in shown["models"][1]["mount"]
    assert shown["total"]["amount"] == 150


@pytest.mark.asyncio
async def test_approved_model_info_points_are_scoped_and_conflict_checked(rig, monkeypatch):
    engine, pool, client, _ = rig
    room_key = secrets.token_urlsafe(32)
    monkeypatch.setenv("TANK_KEY", room_key)
    headers = {"X-Tank-Key": room_key}
    request = job("part-a")
    await pool.execute("UPDATE agent_rig.products SET name=$2 WHERE tenant_id=$1 AND sku='part-a'",
                       TENANT, "Birdwatching spotting scope")
    await engine.submit(str(TENANT), request)
    await engine.poll(str(TENANT), request.id)
    point = {"position_mm": [0, 1, 20], "title": "Eyecup", "text": "Fold down for use with glasses."}
    update = {"id": str(request.id), "previous_info_points": [], "info_points": [point]}
    root = "/v1/rig/internal/3d/workspace/"

    async def call(operation, payload, tenant=TENANT):
        return await client.post(root + operation, headers=headers,
                                 json={"tenant_id": str(tenant), "actor": "reviewer", "payload": payload})

    assert (await call("set-info-points", update)).status_code == 409
    await engine.approve(str(TENANT), request.id, Review(scale=True, appearance=True, attachment_points=True), "reviewer")
    await engine.store.set_entitlement(WITHOUT_3D, True, None, "USD")
    assert (await call("set-info-points", update, WITHOUT_3D)).status_code == 409
    assert (await call("set-info-points", update)).status_code == 200
    assert (await call("set-info-points", update)).status_code == 200
    assert (await call("set-info-points", {**update, "info_points": []})).status_code == 409
    assert (await call("set-info-points", {**update, "info_points": [{**point, "title": " "}]})).status_code == 422
    dashboard = (await call("dashboard", {})).json()
    assert dashboard["jobs"][0]["info_points"] == [point]
    view = await engine.assembly(str(TENANT), Assembly(product_id="part-a"))
    assert view["models"][0]["info_points"] == [point]
    assert (await call("set-info-points", {**update, "previous_info_points": [point], "info_points": []})).status_code == 200


@pytest.mark.asyncio
async def test_studio_point_identity_version_drift_and_recovery(rig, monkeypatch):
    engine, pool, client, _ = rig
    monkeypatch.setenv("TANK_KEY", "local-studio-fixture-room")
    request = job("part-a")
    await pool.execute("UPDATE agent_rig.products SET name='Studio LED panel' WHERE tenant_id=$1 AND sku='part-a'", TENANT)
    await engine.submit(str(TENANT), request)
    await engine.poll(str(TENANT), request.id)
    await engine.approve(str(TENANT), request.id, Review(scale=True, appearance=True, attachment_points=True), "reviewer")
    sha = (await engine.store.job(TENANT, request.id))["report"]["sha256"]
    point = {"id": str(uuid4()), "position_mm": [0, 1, 20], "title": "Diffuser", "text": "Slide out to clean the panel."}
    payload = {"id": str(request.id), "model_sha256": sha, "previous_info_points": [], "info_points": [point]}

    async def call(operation, data, tenant=TENANT):
        return await client.post("/v1/rig/internal/3d/workspace/" + operation,
                                 headers={"X-Tank-Key": "local-studio-fixture-room"},
                                 json={"tenant_id": str(tenant), "actor": "reviewer", "payload": data})

    assert (await call("set-info-points", {**payload, "model_sha256": "0" * 64})).status_code == 409
    assert (await call("set-info-points", {**payload, "info_points": [point, point]})).status_code == 422
    assert (await call("set-info-points", payload)).status_code == 200
    assert (await call("set-info-points", payload)).status_code == 200  # uncertain retry
    moved = {**point, "position_mm": [10, 2, 3], "text": "Remove gently before cleaning."}
    assert (await call("set-info-points", {**payload, "previous_info_points": [point], "info_points": [moved]})).status_code == 200
    assert (await call("set-info-points", payload)).status_code == 409  # stale editor
    await engine.store.set_entitlement(WITHOUT_3D, True, None, "USD")
    assert (await call("set-info-points", payload, WITHOUT_3D)).status_code == 409
    assert (await call("preview", {"id": str(request.id)}, WITHOUT_3D)).status_code == 404
    assert (await call("dashboard", {}, WITHOUT_3D)).json()["jobs"] == []
    # Delete and recover the same identity. Nothing is overwritten in the approved model.
    assert (await call("set-info-points", {**payload, "previous_info_points": [moved], "info_points": []})).status_code == 200
    assert (await call("set-info-points", {**payload, "info_points": [moved]})).status_code == 200
    view = await engine.assembly(str(TENANT), Assembly(product_id="part-a"))
    assert view["models"][0]["id"] == str(request.id)
    assert view["models"][0]["info_points"] == [moved]
    # A newly approved immutable job never inherits the preceding model's coordinates.
    replacement = job("part-a")
    await engine.submit(str(TENANT), replacement)
    await engine.poll(str(TENANT), replacement.id)
    await engine.approve(str(TENANT), replacement.id, Review(scale=True, appearance=True, attachment_points=True), "reviewer")
    view = await engine.assembly(str(TENANT), Assembly(product_id="part-a"))
    assert view["models"][0]["id"] == str(replacement.id)
    assert view["models"][0]["info_points"] == []
    assert (await engine.store.job(TENANT, request.id))["info_points"] == [moved]
