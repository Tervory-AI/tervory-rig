"""Meshy multi-image-to-3D adapter for AI drafts (founder, 14 Dec 2026).

Off unless MESHY_API_KEY is set on the forge. The key is sent only to api.meshy.ai
and never written to state, receipts or logs. Up to four photos go to Meshy as data
URIs (never as links to Rig's bucket); the GLB comes back from assets.meshy.ai. The
result is only a draft: fit_to_measured() sets it to the store's measured size, and
the normal forge checks and a person's review still decide whether it is approved.
"""
from __future__ import annotations

import asyncio
import base64
import os
import re
import time
from pathlib import Path

API = "https://api.meshy.ai/openapi/v1/multi-image-to-3d"
ASSET_HOST = "assets.meshy.ai"
HOSTS = ("api.meshy.ai", ASSET_HOST)
TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
MAX_PHOTO_BYTES = 20_000_000
MAX_MODEL_BYTES = 256_000_000


class MeshyError(RuntimeError):
    pass


def enabled(environ=os.environ) -> bool:
    return bool(environ.get("MESHY_API_KEY", "").strip())


def request_body(photos: list[Path]) -> dict:
    if not 1 <= len(photos) <= 4:
        raise MeshyError("Choose one to four photos.")
    urls = []
    for photo in photos:
        kind = TYPES.get(photo.suffix.lower())
        if kind is None or photo.stat().st_size > MAX_PHOTO_BYTES:
            raise MeshyError("Photos must be JPEG, PNG or WebP under 20 MB.")
        urls.append(f"data:{kind};base64," + base64.b64encode(photo.read_bytes()).decode())
    # A watertight, single-shell remesh is what the forge checks can accept.
    return {"image_urls": urls, "ai_model": "latest", "should_texture": True, "enable_pbr": False,
            "should_remesh": True, "topology": "triangle", "target_polycount": 60000,
            "target_formats": ["glb"]}


def _inside_forge_data(path: Path) -> Path:
    """The model is written only inside the forge's job storage."""
    root = os.path.realpath(os.environ.get("FORGE_DATA_DIR", "/data"))
    target = os.path.realpath(path)
    if not target.startswith(root + os.sep):
        raise MeshyError("Invalid job storage.")
    return Path(target)


async def generate(photos: list[Path], destination: Path, *, client, key: str,
                   timeout: int = 900, wait=asyncio.sleep, clock=time.monotonic) -> dict:
    """Create one task, poll it, download its GLB. Returns {task_id, credits}."""
    if not key:
        raise MeshyError("Meshy is not configured.")
    destination = _inside_forge_data(destination)
    headers = {"Authorization": "Bearer " + key}
    response = await client.post(API, json=request_body(photos), headers=headers, timeout=60)
    if response.status_code not in (200, 202):
        raise MeshyError(f"Meshy refused the task (HTTP {response.status_code}).")
    task = str((response.json() or {}).get("result") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", task):
        raise MeshyError("Meshy returned an invalid task id.")
    deadline = clock() + timeout
    while True:
        response = await client.get(API + "/" + task, headers=headers, timeout=30)
        if response.status_code != 200:
            raise MeshyError(f"Meshy task lookup failed (HTTP {response.status_code}).")
        body = response.json() or {}
        status = body.get("status")
        if status == "SUCCEEDED":
            break
        if status in {"FAILED", "CANCELED"}:
            raise MeshyError("Meshy could not build a model from these photos.")
        if clock() >= deadline:
            raise MeshyError("Meshy did not finish in time.")
        await wait(10)
    url = str(((body.get("model_urls") or {}).get("glb")) or "")
    if not url.startswith("https://" + ASSET_HOST + "/"):
        raise MeshyError("Meshy returned a model from an unexpected address.")
    # The asset link is pre-signed; Rig's key is not sent to the asset host.
    total = 0
    async with client.stream("GET", url, timeout=120, follow_redirects=False) as download:
        if download.status_code != 200:
            raise MeshyError(f"Meshy model download failed (HTTP {download.status_code}).")
        with destination.open("wb") as out:
            async for chunk in download.aiter_bytes():
                total += len(chunk)
                if total > MAX_MODEL_BYTES:
                    raise MeshyError("Meshy model exceeds the ingestion budget.")
                out.write(chunk)
    credits = body.get("consumed_credits")
    return {"task_id": task, "credits": credits if isinstance(credits, (int, float)) else None}


def fit_to_measured(source: Path, destination: Path, dimensions_mm) -> dict:
    """Weld, close small holes and scale an AI mesh to the measured size (metres).

    AI output has no real units and only roughly right proportions, so each sorted
    axis is matched to the sorted measured size. Nothing here hides a bad mesh: the
    forge checks run afterwards and reject what is still open or nonmanifold.
    """
    import numpy as np
    import trimesh

    scene = trimesh.load_scene(source, process=False)
    mesh = scene.to_geometry()
    if not isinstance(mesh, trimesh.Trimesh) or not len(mesh.faces):
        raise MeshyError("Meshy returned an empty model.")
    mesh.merge_vertices()
    mesh.remove_unreferenced_vertices()
    trimesh.repair.fill_holes(mesh)
    trimesh.repair.fix_normals(mesh)
    extents = np.asarray(mesh.extents, dtype=float)
    if not np.all(extents > 0):
        raise MeshyError("Meshy returned a flat model.")
    target = np.sort(np.asarray(dimensions_mm, dtype=float))[np.argsort(np.argsort(extents))] / 1000.0
    mesh.apply_translation(-mesh.bounds.mean(axis=0))
    mesh.apply_scale(target / extents)
    mesh.apply_translation([0, -mesh.bounds[0][1], 0])  # resting on the floor
    mesh.export(destination)
    return {"extents_mm": (np.asarray(mesh.extents) * 1000).round(2).tolist(),
            "watertight": bool(mesh.is_watertight)}
