"""requires_ffl and item_class (founder, 25 Nov 2026): explicit store columns only.

Read from the store's own feed or import column, never inferred. Returned on the
product API and every cart line; a cart needs the FFL step when any line does.
Machine guns and destructive devices are refused at import with the row named.
"""
import base64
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
from rigbox.feeds.catalogue import map_catalogue, suggest_mapping
from rigbox.store import MemoryStore, PgStore

import test_rig_cart as cart_base
import test_rig_feeds_retailer as feeds_base

HEADER = 'sku,name,brand,category,price,currency,image_url,active'
ROW = 'A-1,Invented item,Invented,Parts,10,USD,https://img.example/a.png,yes'


def sheet(extra_header='', *cells):
    head = HEADER + (',' + extra_header if extra_header else '')
    lines = [head] + [ROW.replace('A-1', f'A-{n}') + (',' + cell if extra_header else '') for n, cell in enumerate(cells, 1)]
    return '\n'.join(lines) + '\n'


@pytest.mark.parametrize('text,expected', [
    ('true', True), ('TRUE', True), ('yes', True), ('Yes', True), ('1', True),
    ('false', False), ('False', False), ('no', False), ('NO', False), ('0', False),
])
def test_feed_parses_every_accepted_requires_ffl_value(text, expected):
    parsed = parse_products_csv(sheet('requires_ffl', text))
    assert parsed['rejected'] == []
    assert parsed['rows'][0]['requires_ffl'] is expected


@pytest.mark.parametrize('text', ['', 'y', 'n', 'maybe', '2', 'on', 'off', 'required', 'ffl'])
def test_feed_refuses_any_other_requires_ffl_value_and_names_the_row(text):
    parsed = parse_products_csv(sheet('requires_ffl', 'true', text))
    assert parsed['rows'] == []
    assert parsed['rejected'] == [{'row': 3, 'reason': 'requires_ffl must be true, false, yes, no, 1 or 0'}]


def test_absent_columns_mean_nothing_is_set_and_nothing_is_inferred():
    # A firearm-sounding category, name and attributes never set the flag.
    text = (HEADER + ',attributes\n'
            'G-1,Pistol 9mm suppressor-ready,Invented,Firearms,500,USD,https://img.example/g.png,yes,'
            '"{""ffl"": true, ""requires_ffl"": true, ""item_class"": ""sbr""}"\n')
    row = parse_products_csv(text)['rows'][0]
    assert 'requires_ffl' not in row and 'item_class' not in row
    assert merged_ffl(None, row) == (False, 'none')


@pytest.mark.parametrize('cls', ['none', 'suppressor', 'sbr', 'sbs', 'aow', 'SBR', ' Suppressor '])
def test_item_class_accepts_the_five_classes(cls):
    parsed = parse_products_csv(sheet('requires_ffl,item_class', 'true,' + cls))
    assert parsed['rejected'] == []
    assert parsed['rows'][0]['item_class'] == cls.strip().lower()


@pytest.mark.parametrize('cls,reason', [
    ('machine_gun', 'machine guns are not sellable through this flow'),
    ('Machine Gun', 'machine guns are not sellable through this flow'),
    ('machinegun', 'machine guns are not sellable through this flow'),
    ('destructive_device', 'destructive devices are not sellable through this flow'),
    ('Destructive Device', 'destructive devices are not sellable through this flow'),
    ('rifle', 'item_class must be none, suppressor, sbr, sbs or aow'),
    ('', 'item_class must be none, suppressor, sbr, sbs or aow'),
])
def test_machine_guns_destructive_devices_and_unknown_classes_refused_with_row(cls, reason):
    parsed = parse_products_csv(sheet('requires_ffl,item_class', 'true,none', 'true,' + cls))
    assert parsed['rows'] == []
    assert parsed['rejected'] == [{'row': 3, 'reason': reason}]


@pytest.mark.parametrize('flag', ['false', None])
def test_an_nfa_class_without_requires_ffl_true_is_refused(flag):
    text = sheet('requires_ffl,item_class', 'false,suppressor') if flag else sheet('item_class', 'suppressor')
    parsed = parse_products_csv(text)
    assert parsed['rows'] == []
    assert parsed['rejected'] == [{'row': 2, 'reason': 'item_class suppressor needs requires_ffl true on the same row'}]


def _feed(contents, columns=None):
    record = {'format': 'csv', 'currency': 'USD', 'encoding': 'text'}
    if columns is not None:
        record['columns'] = columns
    return record, contents


def test_mapped_feed_suggests_the_columns_and_names_refused_rows():
    contents = ('sku,name,brand,category,price,image_url,requires_ffl,item_class\n'
                'F-1,Item one,Invented,Parts,10,https://img.example/1.png,yes,sbr\n'
                'F-2,Item two,Invented,Parts,10,https://img.example/2.png,no,none\n')
    record, _ = _feed(contents)
    columns = suggest_mapping(record, contents)['columns']
    assert columns['requires_ffl'] == 'requires_ffl' and columns['item_class'] == 'item_class'
    mapped = map_catalogue(record, contents)
    assert mapped['rejected'] == []
    assert [(r['sku'], r['requires_ffl'], r['item_class']) for r in mapped['rows']] == [
        ('F-1', True, 'sbr'), ('F-2', False, 'none')]
    bad = contents + 'F-3,Item three,Invented,Parts,10,https://img.example/3.png,yes,destructive device\n'
    bad += 'F-4,Item four,Invented,Parts,10,https://img.example/4.png,sometimes,none\n'
    refused = map_catalogue(record, bad)
    assert refused['rows'] == []
    assert refused['rejected'] == [
        {'row': 3, 'reason': 'destructive devices are not sellable through this flow'},
        {'row': 4, 'reason': 'requires_ffl must be true, false, yes, no, 1 or 0'}]


def test_feed_without_the_columns_never_guesses_from_similar_headings():
    contents = ('sku,name,brand,category,price,image_url,ffl,nfa,class\n'
                'F-1,Item one,Invented,Firearms,10,https://img.example/1.png,yes,yes,sbr\n')
    record, _ = _feed(contents)
    columns = suggest_mapping(record, contents)['columns']
    assert 'requires_ffl' not in columns and 'item_class' not in columns
    row = map_catalogue(record, contents)['rows'][0]
    assert 'requires_ffl' not in row and 'item_class' not in row


@pytest.mark.asyncio
async def test_default_false_and_a_feed_without_the_column_keeps_the_stored_value():
    store = MemoryStore()
    base = {'sku': 'K-1', 'name': 'Kept', 'brand': 'Invented', 'category': 'Parts', 'price': '10',
            'currency': 'USD', 'image_url': '', 'active': True, 'attributes': {}}
    await store.upsert_product(feeds_base.TENANT, dict(base))
    product = (await store.products(feeds_base.TENANT))[0]
    assert (product['requires_ffl'], product['item_class']) == (False, 'none')
    await store.upsert_product(feeds_base.TENANT, {**base, 'requires_ffl': True, 'item_class': 'suppressor'})
    await store.upsert_product(feeds_base.TENANT, {**base, 'price': '11'})  # e.g. a Shopify feed refresh
    product = (await store.products(feeds_base.TENANT))[0]
    assert (product['requires_ffl'], product['item_class'], product['price']) == (True, 'suppressor', '11')
    with pytest.raises(FlagError):
        await store.upsert_product(feeds_base.TENANT, {**base, 'requires_ffl': False})
    assert (await store.products(feeds_base.TENANT))[0]['requires_ffl'] is True
    await store.upsert_product(feeds_base.TENANT, {**base, 'requires_ffl': False, 'item_class': 'none'})
    assert (await store.products(feeds_base.TENANT))[0]['requires_ffl'] is False
    assert await store.products(feeds_base.OTHER) == []


@pytest.mark.asyncio
async def test_rig_admin_sets_the_flag_through_the_existing_import_path():
    retailer = await feeds_base.prepared()
    contents = ('sku,name,brand,category,price,image_url,requires_ffl,item_class\n'
                'R-1,Item one,Invented,Parts,10,https://img.example/1.png,1,aow\n'
                'R-2,Item two,Invented,Parts,10,https://img.example/2.png,0,none\n')
    data = {'provider': 'catalogue', 'site': feeds_base.SITE, 'feed_id': 'ffl-sheet', 'format': 'csv',
            'currency': 'USD', 'country': 'US', 'price_basis': 'cost', 'encoding': 'text', 'contents': contents}
    data['columns'] = suggest_mapping(data, contents)['columns']
    result = await retailer.import_file(feeds_base.TENANT, data)
    assert result['ok'] is True and result['receipt']['added'] == 2
    rows = {row['sku']: row for row in await retailer.store.products(feeds_base.TENANT)}
    assert (rows['R-1']['requires_ffl'], rows['R-1']['item_class']) == (True, 'aow')
    assert (rows['R-2']['requires_ffl'], rows['R-2']['item_class']) == (False, 'none')
    shown = await retailer.service.product(feeds_base.TENANT, 'R-1')
    assert shown['requires_ffl'] is True and shown['item_class'] == 'aow'
    plain = await retailer.service.product(feeds_base.TENANT, 'R-2')
    assert plain['requires_ffl'] is False and plain['item_class'] == 'none'
    # A machine-gun row refuses the whole import; nothing changes.
    data['contents'] = contents.replace('0,none', '1,machine gun')
    data['columns'] = suggest_mapping(data, data['contents'])['columns']
    refused = await retailer.import_file(feeds_base.TENANT, data)
    assert refused['ok'] is False and refused['receipt']['rejected'] == 1
    assert (await retailer.store.products(feeds_base.TENANT))[1]['item_class'] == 'none'
    assert await retailer.store.products(feeds_base.OTHER) == []


async def _flagged_cart(monkeypatch):
    cart, fake, config, calls, clock, client = await cart_base.setup(monkeypatch)
    store = cart.store
    await store.upsert_product(cart_base.TENANT, {'sku': 'ffl', 'name': 'FFL item', 'price': '10', 'currency': 'USD',
        'active': True, 'brand': 'Invented', 'category': 'Parts', 'image_url': '',
        'attributes': {'stock': {'status': 'in_stock'}}, 'requires_ffl': True, 'item_class': 'sbs'})
    fake.products[3] = {'id': 3, 'sku': 'ffl', 'price': '10.00', 'stock_status': 'instock', 'stock_quantity': 5}
    await cart.connect(cart_base.TENANT, {**config, 'products': {**config['products'], 'ffl': {'product_id': 3}}})
    return cart, fake, client


@pytest.mark.asyncio
async def test_cart_lines_carry_the_flag_and_any_flagged_line_makes_the_cart_ffl_required(monkeypatch):
    cart, fake, client = await _flagged_cart(monkeypatch)
    try:
        plain = await cart.add(cart_base.TENANT, cart_base.SESSION, 'stock', 1)
        assert plain['requires_ffl'] is False
        assert [(l['requires_ffl'], l['item_class']) for l in plain['lines']] == [(False, 'none')]
        mixed = await cart.add(cart_base.TENANT, cart_base.SESSION, 'ffl', 1)
        assert mixed['requires_ffl'] is True
        assert {l['product_id']: (l['requires_ffl'], l['item_class']) for l in mixed['lines']} == {
            'stock': (False, 'none'), 'ffl': (True, 'sbs')}
        checkout = await cart.checkout(cart_base.TENANT, cart_base.SESSION)
        order = await cart.order(cart_base.TENANT, cart_base.SESSION, checkout['id'])
        assert order['requires_ffl'] is True and all('requires_ffl' in line for line in order['lines'])
        from rigbox.cart_api import commerce_operation
        listed = (await commerce_operation(cart, cart_base.TENANT, 'orders', {}))['orders']
        assert [row['requires_ffl'] for row in listed] == [True]
        other = await cart.view(cart_base.TENANT, 'o' * 43)
        assert other['requires_ffl'] is False and other['lines'] == []
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_a_changed_flag_forces_the_cart_recheck_before_checkout(monkeypatch):
    cart, fake, client = await _flagged_cart(monkeypatch)
    try:
        from rigbox.commerce import CommerceError
        await cart.add(cart_base.TENANT, cart_base.SESSION, 'stock', 1)
        product = next(p for p in await cart.store.products(cart_base.TENANT) if p['sku'] == 'stock')
        await cart.store.upsert_product(cart_base.TENANT, {**product, 'requires_ffl': True})
        with pytest.raises(CommerceError, match='recheck_changed'):
            await cart.checkout(cart_base.TENANT, cart_base.SESSION)
        rechecked = await cart.view(cart_base.TENANT, cart_base.SESSION, recheck=True)
        assert rechecked['requires_ffl'] is True and rechecked['recheck_state'] == 'changed'
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_postgres_column_default_keep_existing_check_and_forced_rls_unchanged():
    url = os.environ.get('RIG_TEST_DATABASE_URL')
    # Fails rather than skips: the check needs an explicitly disposable local Postgres.
    assert url, 'Set RIG_TEST_DATABASE_URL to a throwaway loopback Postgres before this test.'
    parts = urlsplit(url)
    name = 'rig_ffl_' + uuid4().hex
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
        await PgStore(owner).apply_schema()
        await PgStore(owner).apply_schema()  # Additive and repeatable.
        async with owner.acquire() as conn:
            await conn.execute((ROOT / 'db/migrations/tenant_rls/agent_rig.sql').read_text())
            await conn.execute(f'GRANT USAGE ON SCHEMA agent_rig TO "{role}"')
            await conn.execute(f'GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA agent_rig TO "{role}"')
            column = await conn.fetchrow(
                "SELECT is_nullable, column_default FROM information_schema.columns "
                "WHERE table_schema='agent_rig' AND table_name='products' AND column_name='requires_ffl'")
            assert column['is_nullable'] == 'NO' and column['column_default'] == 'false'
            with pytest.raises(asyncpg.CheckViolationError):
                await conn.execute(
                    "INSERT INTO agent_rig.products (tenant_id,id,sku,name,brand,category,price,currency,item_class) "
                    "VALUES ($1,'x','x','x','x','x',1,'USD','machine_gun')", uuid4())
        raw = await asyncpg.create_pool(dsn(name, role), min_size=1, max_size=2)
        store = PgStore(TenantPool(raw))
        tenant, other = str(uuid4()), str(uuid4())
        base = {'sku': 'P-1', 'name': 'Item', 'brand': 'Invented', 'category': 'Parts', 'price': '10',
                'currency': 'USD', 'image_url': '', 'active': True, 'attributes': {}}
        with tenant_scope(tenant):
            assert await store.upsert_product(tenant, dict(base)) == 'added'
            assert [(p['requires_ffl'], p['item_class']) for p in await store.products(tenant)] == [(False, 'none')]
            await store.upsert_product(tenant, {**base, 'requires_ffl': True, 'item_class': 'suppressor'})
            assert await store.upsert_product(tenant, {**base, 'name': 'Renamed'}) == 'updated'
            product = (await store.products(tenant))[0]
            assert (product['requires_ffl'], product['item_class'], product['name']) == (True, 'suppressor', 'Renamed')
        with tenant_scope(other):
            # Forced RLS is unchanged: another tenant reads nothing.
            assert await store.products(tenant) == []
            assert await store.products(other) == []
    finally:
        if raw is not None:
            await raw.close()
        if owner is not None:
            await owner.close()
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await admin.execute(f'DROP ROLE IF EXISTS "{role}"')
        await admin.close()


def test_base64_feeds_read_the_same_columns():
    contents = ('sku,name,brand,category,price,image_url,requires_ffl\n'
                'B-1,Item,Invented,Parts,10,https://img.example/1.png,true\n')
    record = {'format': 'csv', 'currency': 'USD', 'encoding': 'base64'}
    encoded = base64.b64encode(contents.encode()).decode()
    assert map_catalogue(record, encoded)['rows'][0]['requires_ffl'] is True
