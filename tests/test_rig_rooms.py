"""Offline store rooms: real lifecycle profile, signed API and production data paths."""
import hashlib
import hmac
import json
import time
from pathlib import Path

import httpx
import pytest
import yaml

from agents.ghost import enforce_lifecycle
from agents.ghost.enforce_api import create_app
from agents.ghost.rig_lifecycle import FIXTURE_ROOT, RigComposeBackend
import sys  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agents" / "rig"))  # rigbox, as CI runs with PYTHONPATH=tank
from rigbox.rooms import api_base, require_owner
from rigbox.service import RigError

A = '11111111-1111-4111-8111-111111111111'
B = '22222222-2222-4222-8222-222222222222'
ROOT = Path(__file__).resolve().parents[1]
KEY = 'fixture-lifecycle-key'


def signed(path, body, *, key=KEY, timestamp=None):
    timestamp = str(int(time.time()) if timestamp is None else timestamp)
    message = f'{timestamp}\nPOST\n{path}\n'.encode() + body
    return {'X-Lifecycle-Timestamp': timestamp, 'X-Lifecycle-Signature': hmac.new(key.encode(), message, hashlib.sha256).hexdigest(),
            'Content-Type': 'application/json'}


def test_profile_reuses_lifecycle_and_preserves_other_room(tmp_path):
    assert issubclass(RigComposeBackend, enforce_lifecycle.FixtureComposeBackend)
    rooms = RigComposeBackend(tmp_path)
    first, second = (rooms.operate("create", tenant)["receipt"] for tenant in (A, B))
    assert first["outcome"] == second["outcome"] == "created"
    assert first["uuid"] != second["uuid"]
    assert first["api_base"] == "https://rig.tervory.com/v1/rig/rooms/" + A
    for field in ("storage_prefix", "volume", "database_volume", "network"):
        assert first[field] != second[field]
    for tenant, receipt in ((A, first), (B, second)):
        folder = tmp_path / receipt["project"]
        record, = rooms.list(tenant)
        assert record["uuid"] == receipt["uuid"] and record["status"] == "undeployed"
        assert f"RIG_ROOM_TENANT={tenant}" in (folder / ".env").read_text().splitlines()
        assert (folder / "docker-compose.yml").read_bytes() == (ROOT / "agents/rig/docker-compose.room.yml").read_bytes()
        assert "RIG_ROOM_DB_PASSWORD" in receipt["founder_fills"]
        assert receipt["secret_value_present"] is False
    assert KEY not in json.dumps([first, second])
    # Lifecycle owns the project definition. Room volumes live outside it.
    volumes = tmp_path / "volumes"
    volumes.mkdir()
    for name in (first["volume"], first["database_volume"]):
        (volumes / name).write_text("retained fixture data")
    assert rooms.operate("destroy", A)["receipt"]["outcome"] == "destroyed"
    for name in (first["volume"], first["database_volume"]):
        assert (volumes / name).read_text() == "retained fixture data"
    assert rooms.list(A) == [] and rooms.list(B)[0]["uuid"] == second["uuid"]
    assert rooms.operate("destroy", A)["receipt"]["outcome"] == "absent"
    marker = tmp_path / second["project"] / "rig-room.json"
    marker.write_text(json.dumps({**json.loads(marker.read_text()), "product": "foreign"}))
    with pytest.raises(ValueError):
        rooms.operate("destroy", B)
    assert marker.exists()


@pytest.mark.asyncio
async def test_signed_room_requests_reject_other_keys_replays_and_changed_bodies(monkeypatch, tmp_path):
    monkeypatch.setenv(FIXTURE_ROOT, str(tmp_path))
    monkeypatch.setenv("RIG_LIFECYCLE_KEY", KEY)
    monkeypatch.setenv("AUTUMBRA_LIFECYCLE_KEY", "fixture-autumbra-key")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app()), base_url="http://fixture") as client:
        path = "/rig/rooms/create"
        body = json.dumps({"tenant_id": A}).encode()
        for headers, content in [({}, body), (signed(path, body, key="fixture-autumbra-key"), body),
                                 (signed(path, body, timestamp=0), body),
                                 (signed(path, body), json.dumps({"tenant_id": B}).encode())]:
            assert (await client.post(path, content=content, headers=headers)).status_code == 401
        assert not list(tmp_path.iterdir())
        headers = signed(path, body)
        response = await client.post(path, content=body, headers=headers)
        assert response.status_code == 200 and response.json()["receipt"]["outcome"] == "created"
        assert (await client.post(path, content=body, headers=headers)).status_code == 422
        assert [p.name for p in tmp_path.iterdir() if p.is_dir()] == ["rig-room-" + A]
        # A replay must also fail after the original project no longer exists.
        destroy = "/rig/rooms/destroy"
        assert (await client.post(destroy, content=body, headers=signed(destroy, body))).status_code == 200
        assert (await client.post(path, content=body, headers=headers)).status_code == 422
        assert RigComposeBackend(tmp_path).list(A) == []
        monkeypatch.delenv(FIXTURE_ROOT)
        path = "/rig/rooms/list"
        assert (await client.post(path, content=body, headers=signed(path, body))).status_code == 503


def test_unknown_mutation_is_not_retried(tmp_path, monkeypatch):
    attempts = []
    create = enforce_lifecycle.FixtureComposeBackend.create
    def interrupted(backend, plan):
        attempts.append(plan["project"])
        create(backend, plan)
        raise OSError("acknowledgement unavailable")
    monkeypatch.setattr(enforce_lifecycle.FixtureComposeBackend, "create", interrupted)
    result = RigComposeBackend(tmp_path).operate("create", A)["receipt"]
    assert result["outcome"] == "unknown"
    assert attempts == ["rig-room-" + A]
    assert (tmp_path / attempts[0]).is_dir()


def test_room_template_binding_and_no_privileged_or_shared_data(monkeypatch):
    compose = yaml.safe_load((ROOT / 'agents/rig/docker-compose.room.yml').read_text())
    assert set(compose['services']) == {'room', 'database'}
    assert compose['networks']['private']['internal'] is True
    assert compose['services']['database']['networks'] == ['private']
    for service in compose['services'].values():
        assert not service.get('privileged') and not service.get('ports')
        assert '/var/run/docker.sock' not in str(service)
    control = yaml.safe_load((ROOT / 'agents/ghost/docker-compose.yml').read_text())
    for name in ('RIG_LIFECYCLE_KEY', 'RIG_COOLIFY_URL', 'RIG_COOLIFY_TOKEN', 'RIG_COOLIFY_PROJECT_UUID',
                 'RIG_COOLIFY_SERVER_UUID', 'RIG_COOLIFY_ENVIRONMENT', 'RIG_COOLIFY_GITHUB_APP_UUID'):
        assert name in control['services']['enforce-lifecycle']['environment']
        assert name not in control['services']['agent-ghost']['environment']
    monkeypatch.setenv('RIG_ROOM_TENANT', A)
    assert api_base() == 'https://rig.tervory.com/v1/rig/rooms/' + A
    require_owner(A)
    with pytest.raises(RigError) as denied:
        require_owner(B)
    assert denied.value.status == 403
    from rigbox.quotes.keys import embed_snippet
    assert 'api-base="' + api_base() + '"' in embed_snippet('rk_pub_fixture')
    monkeypatch.delenv('RIG_ROOM_TENANT')
    assert 'api-base="https://rig.tervory.com"' in embed_snippet('rk_pub_fixture')


@pytest.mark.asyncio
async def test_room_database_binding_is_idempotent_and_cannot_rebind(monkeypatch):
    import asyncpg
    from uuid import UUID, uuid4
    from test_rig_postgres import _admin_url, _create_database, _database_url, _drop_database
    from rigbox.store import PgStore
    from rigbox.rooms import bind_database
    admin = _admin_url()
    name = 'rig_room_' + uuid4().hex[:12]
    await _create_database(admin, name)
    try:
        pool = await asyncpg.create_pool(_database_url(admin, name), min_size=1, max_size=3)
        try:
            await PgStore(pool).apply_schema()
            monkeypatch.setenv('RIG_ROOM_TENANT', A)
            await bind_database(pool)
            await bind_database(pool)
            async with pool.acquire() as conn:
                await conn.execute("INSERT INTO agent_rig.retailers(tenant_id,name,slug) VALUES($1,$2,'fixture')", UUID(A), 'Store A')
                with pytest.raises(asyncpg.CheckViolationError):
                    await conn.execute("INSERT INTO agent_rig.retailers(tenant_id,name,slug) VALUES($1,$2,'fixture')", UUID(B), 'Store B')
                assert await conn.fetchval('SELECT count(*) FROM agent_rig.retailers WHERE tenant_id=$1', UUID(B)) == 0
            monkeypatch.setenv('RIG_ROOM_TENANT', B)
            with pytest.raises(RuntimeError, match='belongs to another store'):
                await bind_database(pool)
        finally:
            await pool.close()
    finally:
        await _drop_database(admin, name)
