"""Custom Nation prices: supplier feed cost and region, live reference rate, then the landed formula."""

import asyncio
import importlib
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agents" / "rig"))

live_rates = importlib.import_module("rigbox.live_rates")
pricing = importlib.import_module("rigbox.pricing")
CUSTOM_NATION, indicative_price = pricing.CUSTOM_NATION, pricing.indicative_price
price_rule, resolved_rule = pricing.price_rule, pricing.resolved_rule

TODAY = datetime.now(timezone.utc).date().isoformat()
ECB = f"""<?xml version="1.0" encoding="UTF-8"?>
<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
<gesmes:subject>Reference rates</gesmes:subject>
<Cube><Cube time="{TODAY}">
<Cube currency="USD" rate="1.0800"/><Cube currency="JPY" rate="160.10"/><Cube currency="CZK" rate="25.10"/>
<Cube currency="DKK" rate="7.46"/><Cube currency="GBP" rate="0.85"/><Cube currency="HUF" rate="395.0"/>
<Cube currency="PLN" rate="4.30"/><Cube currency="SEK" rate="11.40"/><Cube currency="CHF" rate="0.95"/>
<Cube currency="CAD" rate="1.4700"/><Cube currency="NZD" rate="1.80"/><Cube currency="ZAR" rate="19.4400"/>
</Cube></Cube></gesmes:Envelope>""".encode()


def test_parse_and_cross_rates():
    day, rates = live_rates.parse(ECB)
    assert day == TODAY and rates["EUR"] == 1
    assert live_rates.cross(rates, "USD", "ZAR") == Decimal("18.000000")
    assert live_rates.cross(rates, "EUR", "ZAR") == Decimal("19.440000")
    assert live_rates.cross(rates, "CAD", "ZAR") == Decimal("13.224490")
    with pytest.raises(Exception):
        live_rates.parse(b"<Cube/>")


def test_stale_source_never_reprices():
    old = (datetime.now(timezone.utc) - timedelta(days=8)).date().isoformat()
    assert live_rates.stale(old) and not live_rates.stale(TODAY)


class Store:
    def __init__(self, rule, costs):
        self.rules, self.rates, self.cost_rows, self.prices = {"t": rule}, {}, costs, {}

    @asynccontextmanager
    async def atomic(self, tenant):
        yield self

    async def rule(self, tenant):
        return self.rules.get(tenant)

    async def save_rule(self, tenant, rule):
        self.rules[tenant] = rule

    async def costs(self, tenant):
        return self.cost_rows

    async def save_rate(self, tenant, code, rate, target="ZAR"):
        self.rates[code] = Decimal(str(rate))

    async def rate(self, tenant, code, target="ZAR"):
        return "1" if code == target else self.rates.get(code)


class Retailer:
    def __init__(self, store):
        self.store = store

    async def reprice(self, store, tenant):
        settings = await store.rule(tenant)
        for row in await store.costs(tenant):
            rate = await store.rate(tenant, row["currency"])
            store.prices[row["sku"]] = indicative_price(row["cost"], resolved_rule(settings, row), rate)


def custom_nation_rule():
    return {**price_rule(CUSTOM_NATION["US"]), "shop_currency": "ZAR",
            "scopes": {"region:US": price_rule(CUSTOM_NATION["US"]), "region:CA": price_rule(CUSTOM_NATION["CA"]),
                       "region:EU": price_rule(CUSTOM_NATION["EU"])}}


# Supplier feed rows: cost price, currency and the supplier's country, all from the feed.
FEED = [{"sku": "US-1", "cost": "100", "currency": "USD", "country": "US", "provider": "csv", "site": "us.example"},
        {"sku": "EU-1", "cost": "100", "currency": "EUR", "country": "DE", "provider": "csv", "site": "eu.example"},
        {"sku": "CA-1", "cost": "100", "currency": "CAD", "country": "CA", "provider": "csv", "site": "ca.example"}]


def test_live_rate_and_feed_region_drive_the_custom_nation_price():
    store = Store(custom_nation_rule(), FEED)
    day, rates = live_rates.parse(ECB)
    result = asyncio.run(live_rates.apply(Retailer(store), "t", day, rates))
    assert result["updated"] and result["missing"] == []
    # US $100 at the live R18.00 = R4,277.19 (founder's worked example).
    assert store.prices["US-1"] == Decimal("4277.19")
    # EU cost uses the EU rule (no import duty) at the live euro rate.
    assert store.prices["EU-1"] == indicative_price("100", price_rule(CUSTOM_NATION["EU"]), "19.44")
    assert store.prices["CA-1"] == indicative_price("100", price_rule(CUSTOM_NATION["US"]), "13.224490")
    saved = store.rules["t"]
    assert saved["fx_source"] == "live" and saved["fx_live"]["date"] == day
    assert saved["fx_live"]["source"] == live_rates.SOURCE


def test_a_fixed_rate_is_left_alone_and_unknown_currencies_are_reported():
    store = Store({**custom_nation_rule(), "fx_source": "fixed"}, FEED)
    day, rates = live_rates.parse(ECB)
    assert asyncio.run(live_rates.apply(Retailer(store), "t", day, rates))["reason"] == "fixed rate"
    assert store.prices == {}
    store = Store(custom_nation_rule(), FEED + [{"sku": "X", "cost": "1", "currency": "XYZ", "country": "US", "provider": "csv", "site": "x.example"}])
    store.rates["XYZ"] = Decimal("2")
    result = asyncio.run(live_rates.apply(Retailer(store), "t", day, rates))
    assert result["missing"] == ["XYZ"] and store.rates["XYZ"] == Decimal("2")
