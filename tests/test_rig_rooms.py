"""Offline store rooms: the room template and its tenant binding."""
from pathlib import Path

import pytest
import yaml

import sys  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agents" / "rig"))  # rigbox, as CI runs with PYTHONPATH=tank
from rigbox.rooms import api_base, require_owner
from rigbox.service import RigError

A = '11111111-1111-4111-8111-111111111111'
B = '22222222-2222-4222-8222-222222222222'
ROOT = Path(__file__).resolve().parents[1]


def test_room_template_binding_and_no_privileged_or_shared_data(monkeypatch):
    compose = yaml.safe_load((ROOT / 'agents/rig/docker-compose.room.yml').read_text())
    assert set(compose['services']) == {'room', 'database'}
    assert compose['networks']['private']['internal'] is True
    assert compose['services']['database']['networks'] == ['private']
    for service in compose['services'].values():
        assert not service.get('privileged') and not service.get('ports')
        assert '/var/run/docker.sock' not in str(service)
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
