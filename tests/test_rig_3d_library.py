"""Rig's shipped platform library: AR products get a 3D build without a forge job, a store's
own approved model still wins, and fits still come only from the store's approved fits."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT / "agents/rig", ROOT / "agents/_chassis"):
    sys.path.insert(0, str(folder))

library = importlib.import_module("rigbox.three_d.library")
engine_module = importlib.import_module("rigbox.three_d.engine")
Engine, check_artifact = engine_module.Engine, engine_module.check_artifact
AR = library.platforms()["ar15"]
COMPACT = library.platforms()["compact"]
AR_BASE = library.centre({"sku": "ar", "name": "AR-15 16 in"})


def _report(entry):
    # Only the fields the integrity check reads: bytes, checksum and anchors.
    anchors = {name: SimpleNamespace(**anchor) for name, anchor in entry["anchors"].items()}
    return SimpleNamespace(sha256=entry["sha256"], size_bytes=entry["size_bytes"], anchors=anchors)


def test_every_shipped_model_passes_the_same_integrity_check_as_a_forge_model():
    shipped = [entry for _, entry in library._entries()]
    assert {"ar15", "compact"} <= set(library.platforms()) and len(shipped) >= 27
    for entry in shipped:
        blob = library.data(entry["sha256"])
        assert blob and check_artifact(blob, _report(entry)) is None, entry["file"]
        assert library.by_id(library.model_id(entry["sha256"])) == blob


def test_platform_products_get_the_base_for_their_barrel_length():
    assert library.centre({"sku": "a", "name": "Example AR-15 Carbine 16\"", "category": "rifle"})["report"]["sha256"] \
        == AR["bases"]["16"]["sha256"]
    short = library.centre({"sku": "b", "name": "AR15 pistol", "attributes": {"barrel_length_in": 10.3}})
    assert short["report"]["sha256"] == AR["bases"]["10.5"]["sha256"]
    assert short["library"] and short["product_id"] == "b"
    assert library.centre({"sku": "c", "name": "Example bolt action", "category": "Long guns"}) is None


@pytest.mark.parametrize("category,name,kind", [
    ("optic", "Example 1-6x LPVO", "lpvo"), ("optic", "Example red dot", "red_dot"),
    ("muzzle", "Example suppressor", "suppressor"), ("muzzle device", "Example brake", "brake"),
    ("light", "Example weapon light", "light"), ("grip", "Example vertical grip", "vertical_grip"),
    ("stock", "Example A2 fixed stock", "stock_fixed"), ("stock", "Example stock", "stock_collapsible"),
    ("magazine", "Example 30 round", "magazine_30"),
])
def test_accessories_map_to_the_standard_part(category, name, kind):
    row = library.part({"sku": "p", "name": name, "category": category}, AR_BASE)
    assert row["report"]["sha256"] == AR["parts"][kind]["sha256"]
    assert row["mounts_on"] == AR["parts"][kind]["mounts_on"]


def test_a_library_part_mounts_only_on_a_library_base_at_its_standard_point():
    base = library.centre({"sku": "a", "name": "AR-15 16 in"})
    dot = library.part({"sku": "d", "name": "red dot", "category": "optic"}, base)
    mount = library.mount(base, dot)
    assert mount["parent"] == "rail_top_optic" and mount["child"] == "mount"
    assert mount["parent_anchor"] == base["report"]["anchors"]["rail_top_optic"]
    store_model = {**base, "library": False}
    assert library.mount(store_model, dot) is None


class Store:
    def __init__(self, fits, approved=None):
        self.fits, self.models = fits, approved or {}

    async def approved(self, tenant, product_id):
        return self.models.get(product_id)

    async def mounts(self, tenant, part, centre, family):
        return self.fits.get((part, centre), [])

    async def entitled(self, tenant):
        return True


def _engine(store):
    engine = Engine.__new__(Engine)
    engine.store = store
    return engine


@pytest.mark.asyncio
async def test_engine_uses_the_standard_point_only_for_an_approved_fit():
    centre = {"sku": "ar", "name": "AR-15 16 in", "attributes": {}}
    base = library.centre(centre)
    dot = library.part({"sku": "dot", "name": "red dot", "category": "optic"}, base)
    fitted = _engine(Store({("dot", "ar"): [{"rule": {}, "mount_points": None}]}))
    assert (await fitted._mount("t", "dot", centre, base, dot))["parent"] == "rail_top_optic"
    unfitted = _engine(Store({}))
    assert await unfitted._mount("t", "dot", centre, base, dot) is None


@pytest.mark.asyncio
async def test_library_models_are_served_by_their_own_route_and_never_published():
    engine = _engine(Store({}))

    async def require(tenant):
        return None

    engine.require = require
    entry = AR["parts"]["red_dot"]
    assert await engine.asset("t", library.model_id(entry["sha256"])) == library.data(entry["sha256"])
    row = library.part({"sku": "dot", "name": "red dot", "category": "optic"}, AR_BASE)
    public = await engine._public("t", row, "optic", None)
    assert public["url"] == f"/v1/rig/3d/assets/{row['id']}" and public["sha256"] == entry["sha256"]
    assert uuid4() != row["id"]


def test_compact_platform_covers_its_category_and_every_fitting_point():
    standard = library.centre({"sku": "b", "name": "Example Type B", "category": "Pistols"})
    windows = library.centre({"sku": "bp", "name": "Example Type B Ported", "category": "Pistols"})
    assert standard["platform"] == windows["platform"] == "compact"
    assert standard["report"]["sha256"] == COMPACT["bases"]["standard"]["sha256"]
    assert windows["report"]["sha256"] == COMPACT["bases"]["windows"]["sha256"]
    assert set(standard["report"]["anchors"]) == {"optic_plate", "accessory_rail", "muzzle", "trigger", "magazine_well"}
    shown = {name: library.part({"sku": name, "name": name, "category": category}, standard)
             for name, category in [("ACRO footprint dot", "Sights"), ("RMS footprint dot", "Sights"),
                                    ("RMR footprint dot", "Sights"), ("Mounting screw pack", "Parts"),
                                    ("Magazine 12 rounds", "Magazines"), ("Magazine 15 rounds", "Magazines"),
                                    ("Magazine 18 rounds", "Magazines"), ("Light", "Lights"),
                                    ("Flat trigger", "Triggers"), ("Threaded barrel", "Barrels"),
                                    ("13.5x1 LH barrel", "Barrels")]}
    kinds = {name: next(k for k, e in COMPACT["parts"].items() if e["sha256"] == row["report"]["sha256"])
             for name, row in shown.items()}
    assert kinds == {"ACRO footprint dot": "dot_enclosed", "RMS footprint dot": "dot_small",
                     "RMR footprint dot": "dot_open", "Mounting screw pack": "screws",
                     "Magazine 12 rounds": "magazine_12", "Magazine 15 rounds": "magazine_15",
                     "Magazine 18 rounds": "magazine_18", "Light": "light", "Flat trigger": "trigger",
                     "Threaded barrel": "barrel_threaded", "13.5x1 LH barrel": "barrel_lh"}
    assert all(library.mount(standard, row) for row in shown.values())
    # A part is only shown on its own platform's base.
    assert library.part({"sku": "x", "name": "Light", "category": "Lights"}, {**standard, "platform": "none"}) is None
