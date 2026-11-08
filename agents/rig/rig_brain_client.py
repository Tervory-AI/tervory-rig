"""Call Rig's room brain the way Base calls BASE_BRAIN_URL.

Code and free Tank routes run first. The brain is only asked when enabled and
only for gaps code cannot fill. Standby brains expose /health; callers then
continue through Tank routing for model work. Recall/remember/receipts are
owned by the memory bracket around this call.

SETTING RIG_BRAIN_ENABLED defaults OFF (today's behaviour: nothing switches on).
The compose brain profile is opt-in; enabling the switch alone is not enough
without COMPOSE_PROFILES=brain.
"""
from __future__ import annotations

import os
import uuid
from typing import Any


def brain_enabled() -> bool:
    # SETTING RIG_BRAIN_ENABLED — opt-in; default false (nothing switches on).
    raw = os.environ.get("RIG_BRAIN_ENABLED", "false").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def brain_url() -> str:
    # SETTING RIG_BRAIN_URL
    return os.environ.get("RIG_BRAIN_URL", "http://rig-brain:8001").rstrip("/")


async def ping_brain(http: Any) -> dict[str, Any]:
    if not brain_enabled():
        return {"ok": False, "enabled": False}
    response = await http.get(brain_url() + "/health")
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise RuntimeError("Rig brain health was not an object")
    return {**data, "enabled": True}


async def ask_brain_tasks(
    http: Any,
    *,
    tenant_id: str,
    task_type: str,
    messages: list[dict[str, str]],
) -> dict[str, Any]:
    """Ask the room brain /tasks for gaps only (Base pattern).

    Standby brains have no /tasks API; a 404/405 means fall through to Tank.
    """
    import asyncio
    import json

    import httpx
    from actor_context import get_verified_actor
    from chassis.user_assertion import HEADER, SignedUser, sign_assertion
    task_id = str(uuid.uuid4())
    payload = {"tenant_id": str(tenant_id), "task_id": task_id,
               "home_region": os.environ.get("TANK_REGION", "us-east"),
               "question": json.dumps({"task_type": task_type, "messages": messages}, separators=(",", ":"))}
    actor = get_verified_actor()
    key = os.environ.get("TANK_KEY_RIG") or os.environ.get("TANK_KEY", "")

    async def send(method, path, *, body=None, params=None):
        raw = json.dumps(body, separators=(",", ":")).encode() if body is not None else b""
        url = httpx.URL(brain_url() + path, params=params)
        headers = {"X-Tank-Key": key, "Content-Type": "application/json"}
        if actor:
            if actor["tenant_id"] != str(tenant_id):
                raise PermissionError("Rig actor scope mismatch")
            user = SignedUser(actor["tenant_id"], actor["user_id"], "member")
            headers[HEADER] = sign_assertion("rig", user, method, url.raw_path.decode(), raw, key=key)
        return await http.request(method, str(url), content=raw, headers=headers, timeout=30)

    async with asyncio.timeout(140):
        response = await send("POST", "/tasks", body=payload)
        if response.status_code in {404, 405}:
            return {"status": "standby", "task_id": task_id, "gap_filled": False}
        while response.status_code == 202:
            await asyncio.sleep(0.1)
            response = await send("GET", "/tasks/" + task_id,
                params={"tenant_id": str(tenant_id), "home_region": payload["home_region"]})
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or data.get("status") != "done" or not data.get("summary"):
            raise RuntimeError("Rig brain did not complete; retained Tank receipts describe any work")
        return {"status": "done", "task_id": task_id, "gap_filled": True,
                "content": data["summary"], "receipt": data}


async def brain_then_route(
    http: Any,
    tank: Any,
    *,
    tenant_id: str,
    task_type: str,
    messages: list[dict[str, str]],
) -> dict[str, Any]:
    """Product paid path: free/code first, optional brain /tasks for gaps, then Tank route."""
    brain_meta: dict[str, Any] = {
        "enabled": brain_enabled(),
        "free_first": True,
        "code_first": True,
        "called": False,
    }
    if brain_enabled() and http is not None:
        brain_meta.update(await ping_brain(http))
        gap = await ask_brain_tasks(http, tenant_id=str(tenant_id), task_type=task_type, messages=messages)
        brain_meta["called"] = True
        brain_meta["tasks"] = {"status": gap["status"], "task_id": gap["task_id"], "gap_filled": gap["gap_filled"]}
        if gap["gap_filled"]:
            receipt = gap["receipt"]
            return {"content": gap["content"], "brain": brain_meta,
                    "paid_calls": receipt.get("paid_calls", 0),
                    "answered_from_memory": receipt.get("answered_from_memory", False),
                    "ledger_ids": [r["ledger_id"] for r in receipt.get("model_receipts", [])],
                    **{k: receipt.get(k) for k in ("cost_usd", "tokens_in", "tokens_out", "ledger_id")}}
    routed = await tank.route(str(tenant_id), task_type, messages)
    return {**routed, "brain": brain_meta}
