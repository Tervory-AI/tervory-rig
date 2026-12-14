"""Rig's shipped platform library: ready-made 3D for products built on a shared standard.

Products on the AR-15 platform share one outside envelope and one set of fitting points
(top rail, handguard sides and bottom, muzzle, buffer tube, magazine well), so Rig ships one
base per barrel length and the common parts, made by forge/parametric_ar.py. A store's own
approved model always wins; the library only fills in where a store has none. Fits still
come from the store's approved fits: the library adds the mount points, never a fit.
Brand looks are finishes (colours per material) over the same shapes.
"""
from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

ROOT = Path(__file__).resolve().parent / "library"
PLATFORM = re.compile(r"\bAR[- ]?15\b|\bAR platform\b|\bAR-style\b", re.IGNORECASE)
LENGTH = re.compile(r"(\d{1,2}(?:\.\d)?)\s*(?:in\b|inch|\"|'')", re.IGNORECASE)
# Category (and a few name words) to the library part that shows it.
PARTS = (
    ("optic", r"\b(lpvo|1-[468]x|scope|variable|magnif)", "lpvo"),
    ("optic", r"", "red_dot"),
    ("muzzle", r"\b(suppressor|silencer|moderator|can)\b", "suppressor"),
    ("muzzle", r"", "brake"),
    ("light", r"", "light"),
    ("grip", r"\b(vertical|foregrip|handstop|fore grip)\b", "vertical_grip"),
    ("stock", r"\b(fixed|a2|precision)\b", "stock_fixed"),
    ("stock", r"", "stock_collapsible"),
    ("magazine", r"", "magazine_30"),
)
CATEGORIES = {"optic": ("optic", "sight", "scope", "red dot"), "muzzle": ("muzzle", "brake", "compensator", "suppressor"),
              "light": ("light",), "grip": ("grip", "foregrip"), "stock": ("stock",), "magazine": ("magazine", "mag")}


@lru_cache(maxsize=1)
def index():
    path = ROOT / "ar15" / "index.json"
    return json.loads(path.read_text()) if path.exists() else {"bases": {}, "parts": {}}


def model_id(sha256: str):
    return uuid5(NAMESPACE_URL, "rig-library:" + sha256)


@lru_cache(maxsize=None)
def data(sha256: str) -> bytes | None:
    for entry in [*index()["bases"].values(), *index()["parts"].values()]:
        if entry["sha256"] == sha256:
            blob = (ROOT / "ar15" / entry["file"]).read_bytes()
            if len(blob) != entry["size_bytes"] or hashlib.sha256(blob).hexdigest() != sha256:
                return None
            return blob
    return None


def by_id(model):
    for entry in [*index()["bases"].values(), *index()["parts"].values()]:
        if model_id(entry["sha256"]) == model:
            return data(entry["sha256"])
    return None


def _text(product):
    attributes = product.get("attributes") or {}
    return " ".join(str(v) for v in (product.get("name"), product.get("category"), product.get("family"),
                                    attributes.get("platform"), attributes.get("type")) if v)


def _row(product, entry):
    return {"id": model_id(entry["sha256"]), "product_id": product.get("sku") or product.get("id"),
            "library": True, "info_points": [],
            "report": {"sha256": entry["sha256"], "size_bytes": entry["size_bytes"],
                       "anchors": entry["anchors"], "dimensions_mm": entry["size_mm"]},
            "mounts_on": entry.get("mounts_on")}


def centre(product):
    """The library base for a platform product, by its barrel length (16 in when unknown)."""
    bases = index()["bases"]
    if not bases or not PLATFORM.search(_text(product)):
        return None
    attributes = product.get("attributes") or {}
    length = attributes.get("barrel_length_in")
    if length is None:
        found = LENGTH.search(str(product.get("name") or ""))
        length = found.group(1) if found else 16
    try:
        length = float(length)
    except (TypeError, ValueError):
        length = 16.0
    key = min(bases, key=lambda k: abs(float(k) - length))
    return _row(product, bases[key])


def part(product):
    """The library part that shows an accessory, by its category and name."""
    parts = index()["parts"]
    category = str(product.get("category") or "").lower()
    name = str(product.get("name") or "").lower()
    for group, words, kind in PARTS:
        if kind in parts and any(w in category for w in CATEGORIES[group]) and (not words or re.search(words, name)):
            return _row(product, parts[kind])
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
