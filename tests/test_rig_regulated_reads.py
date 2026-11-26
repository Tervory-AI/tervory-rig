"""regulated_class and min_age reads (founder, 26 Nov 2026): store, cart lines, orders, detail, Postgres.

Every read and cart line that carries requires_ffl carries both fields; FFL is unchanged.
"""
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import asyncpg
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'agents/rig'))
sys.path.insert(0, str(ROOT / 'agents/_chassis'))
from chassis.tenant_db import TenantPool, tenant_scope
from rigbox.catalogue import FlagError, merged_ffl, parse_products_csv
from rigbox.feeds.catalogue import suggest_mapping
from rigbox.regulated import RegulatedError
from rigbox.store import MemoryStore, PgStore

import test_rig_cart as cart_base
import test_rig_feeds_retailer as feeds_base

HEADER = 'sku,name,brand,category,price,currency,image_url,active'
ROW = 'A-1,Invented item,Invented,Parts,10,USD,https://img.example/a.png,yes'


def sheet(extra_header='', *cells):
    head = HEADER + (',' + extra_header if extra_header else '')
    lines = [head] + [ROW.replace('A-1', f'A-{n}') + (',' + cell if extra_header else '') for n, cell in enumerate(cells, 1)]
    return '\n'.join(lines) + '\n'


# --- FFL path unchanged and independent ------------------------------------------

def test_ffl_and_regulated_fields_are_independent():
    parsed = parse_products_csv(sheet('requires_ffl,item_class,regulated_class,min_age', 'true,sbr,firearm,21'))
    row = parsed['rows'][0]
    assert parsed['rejected'] == []
    assert (row['requires_ffl'], row['item_class'], row['regulated_class'], row['min_age']) == (True, 'sbr', 'firearm', 21)
    # A class never sets or satisfies the FFL flag, and the FFL flag never needs a class.
    assert parse_products_csv(sheet('regulated_class', 'firearm'))['rows'][0].get('requires_ffl') is None
    assert merged_ffl(None, parse_products_csv(sheet('regulated_class', 'firearm'))['rows'][0]) == (False, 'none')
    assert parse_products_csv(sheet('requires_ffl', 'true'))['rows'][0].get('regulated_class') is None
    refused = parse_products_csv(sheet('item_class,regulated_class', 'suppressor,firearm'))
    assert refused['rejected'] == [{'row': 2, 'reason': 'item_class suppressor needs requires_ffl true on the same row'}]
    refused = parse_products_csv(sheet('requires_ffl,item_class,regulated_class', 'true,machine gun,firearm'))
    assert refused['rejected'] == [{'row': 2, 'reason': 'machine guns are not sellable through this flow'}]


@pytest.mark.asyncio
async def test_default_empty_absent_column_keeps_the_value_and_empty_clears_it():
    store = MemoryStore()
    base = {'sku': 'K-1', 'name': 'Kept', 'brand': 'Invented', 'category': 'Parts', 'price': '10',
            'currency': 'USD', 'image_url': '', 'active': True, 'attributes': {}}
    await store.upsert_product(feeds_base.TENANT, dict(base))
    product = (await store.products(feeds_base.TENANT))[0]
    assert (product['regulated_class'], product['min_age'], product['requires_ffl'], product['item_class']) == (None, None, False, 'none')
    await store.upsert_product(feeds_base.TENANT, {**base, 'regulated_class': 'tobacco', 'min_age': 21,
                                                   'requires_ffl': True, 'item_class': 'aow'})
    await store.upsert_product(feeds_base.TENANT, {**base, 'price': '11'})
    product = (await store.products(feeds_base.TENANT))[0]
    assert (product['regulated_class'], product['min_age'], product['requires_ffl'], product['item_class']) == ('tobacco', 21, True, 'aow')
    with pytest.raises(RegulatedError):
        await store.upsert_product(feeds_base.TENANT, {**base, 'regulated_class': 'unknown'})
    with pytest.raises(FlagError):
        await store.upsert_product(feeds_base.TENANT, {**base, 'requires_ffl': False})
    await store.upsert_product(feeds_base.TENANT, {**base, 'regulated_class': None, 'min_age': None})
    product = (await store.products(feeds_base.TENANT))[0]
    assert (product['regulated_class'], product['min_age'], product['requires_ffl']) == (None, None, True)
    assert await store.products(feeds_base.OTHER) == []


# --- every read and cart line that carries requires_ffl ------------------------------

async def _cart(monkeypatch):
    cart, fake, config, calls, clock, client = await cart_base.setup(monkeypatch)
    await cart.store.upsert_product(cart_base.TENANT, {'sku': 'aged', 'name': 'Aged item', 'price': '10', 'currency': 'USD',
        'active': True, 'brand': 'Invented', 'category': 'Parts', 'image_url': '',
        'attributes': {'stock': {'status': 'in_stock'}}, 'regulated_class': 'alcohol', 'min_age': 21,
        'requires_ffl': False, 'item_class': 'none'})
    await cart.store.upsert_product(cart_base.TENANT, {'sku': 'younger', 'name': 'Younger item', 'price': '10', 'currency': 'USD',
        'active': True, 'brand': 'Invented', 'category': 'Parts', 'image_url': '',
        'attributes': {'stock': {'status': 'in_stock'}}, 'regulated_class': 'vape', 'min_age': 18})
    fake.products[3] = {'id': 3, 'sku': 'aged', 'price': '10.00', 'stock_status': 'instock', 'stock_quantity': 5}
    fake.products[4] = {'id': 4, 'sku': 'younger', 'price': '10.00', 'stock_status': 'instock', 'stock_quantity': 5}
    products = {**config['products'], 'aged': {'product_id': 3}, 'younger': {'product_id': 4}}
    await cart.connect(cart_base.TENANT, {**config, 'products': products})
    return cart, fake, client


def _carries_both(line):
    return {'requires_ffl', 'item_class', 'regulated_class', 'min_age'} <= set(line)


@pytest.mark.asyncio
async def test_every_cart_line_order_and_read_carries_the_fields_with_requires_ffl(monkeypatch):
    cart, fake, client = await _cart(monkeypatch)
    try:
        plain = await cart.add(cart_base.TENANT, cart_base.SESSION, 'stock', 1)
        assert plain['min_age'] is None and plain['requires_ffl'] is False
        assert [(l['regulated_class'], l['min_age']) for l in plain['lines']] == [(None, None)]
        await cart.add(cart_base.TENANT, cart_base.SESSION, 'younger', 1)
        mixed = await cart.add(cart_base.TENANT, cart_base.SESSION, 'aged', 1)
        assert all(_carries_both(line) for line in mixed['lines'])
        assert {l['product_id']: (l['regulated_class'], l['min_age']) for l in mixed['lines']} == {
            'stock': (None, None), 'younger': ('vape', 18), 'aged': ('alcohol', 21)}
        assert mixed['min_age'] == 21 and mixed['requires_ffl'] is False
        preview = await cart.view(cart_base.TENANT, cart_base.SESSION, product_id='aged')
        assert _carries_both(preview['product']) and preview['product']['min_age'] == 21
        checkout = await cart.checkout(cart_base.TENANT, cart_base.SESSION)
        order = await cart.order(cart_base.TENANT, cart_base.SESSION, checkout['id'])
        assert order['min_age'] == 21 and all(_carries_both(line) for line in order['lines'])
        from rigbox.cart_api import commerce_operation
        listed = (await commerce_operation(cart, cart_base.TENANT, 'orders', {}))['orders']
        assert [row['min_age'] for row in listed] == [21]
        assert all(_carries_both(line) for row in listed for line in row['lines'])
        # Tenant isolation: another session and tenant see nothing of this cart.
        other = await cart.view(cart_base.TENANT, 'o' * 43)
        assert other['lines'] == [] and other['min_age'] is None
        assert await cart.store.products(cart_base.OTHER) == []
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_a_changed_class_or_age_forces_the_cart_recheck_before_checkout(monkeypatch):
    cart, fake, client = await _cart(monkeypatch)
    try:
        from rigbox.commerce import CommerceError
        await cart.add(cart_base.TENANT, cart_base.SESSION, 'aged', 1)
        product = next(p for p in await cart.store.products(cart_base.TENANT) if p['sku'] == 'aged')
        await cart.store.upsert_product(cart_base.TENANT, {**product, 'min_age': 25})
        with pytest.raises(CommerceError, match='recheck_changed'):
            await cart.checkout(cart_base.TENANT, cart_base.SESSION)
        rechecked = await cart.view(cart_base.TENANT, cart_base.SESSION, recheck=True)
        assert rechecked['min_age'] == 25 and rechecked['recheck_state'] == 'changed'
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_product_detail_carries_the_fields_wherever_it_carries_requires_ffl():
    retailer = await feeds_base.prepared()
    contents = ('sku,name,brand,category,price,image_url,regulated_class,min_age\n'
                'R-1,Item one,Invented,Parts,10,https://img.example/1.png,cannabis,21\n'
                'R-2,Item two,Invented,Parts,10,https://img.example/2.png,,\n')
    data = {'provider': 'catalogue', 'site': feeds_base.SITE, 'feed_id': 'reg-sheet', 'format': 'csv',
            'currency': 'USD', 'country': 'US', 'price_basis': 'cost', 'encoding': 'text', 'contents': contents}
    data['columns'] = suggest_mapping(data, contents)['columns']
    assert (await retailer.import_file(feeds_base.TENANT, data))['ok'] is True
    shown = await retailer.service.product(feeds_base.TENANT, 'R-1')
    assert (shown['regulated_class'], shown['min_age'], shown['requires_ffl']) == ('cannabis', 21, False)
    plain = await retailer.service.product(feeds_base.TENANT, 'R-2')
    assert (plain['regulated_class'], plain['min_age'], plain['requires_ffl']) == (None, None, False)
    data['contents'] = contents.replace(',,', ',spirits,21')
    refused = await retailer.import_file(feeds_base.TENANT, data)
    assert refused['ok'] is False
    assert (await retailer.service.product(feeds_base.TENANT, 'R-2'))['regulated_class'] is None


# --- Postgres: additive columns, checks, forced RLS, tenant isolation ---------------------

@pytest.mark.asyncio
async def test_postgres_columns_checks_forced_rls_and_tenant_isolation():
    url = os.environ.get('RIG_TEST_DATABASE_URL')
    # Fails rather than skips: the check needs an explicitly disposable local Postgres.
    assert url, 'Set RIG_TEST_DATABASE_URL to a throwaway loopback Postgres before this test.'
    parts = urlsplit(url)
    name = 'rig_reg_' + uuid4().hex
    role = name + '_tenant'

    def dsn(database, user=None):
        authority = f'{user}@{parts.hostname}:{parts.port or 5432}' if user else parts.netloc
        return urlunsplit((parts.scheme, authority, '/' + database, '', ''))
    admin = await asyncpg.connect(dsn('postgres'))
    raw = owner = None
    try:
        await admin.execute(f'CREATE DATABASE "{name}"')
        await admin.execute(f'CREATE ROLE "{role}" LOGIN NOSUPERUSER NOBYPASSRLS')
        owner = await asyncpg.create_pool(dsn(name), min_size=1, max_size=2)
        async with owner.acquire() as conn:
            # An existing row from before this change keeps empty values.
            await PgStore(owner).apply_schema()
            await conn.execute('ALTER TABLE agent_rig.products DROP COLUMN regulated_class, DROP COLUMN min_age')
            old = uuid4()
            await conn.execute("INSERT INTO agent_rig.products (tenant_id,id,sku,name,brand,category,price,currency) "
                               "VALUES ($1,'old','old','Old','Invented','Parts',1,'USD')", old)
        await PgStore(owner).apply_schema()
        await PgStore(owner).apply_schema()  # Additive and repeatable.
        async with owner.acquire() as conn:
            assert tuple(await conn.fetchrow("SELECT regulated_class, min_age, requires_ffl, item_class FROM agent_rig.products "
                                             "WHERE tenant_id=$1", old)) == (None, None, False, 'none')
            await conn.execute((ROOT / 'db/migrations/tenant_rls/agent_rig.sql').read_text())
            await conn.execute(f'GRANT USAGE ON SCHEMA agent_rig TO "{role}"')
            await conn.execute(f'GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA agent_rig TO "{role}"')
            columns = {row['column_name']: row for row in await conn.fetch(
                "SELECT column_name, is_nullable, column_default, data_type FROM information_schema.columns "
                "WHERE table_schema='agent_rig' AND table_name='products' AND column_name = ANY($1)",
                ['regulated_class', 'min_age'])}
            assert columns['regulated_class']['is_nullable'] == 'YES' and columns['regulated_class']['column_default'] is None
            assert columns['min_age']['data_type'] == 'smallint' and columns['min_age']['column_default'] is None
            for column, value in [('min_age', 0), ('min_age', 121), ('regulated_class', 'Bad Code'), ('regulated_class', '')]:
                with pytest.raises(asyncpg.CheckViolationError):
                    await conn.execute(
                        f"INSERT INTO agent_rig.products (tenant_id,id,sku,name,brand,category,price,currency,{column}) "
                        "VALUES ($1,'x','x','x','x','x',1,'USD',$2)", uuid4(), value)
            # No new table: the products table keeps forced row-level security.
            assert tuple(await conn.fetchrow("SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                                             "WHERE oid='agent_rig.products'::regclass")) == (True, True)
        raw = await asyncpg.create_pool(dsn(name, role), min_size=1, max_size=2)
        store = PgStore(TenantPool(raw))
        tenant, other = str(uuid4()), str(uuid4())
        base = {'sku': 'P-1', 'name': 'Item', 'brand': 'Invented', 'category': 'Parts', 'price': '10',
                'currency': 'USD', 'image_url': '', 'active': True, 'attributes': {}}
        with tenant_scope(tenant):
            assert await store.upsert_product(tenant, dict(base)) == 'added'
            assert [(p['regulated_class'], p['min_age']) for p in await store.products(tenant)] == [(None, None)]
            await store.upsert_product(tenant, {**base, 'regulated_class': 'alcohol', 'min_age': 21,
                                                'requires_ffl': True, 'item_class': 'none'})
            assert await store.upsert_product(tenant, {**base, 'name': 'Renamed'}) == 'updated'
            product = (await store.products(tenant))[0]
            assert (product['regulated_class'], product['min_age'], product['requires_ffl'], product['name']) == (
                'alcohol', 21, True, 'Renamed')
            with pytest.raises(RegulatedError):
                await store.upsert_product(tenant, {**base, 'min_age': 200})
            assert (await store.products(tenant))[0]['min_age'] == 21
        with tenant_scope(other):
            assert await store.products(tenant) == []
            assert await store.products(other) == []
            await store.upsert_product(other, {**base, 'regulated_class': 'tobacco'})
            assert [(p['regulated_class'], p['min_age']) for p in await store.products(other)] == [('tobacco', None)]
        with tenant_scope(tenant):
            assert [(p['regulated_class'], p['min_age']) for p in await store.products(tenant)] == [('alcohol', 21)]
    finally:
        if raw is not None:
            await raw.close()
        if owner is not None:
            await owner.close()
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await admin.execute(f'DROP ROLE IF EXISTS "{role}"')
        await admin.close()
