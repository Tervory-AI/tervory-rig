"""Exercise shipped chassis clients with offline HTTP edges, not client stubs."""
import json
import os
from pathlib import Path
from uuid import UUID, uuid5

import httpx
import pytest

from chassis import memory, tank, task_contract, user_assertion

TENANT = "11111111-1111-4111-8111-111111111111"
RUN = "22222222-2222-4222-8222-222222222222"
KEY = "placeholder-offline-room-key"
ACTOR = user_assertion.SignedUser(TENANT, "placeholder-user", "member")


def test_clients_and_lazy_dependencies_come_from_this_assembly():
    # In the check's assembled tree the chassis is beside the tests; run in place, it is Tank's
    # source as supplied at run time (TANK_SOURCE_DIR). This repo holds no copy.
    root = Path(__file__).resolve().parents[1]
    if not (root / "agents/_chassis").is_dir():
        root = Path(os.environ["TANK_SOURCE_DIR"])
    chassis = root / "agents/_chassis/chassis"
    for module in (memory, tank, task_contract, user_assertion):
        assert Path(module.__file__).resolve().parent == chassis.resolve()


async def verify(request, product):
    async def consume(tenant, nonce, expires):
        assert tenant == TENANT and nonce and expires > 0
        return True
    return await user_assertion.verify_assertion(
        request.headers[user_assertion.HEADER], key=KEY, product=product,
        tenant_id=TENANT, method=request.method,
        target=request.url.raw_path.decode("ascii"), body=request.content,
        consume_nonce=consume,
    )


@pytest.mark.asyncio
async def test_rig_memory_signs_exact_personal_body_and_query():
    requests = []

    async def respond(request):
        requests.append(request)
        assert await verify(request, "hermes") == ACTOR
        assert request.headers["X-Tervory-Tenant"] == TENANT
        assert request.headers["X-Tervory-User"] == ACTOR.user_id
        if request.method == "POST":
            body = json.loads(request.content)
            assert body["user_id"] == body["meta"]["user_id"] == ACTOR.user_id
            return httpx.Response(200, json={"id": RUN})
        assert request.url.params["tenant_id"] == TENANT
        assert request.url.params["user_id"] == ACTOR.user_id
        return httpx.Response(200, json={"memories": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        client = memory.MemoryClient("https://hermes.invalid", KEY, "rig", http,
                                     user_id=ACTOR.user_id)
        assert await client.remember(TENANT, "placeholder", "note", "offline") == {"id": RUN}
        assert await client.records(TENANT) == []
        await client.forget(RUN, TENANT)
    assert [request.method for request in requests] == ["POST", "GET", "DELETE"]
    assert len({request.headers[user_assertion.HEADER] for request in requests}) == 3


def receipt():
    return {"tenant_id": TENANT, "room": "tiger", "task_type": "agent.tiger.think",
            "task_id": str(uuid5(UUID(TENANT), ACTOR.user_id + ":" + RUN)),
            "ledger_id": RUN, "tokens_in": 7, "tokens_out": 3, "cost_usd": 0.0001}


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["tasks", "delegate"])
async def test_typed_client_uses_signed_scope_region_and_actual_receipt(monkeypatch, operation):
    # This immutable pin authorizes Tiger; Rig authorization landed later in Tank #795.
    monkeypatch.setenv("TANK_REGION", "za")
    requests = []

    async def respond(request):
        requests.append(request)
        assert request.url.path == "/v1/agents/tiger/" + operation
        assert await verify(request, "tiger") == ACTOR
        assert request.headers["X-Home-Region"] == "za"
        body = json.loads(request.content)
        assert (body["tenant_id"], body["user_id"], body["run_id"]) == (TENANT, ACTOR.user_id, RUN)
        assert request.extensions["timeout"]["read"] == 70
        return httpx.Response(200, json={"receipt": receipt(), "result": "placeholder"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        client = tank.TankClient("https://tank.invalid", KEY, "tiger", http)
        if operation == "tasks":
            result = await client.room_task(ACTOR, RUN, [{"role": "user", "content": "placeholder"}])
        else:
            result = await client.delegate_task(ACTOR, RUN, "placeholder", {}, [])
    assert result["receipt"] == receipt()
    assert len(requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value", [
    ("tenant_id", RUN), ("task_id", TENANT), ("room", "rig"),
    ("task_type", "agent.rig.think"), ("ledger_id", "invalid"),
    ("tokens_in", -1), ("tokens_out", True), ("cost_usd", -1),
])
async def test_typed_client_rejects_wrong_scope_and_invalid_accounting(field, value):
    async def respond(request):
        return httpx.Response(200, json={"receipt": {**receipt(), field: value}})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        client = tank.TankClient("https://tank.invalid", KEY, "tiger", http)
        with pytest.raises(ValueError, match="Invalid Tank task receipt"):
            await client.room_task(ACTOR, RUN, [])


@pytest.mark.asyncio
async def test_typed_client_does_not_forward_signed_credentials_on_redirect():
    requests = []
    async def respond(request):
        requests.append(request)
        return httpx.Response(307, headers={"Location": "https://foreign.invalid"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond), follow_redirects=True) as http:
        client = tank.TankClient("https://tank.invalid", KEY, "tiger", http)
        with pytest.raises(httpx.HTTPStatusError):
            await client.room_task(ACTOR, RUN, [])
    assert len(requests) == 1
