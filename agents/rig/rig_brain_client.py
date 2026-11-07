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
    task_id = str(uuid.uuid4())
    payload = {
        "tenant_id": str(tenant_id),
        "task_id": task_id,
        "home_region": os.environ.get("TANK_REGION", "us-east"),
        "task_type": task_type,
        "messages": messages,
        "room": "rig",
        "batch": task_type,
        "count": 1,
    }
    response = await http.post(brain_url() + "/tasks", json=payload)
    if response.status_code in {404, 405}:
        return {"status": "standby", "task_id": task_id, "gap_filled": False}
    if response.status_code == 202:
        poll = await http.get(
            brain_url() + "/tasks/" + task_id,
            params={"tenant_id": str(tenant_id), "home_region": payload["home_region"]},
        )
        if poll.status_code == 202:
            return {"status": "running", "task_id": task_id, "gap_filled": False}
        poll.raise_for_status()
        data = poll.json()
        if not isinstance(data, dict):
            raise RuntimeError("Rig brain task was not an object")
        content = data.get("summary") or data.get("content")
        return {
            "status": data.get("status") or "done",
            "task_id": task_id,
            "gap_filled": bool(content),
            "content": content,
            "receipt": data,
        }
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise RuntimeError("Rig brain task was not an object")
    content = data.get("summary") or data.get("content")
    return {
        "status": data.get("status") or "done",
        "task_id": task_id,
        "gap_filled": bool(content),
        "content": content,
        "receipt": data,
    }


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
        try:
            brain_meta.update(await ping_brain(http))
            gap = await ask_brain_tasks(
                http, tenant_id=str(tenant_id), task_type=task_type, messages=messages
            )
            brain_meta["called"] = True
            brain_meta["tasks"] = {
                "status": gap.get("status"),
                "task_id": gap.get("task_id"),
                "gap_filled": bool(gap.get("gap_filled")),
            }
            if gap.get("gap_filled") and gap.get("content") and not gap.get("receipt", {}).get("model_receipts"):
                brain_meta["gap_content_chars"] = len(str(gap["content"]))
        except Exception as exc:  # noqa: BLE001 — paid Tank route still proceeds
            brain_meta["error"] = type(exc).__name__
            brain_meta["called"] = True
            brain_meta["tasks"] = {"status": "unavailable", "gap_filled": False}
    routed = await tank.route(str(tenant_id), task_type, messages)
    return {**routed, "brain": brain_meta}
