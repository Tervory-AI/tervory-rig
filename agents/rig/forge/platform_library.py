"""Write one platform of Rig's shipped 3D library: compressed GLBs plus index.json.

index.json says which store products the platform covers (`match`), which base a product
gets (`barrel_in`: nearest length, or `words` in its name, else `default`), and which part
shows each accessory (`categories` it may be listed under, optional `words` in its name;
the first entry that matches wins). Rig's engine reads only this file and the GLBs.
"""
from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path


def write(out: Path, meta: dict, bases: dict, parts: dict, compress) -> dict:
    """bases/parts: {key: (build(path) -> info with size_mm and anchors, extra fields)}."""
    out.mkdir(parents=True, exist_ok=True)
    index = {**meta, "bases": {}, "parts": {}}
    with tempfile.TemporaryDirectory() as scratch:
        for group, models in (("bases", bases), ("parts", parts)):
            for key, (build, extra) in models.items():
                name = f"base-{key}.glb" if group == "bases" else f"{key}.glb"
                raw = Path(scratch) / name
                info = build(raw)
                compress(raw, out / name)
                data = (out / name).read_bytes()
                index[group][key] = {"file": name, "sha256": hashlib.sha256(data).hexdigest(),
                                     "size_bytes": len(data), "size_mm": info["size_mm"],
                                     "anchors": info["anchors"], **extra}
    (out / "index.json").write_text(json.dumps(index, indent=2) + "\n")
    return index


def meshopt(tool: str):
    import subprocess
    return lambda src, dst: subprocess.run([tool, "meshopt", str(src), str(dst)], check=True, capture_output=True)
