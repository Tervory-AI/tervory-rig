"""Rig's shipped platform library: ready-made 3D for products built on a shared standard.

Each folder under library/ is one platform (made by forge/parametric_*.py): a base per
variant with the platform's standard fitting points, the common parts, and index.json,
which says which store products the platform covers and which part shows each accessory.
A store's own approved model always wins; the library only fills in where a store has none.
Fits still come from the store's approved fits: the library adds the mount points, never a
fit. Brand looks are styles (colours, cuts) over the same shapes.
"""
from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

ROOT = Path(__file__).resolve().parent / "library"
LENGTH = re.compile(r"(\d{1,2}(?:\.\d)?)\s*(?:in\b|inch|\"|'')", re.IGNORECASE)


@lru_cache(maxsize=1)
def platforms():
    """{folder: index}, in folder order (the first platform that matches a product wins)."""
    return {path.parent.name: json.loads(path.read_text()) for path in sorted(ROOT.glob("*/index.json"))}


def _entries():
    for folder, index in platforms().items():
        for entry in [*index["bases"].values(), *index["parts"].values()]:
            yield folder, entry


def model_id(sha256: str):
    return uuid5(NAMESPACE_URL, "rig-library:" + sha256)


@lru_cache(maxsize=None)
def data(sha256: str) -> bytes | None:
    for folder, entry in _entries():
        if entry["sha256"] == sha256:
            blob = (ROOT / folder / entry["file"]).read_bytes()
            if len(blob) != entry["size_bytes"] or hashlib.sha256(blob).hexdigest() != sha256:
                return None
            return blob
    return None


def by_id(model):
    for _, entry in _entries():
        if model_id(entry["sha256"]) == model:
            return data(entry["sha256"])
    return None


def _text(product):
    attributes = product.get("attributes") or {}
    return " ".join(str(v) for v in (product.get("name"), product.get("category"), product.get("family"),
                                    attributes.get("platform"), attributes.get("type")) if v)


def _listed(category, words):
    category = str(category or "").lower()
    return any(word in category for word in words)


def _row(product, folder, entry):
    return {"id": model_id(entry["sha256"]), "product_id": product.get("sku") or product.get("id"),
            "library": True, "platform": folder, "info_points": [],
            "report": {"sha256": entry["sha256"], "size_bytes": entry["size_bytes"],
                       "anchors": entry["anchors"], "dimensions_mm": entry["size_mm"]},
            "mounts_on": entry.get("mounts_on")}


def _base(product, index):
    bases = index["bases"]
    if any("barrel_in" in entry for entry in bases.values()):
        attributes = product.get("attributes") or {}
        length = attributes.get("barrel_length_in")
        if length is None:
            found = LENGTH.search(str(product.get("name") or ""))
            length = found.group(1) if found else bases[index["default"]]["barrel_in"]
        try:
            length = float(length)
        except (TypeError, ValueError):
            return bases[index["default"]]
        return min(bases.values(), key=lambda entry: abs(entry["barrel_in"] - length))
    name = str(product.get("name") or "")
    return next((entry for entry in bases.values()
                 if entry.get("words") and re.search(entry["words"], name, re.IGNORECASE)), bases[index["default"]])


def centre(product):
    """The library base for a product on a shipped platform, or None."""
    for folder, index in platforms().items():
        match = index["match"]
        if ((match.get("words") and re.search(match["words"], _text(product), re.IGNORECASE))
                or _listed(product.get("category"), match.get("categories") or [])):
            return _row(product, folder, _base(product, index))
    return None


def part(product, parent):
    """The library part that shows an accessory on a library base, by its category and name."""
    if not (parent and parent.get("library")) or parent.get("platform") not in platforms():
        return None
    name = str(product.get("name") or "")
    for entry in platforms()[parent["platform"]]["parts"].values():
        if _listed(product.get("category"), entry["categories"]) and (
                not entry["words"] or re.search(entry["words"], name, re.IGNORECASE)):
            return _row(product, parent["platform"], entry)
    return None


def mount(parent_row, part_row):
    """Mount points for a library part on a library base: the part's standard point."""
    if not (parent_row and part_row and parent_row.get("library") and part_row.get("library")):
        return None
    name = part_row.get("mounts_on")
    anchors = parent_row["report"]["anchors"]
    if name not in anchors or "mount" not in part_row["report"]["anchors"]:
        return None
    return {"parent": name, "child": "mount", "parent_anchor": anchors[name],
            "part_anchor": part_row["report"]["anchors"]["mount"]}
