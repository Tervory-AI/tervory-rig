"""Verified tenant+user for memory-backed paid work.

Bound from Tank lifecycle signing (or test doubles). Body-supplied identity
never overrides the verified actor.
"""
from __future__ import annotations

from contextvars import ContextVar
from typing import Any

_actor: ContextVar[dict[str, str] | None] = ContextVar("rig_verified_actor", default=None)


def set_verified_actor(*, tenant_id: str, user_id: str) -> Any:
    return _actor.set({"tenant_id": str(tenant_id), "user_id": str(user_id)})


def reset_verified_actor(token: Any) -> None:
    _actor.reset(token)


def get_verified_actor() -> dict[str, str] | None:
    value = _actor.get()
    if not value:
        return None
    tenant = str(value.get("tenant_id") or "").strip()
    user = str(value.get("user_id") or "").strip()
    if not tenant or not user:
        return None
    return {"tenant_id": tenant, "user_id": user}
