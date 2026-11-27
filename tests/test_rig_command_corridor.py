"""Rig's quote through Tank's Command Confirm corridor (moved from Tank's tests/test_command.py).

The fixtures are Tank's own, from its source-verified vendored tests/test_command.py.
"""
from fastapi import HTTPException
import pytest

import command
from test_command import TENANT
from test_command import api as api
from test_command import command_pool as command_pool
from test_command import runtime as runtime


@pytest.mark.asyncio
async def test_rig_confirmation_other_tenant_quote_is_404(api, runtime, monkeypatch, tmp_path):
    import access
    from test_rig_optional_auto_order import auto_shop
    from test_rig_locate_checkout import TENANT as RIG_TENANT
    from rigbox.service import RigError
    client, pool = api
    client.headers.update({"x-tervory-user": "placeholder-admin", "x-tervory-role": "org:admin"})
    runtime.pool = lambda: pool
    client._transport.app.include_router(access.router)
    store, service, _, _, body = await auto_shop(monkeypatch, tmp_path)
    accepted = await service.locate_accept(RIG_TENANT, body)
    async def room(actor, operation, data):
        assert actor.tenant_id == TENANT and str(TENANT) != str(RIG_TENANT)
        try:
            return await service.confirm_store_payment(str(actor.tenant_id), data['quote_id'])
        except RigError as error:
            raise HTTPException(error.status, 'placeholder unavailable') from None
    monkeypatch.setattr(access, 'rig_request', room)
    statuses = []
    async def dispatch(action, actor):
        method, path, _, body = command.adapter_request(action, actor)
        response = await client.request(method, path, json=body)
        statuses.append(response.status_code)
        return response.status_code, response.json()
    monkeypatch.setattr(command, 'dispatch_action', dispatch)
    thread = (await client.post('/v1/command/threads', json={})).json()['thread_id']
    card = (await client.post(f'/v1/command/threads/{thread}/actions', json={
        'tool': 'rig.quote.confirm_payment', 'arguments': {'quote_id': accepted['request_id']}})).json()
    result = await client.post(f"/v1/command/cards/{card['card_id']}", json={'action': 'confirm'})
    assert result.json()['status'] == 'failed'
    assert statuses == [404]
    assert not store.locate_orders
    # The confirmed corridor preserves the room's 404 and writes no success receipt.
    assert await pool.fetchval("SELECT count(*) FROM tank.ledger WHERE task_type='rig.quote.confirm_payment'") == 0

