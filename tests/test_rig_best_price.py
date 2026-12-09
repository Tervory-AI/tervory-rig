"""Best price (founder, 9 Dec 2026): every supplier's cost is kept, the cheapest landed
price sets the shop price, and setups show the lowest-priced part that fits."""

import sys
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agents" / "rig"))
sys.path.insert(0, str(ROOT / "agents" / "_chassis"))

from rigbox.best_value import best_value
from rigbox.logic import setups
from rigbox.retailer import Retailer, same_product
from rigbox.service import Service
from rigbox.store import MemoryStore, PgStore

TENANT = "11111111-1111-4111-8111-111111111111"
LABELS = {"name": "Sample rifle", "brand": "Sample", "category": "rifle", "image_url": "https://img.example/r.jpg",
          "url": "https://supplier.example/r", "family": ""}


def rows(sku, price, upc="012345678905", quantity=5):
    return [{"sku": sku, "price": price, "quantity": quantity, "upc": upc, **LABELS}]


async def prepared(store):
    retailer = Retailer(Service(store))
    await retailer.set_rule(TENANT, {"freight": "0", "duty_percent": "0", "margin_percent": "0"})
    await retailer.set_rate(TENANT, {"currency": "USD", "rate": "10"}, founder=True)
    return retailer


async def check_cheapest_supplier_wins(retailer):
    first = await retailer.import_file(TENANT, {"provider": "alpha", "site": "https://alpha.example", "currency": "USD",
                                                "rows": rows("RIFLE-1", "120")}, suggest_fits=False)
    assert first["ok"] is True
    # A second supplier carries the same rifle (same barcode) under its own code, cheaper.
    second = await retailer.import_file(TENANT, {"provider": "bravo", "site": "https://bravo.example", "currency": "USD",
                                                 "rows": rows("BRAVO-998", "100")}, suggest_fits=False)
    assert second["ok"] is True and second["receipt"]["updated"] == 1 and second["receipt"]["added"] == 0
    products = await retailer.store.products(TENANT)
    assert [p["sku"] for p in products] == ["RIFLE-1"]
    assert Decimal(str(products[0]["price"])) == Decimal("1000")
    assert products[0]["name"] == "Sample rifle"
    winner = next(row for row in await retailer.store.costs(TENANT) if row["sku"] == "RIFLE-1")
    assert winner["provider"] == "bravo"
    # The first supplier drops its price below the second: it wins again.
    await retailer.import_file(TENANT, {"provider": "alpha", "site": "https://alpha.example", "currency": "USD",
                                        "rows": rows("RIFLE-1", "90")}, suggest_fits=False)
    assert Decimal(str((await retailer.store.products(TENANT))[0]["price"])) == Decimal("900")
    # A price rule change reprices from every supplier's cost, not only the last import.
    await retailer.set_rule(TENANT, {"freight": "0", "duty_percent": "0", "margin_percent": "50"})
    assert Decimal(str((await retailer.store.products(TENANT))[0]["price"])) == Decimal("1800")
    offers = await retailer.store.supplier_offers(TENANT, "RIFLE-1")
    assert {(o["provider"], Decimal(str(o["cost"]))) for o in offers} == {("alpha", Decimal("90")), ("bravo", Decimal("100"))}


@pytest.mark.asyncio
async def test_cheapest_supplier_sets_the_price_in_memory():
    await check_cheapest_supplier_wins(await prepared(MemoryStore()))


@pytest.mark.asyncio
async def test_cheapest_supplier_sets_the_price_in_postgres():
    import asyncpg
    from test_rig_postgres import _admin_url, _create_database, _database_url, _drop_database
    admin = _admin_url()
    name = "rig_best_" + uuid4().hex[:12]
    await _create_database(admin, name)
    pool = await asyncpg.create_pool(_database_url(admin, name), min_size=1, max_size=2)
    try:
        store = PgStore(pool)
        await store.apply_schema()
        await store.apply_schema()  # repeat-safe, as on every boot
        await check_cheapest_supplier_wins(await prepared(store))
    finally:
        await pool.close()
        await _drop_database(admin, name)


def test_barcode_match_skips_rows_the_file_names_in_fits_or_families():
    existing = {"RIFLE-1": {"sku": "RIFLE-1", "gtin": "012345678905"}}
    named = [{"sku": "B-1", "gtin": "012345678905"}]
    assert same_product(named, existing, {"fits": [{"part_sku": "B-1", "fits_sku": "X"}]}) == set()
    assert named[0]["sku"] == "B-1"
    plain = [{"sku": "B-1", "gtin": "0012345678905"}]  # the same code written as EAN-13
    assert same_product(plain, existing, {}) == {"RIFLE-1"} and plain[0]["sku"] == "RIFLE-1"
    assert same_product([{"sku": "C-1", "gtin": ""}], existing, {}) == set()


def test_setup_shows_the_lowest_priced_part_that_fits():
    def product(sku, category, price, **extra):
        return {"sku": sku, "name": sku, "brand": "B", "category": category, "price": price, "currency": "ZAR",
                "active": True, **extra}
    products = [product("RIFLE", "rifle", 20000), product("SCOPE-A", "scope", 9000), product("SCOPE-B", "scope", 7000),
                product("SCOPE-C", "scope", 6500), product("LIGHT-A", "light", 1200)]
    fits = [{"part_sku": s, "fits_sku": "RIFLE", "source": "import"} for s in ("SCOPE-A", "SCOPE-B", "LIGHT-A")]
    fits.append({"part_sku": "SCOPE-C", "fits_sku": "OTHER", "source": "import"})  # cheaper but does not fit
    bundle = {"products": products, "fits": fits}
    built = best_value(setups({**bundle, "product_id": "RIFLE"}), bundle, "RIFLE")
    chosen = {p["role"]: p["product"]["id"] for p in built["setups"][0]["parts"]}
    assert chosen["scope"] == "SCOPE-B" and chosen["light"] == "LIGHT-A"
    assert built["setups"][0]["total"]["amount"] == 20000 + 7000 + 1200
    assert built["totals"] == [28200]


def test_setup_builds_the_chain_onto_parts_not_only_the_centre():
    def product(sku, category, price, **extra):
        return {"sku": sku, "name": sku, "brand": "B", "category": category, "price": price, "currency": "ZAR",
                "active": True, **extra}
    products = [product("BASE", "base", 20000), product("RAIL", "rail", 1500),
                product("RINGS-30", "rings", 900, attributes={"tube_mm": 30}),
                product("RINGS-34", "rings", 700, attributes={"tube_mm": 34}),
                product("SIGHT-30", "sight", 9000), product("SIGHT-30-B", "sight", 8000),
                product("CAP", "cap", 100)]
    fits = [{"part_sku": "RAIL", "fits_sku": "BASE"},
            {"part_sku": "RINGS-30", "fits_sku": "RAIL"}, {"part_sku": "RINGS-34", "fits_sku": "RAIL"},
            # A sight fits rings only when the rings' tube size matches.
            {"part_sku": "SIGHT-30", "fits_sku": "RINGS-30", "rule": {"tube_mm": 30}},
            {"part_sku": "SIGHT-30-B", "fits_sku": "RINGS-30", "rule": {"tube_mm": 30}},
            {"part_sku": "SIGHT-30-B", "fits_sku": "RINGS-34", "rule": {"tube_mm": 30}},
            {"part_sku": "CAP", "fits_sku": "SIGHT-30-B", "source": "suggested", "approved": False}]
    bundle = {"products": products, "fits": fits}
    built = best_value(setups({**bundle, "product_id": "BASE"}), bundle, "BASE")
    parts = {p["role"]: (p["product"]["id"], p.get("mounts_on")) for p in built["setups"][0]["parts"]}
    assert parts["rail"] == ("RAIL", None)
    assert parts["rings"] == ("RINGS-34", "RAIL")  # cheapest rings
    # RINGS-34 carries no 30 mm sight, so the chain stops there rather than guess.
    assert "sight" not in parts and "cap" not in parts
    assert built["setups"][0]["total"]["amount"] == 20000 + 1500 + 700
    # With only 30 mm rings, the best-priced matching sight mounts on them; the
    # unapproved cap never joins.
    bundle["products"] = [p for p in products if p["sku"] != "RINGS-34"]
    built = best_value(setups({**bundle, "product_id": "BASE"}), bundle, "BASE")
    parts = {p["role"]: (p["product"]["id"], p.get("mounts_on")) for p in built["setups"][0]["parts"]}
    assert parts["rings"] == ("RINGS-30", "RAIL") and parts["sight"] == ("SIGHT-30-B", "RINGS-30")
    assert "cap" not in parts


def test_template_tier_only_gains_the_chained_roles_it_names():
    from rigbox.best_value import chain_options, keep_chain
    from rigbox.logic import reprice
    products = [{"sku": s, "name": s, "brand": "B", "category": c, "price": p, "currency": "ZAR", "active": True}
                for s, c, p in [("BASE", "base", 100), ("RAIL", "rail", 10), ("RINGS", "rings", 5), ("RINGS-2", "rings", 6)]]
    fits = [{"part_sku": "RAIL", "fits_sku": "BASE"}, {"part_sku": "RINGS", "fits_sku": "RAIL"},
            {"part_sku": "RINGS-2", "fits_sku": "RAIL"}]
    templates = {"base": {"tiers": [{"tier": "basic", "label": "Basic", "roles": [{"role": "rail", "category": "rail"}]},
                                    {"tier": "full", "label": "Full", "roles": [{"role": "rail", "category": "rail"},
                                                                                {"role": "rings", "category": "rings"}]}]}}
    bundle = {"products": products, "fits": fits, "templates": templates}
    built = best_value(setups({**bundle, "product_id": "BASE"}), bundle, "BASE")
    by_tier = {s["tier"]: [p["product"]["id"] for p in s["parts"]] for s in built["setups"]}
    assert by_tier == {"basic": ["BASE", "RAIL"], "full": ["BASE", "RAIL", "RINGS"]}
    full = built["setups"][1]
    assert [o["id"] for o in chain_options(full, "rings", products, fits)] == ["RINGS-2"]
    assert chain_options(full, "rail", products, fits) is None
    priced = keep_chain(reprice(full, products), full)
    assert priced["parts"][2]["mounts_on"] == "RAIL"


def test_quote_shows_the_base_then_its_accessories_with_subtotals():
    from rigbox.best_value import quote_sections
    products = [{"sku": s, "name": s, "brand": "B", "category": c, "price": p, "currency": "ZAR", "active": True}
                for s, c, p in [("BASE", "base", 20000), ("RAIL", "rail", 1500.5), ("RINGS", "rings", 700)]]
    fits = [{"part_sku": "RAIL", "fits_sku": "BASE"}, {"part_sku": "RINGS", "fits_sku": "RAIL"}]
    bundle = {"products": products, "fits": fits}
    setup = best_value(setups({**bundle, "product_id": "BASE"}), bundle, "BASE")["setups"][0]
    sections = quote_sections(setup)
    assert sections["base"]["product"]["id"] == "BASE"
    assert sections["base"]["subtotal"] == {"amount": 20000, "currency": "ZAR", "indicative": True}
    lines = [(line["product"]["id"], line["mounts_on"]) for line in sections["accessories"]["lines"]]
    assert lines == [("RAIL", "BASE"), ("RINGS", "RAIL")]
    assert sections["accessories"]["subtotal"]["amount"] == 2200.5
    # The two sections add up to the setup's own total.
    assert sections["total"]["amount"] == setup["total"]["amount"] == 22200.5
    assert quote_sections({"parts": []}) == {}
