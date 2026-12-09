"""Best price (founder, 9 Dec 2026): every supplier's cost is kept, the cheapest landed
price sets the shop price, and setups show the lowest-priced part that fits."""

import os
import sys
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agents" / "rig"))
sys.path.insert(0, str(ROOT / "agents" / "_chassis"))

from rigbox.best_value import best_value  # noqa: E402
from rigbox.logic import setups  # noqa: E402
from rigbox.retailer import Retailer, same_product  # noqa: E402
from rigbox.service import Service  # noqa: E402
from rigbox.store import MemoryStore, PgStore  # noqa: E402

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
    asyncpg = pytest.importorskip("asyncpg")
    url = os.environ.get("RIG_TEST_DATABASE_URL") or os.environ.get("POOL_SCHEMA_DATABASE_URL")
    if not url:
        if os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"):
            pytest.fail("Best price needs the CI Postgres service")
        pytest.skip("Set RIG_TEST_DATABASE_URL for the real database check")
    name = "rigbest_" + uuid4().hex
    admin = await asyncpg.connect(url)
    await admin.execute(f'CREATE DATABASE "{name}"')
    parts = urlsplit(url)
    pool = await asyncpg.create_pool(urlunsplit((parts.scheme, parts.netloc, "/" + name, "", "")), min_size=1, max_size=2)
    try:
        store = PgStore(pool)
        await store.apply_schema()
        await store.apply_schema()  # repeat-safe, as on every boot
        await check_cheapest_supplier_wins(await prepared(store))
    finally:
        await pool.close()
        await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        await admin.close()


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
