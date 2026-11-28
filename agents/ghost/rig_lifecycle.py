"""Rig's isolated room profile for Tank's offline Compose lifecycle."""
import json
import os
from pathlib import Path
import re
import sqlite3
from uuid import UUID

from chassis.sqlite_nonces import SQLiteNonces
from fastapi import Depends, HTTPException, Request

from .enforce_lifecycle import FixtureComposeBackend, now_iso

TEMPLATE = Path(__file__).resolve().parents[1] / "rig/docker-compose.room.yml"
FIXTURE_ROOT = "AUTUMBRA_FIXTURE_COMPOSE_ROOT"


def room_name(tenant_id):
    return "rig-room-" + str(UUID(tenant_id))


class RigComposeBackend(FixtureComposeBackend):
    def describe(self, tenant_id):
        project = room_name(tenant_id)
        return {"tenant_id": tenant_id, "project": project, "storage_prefix": f"us-east/{tenant_id}/",
                "network": {"name": project + "-private", "internal": True},
                "volume": project + "-data", "database_volume": project + "-postgres",
                "compose": "/agents/rig/docker-compose.room.yml", "shared_services": ["brain", "browser", "3D"],
                "data_retained_on_destroy": True}

    def record(self, tenant_id):
        project = room_name(tenant_id)
        folder = self.root / project
        if folder.is_symlink():
            raise ValueError("Unexpected room project")
        if not folder.exists():
            return None
        marker = folder / "rig-room.json"
        if marker.is_symlink() or not marker.is_file():
            raise ValueError("Unrecognized room project")
        row = json.loads(marker.read_text())
        if row["product"] != "Rig" or row["name"] != project or row["tenant_id"] != tenant_id:
            raise ValueError("Room provenance differs")
        return row

    def list(self, tenant_id):
        row = self.record(tenant_id)
        return [row] if row else []

    def operate(self, action, tenant_id):
        plan = self.describe(tenant_id)
        project = plan["project"]
        row = self.record(tenant_id)
        plan["action"] = action + "_room"
        receipt = {**plan, "product": "Rig", "at": now_iso(), "secret_value_present": False,
                   "api_base": "https://rig.tervory.com/v1/rig/rooms/" + tenant_id}
        try:
            if action == "create":
                if row:
                    raise ValueError("Room already exists")
                settings = {"RIG_ROOM_TENANT": tenant_id, "RIG_ROOM_NAME": project,
                            "RIG_ROOM_DATA_VOLUME": plan["volume"], "RIG_ROOM_DB_VOLUME": plan["database_volume"],
                            "RIG_ROOM_NETWORK": plan["network"]["name"]}
                template = TEMPLATE if TEMPLATE.is_file() else Path(__file__).with_name("docker-compose.room.yml")
                compose = template.read_text()
                created = super().create({**plan, "action": "create_enforce", "entrypoint": "rigbox.three_d.asgi:app",
                                          "credential_secret_name": None, "threat_payload_queue": project + "-queue"})
                folder = self.root / project
                (folder / "docker-compose.yml").write_text(compose)
                (folder / ".env").write_text("".join(f"{key}={value}\n" for key, value in settings.items()))
                row = {"product": "Rig", "name": project, "uuid": created["id"],
                       "tenant_id": tenant_id, "status": "undeployed"}
                (folder / "rig-room.json").write_text(json.dumps(row))
                receipt.update(uuid=row["uuid"], outcome="created",
                               founder_fills=sorted(set(re.findall(r"\$\{(\w+)", compose)) - settings.keys()))
            elif action == "destroy":
                if row:
                    super().destroy({**plan, "action": "destroy_enforce", "credential_secret_name": None})
                    receipt["uuid"] = row["uuid"]
                receipt["outcome"] = "destroyed" if row else "absent"
            else:
                raise ValueError("Unknown room action")
        except OSError:
            receipt["outcome"] = "unknown"
        return {"plan": plan, "receipt": receipt}


def register(app, authenticate):
    @app.post("/rig/rooms/{action}", dependencies=[Depends(authenticate)])
    async def lifecycle(action: str, request: Request):
        if action not in {"create", "list", "destroy"}:
            raise HTTPException(404, "Unknown room operation")
        root = os.environ.get(FIXTURE_ROOT)
        if not root or not Path(root).is_dir():
            raise HTTPException(503, "Rig room provisioning is unavailable")
        try:
            body = await request.json()
            if set(body) != {"tenant_id"}:
                raise ValueError()
            owner = str(UUID(str(body["tenant_id"])))
            backend = RigComposeBackend(Path(root))
            if action == "list":
                return {"applications": backend.list(owner)}
            # Claim only authenticated mutations, including ones whose acknowledgement is lost.
            nonces = SQLiteNonces(backend.root / ".rig-lifecycle.sqlite3")
            expires = int(request.headers["X-Lifecycle-Timestamp"]) + 61
            if not await nonces.claim(owner, request.headers["X-Lifecycle-Signature"], expires):
                raise ValueError("Room mutation was already submitted")
            return backend.operate(action, owner)
        except sqlite3.Error:
            raise HTTPException(503, "Room mutation history is unavailable") from None
        except (TypeError, KeyError, ValueError, RuntimeError):
            raise HTTPException(422, "Rig room operation refused") from None
