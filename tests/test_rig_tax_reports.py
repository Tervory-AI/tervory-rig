"""Paid-order tax reports to Tank: recorded-shape fixtures, fakes only, no network."""
import asyncio
import base64
import copy
import hmac
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'agents/rig'))
sys.path.insert(0, str(ROOT / 'agents/_chassis'))
from chassis.tank import TankClient
from rigbox import tax_keys, tax_reports
from rigbox.cart import Cart
from rigbox.commerce import Platform, tax_order
from rigbox.service import Service
from rigbox.store import MemoryStore

FIXTURES = ROOT / 'tests/fixtures/rig_tax_orders'
TENANT = '20000000-0000-0000-0000-000000000001'
OTHER = '20000000-0000-0000-0000-000000000002'
NOW = datetime(2026, 11, 3, 12, tzinfo=timezone.utc)
SESSION = 't' * 43
HOOK = 'offline-webhook-fixture'
CREDS = {'consumer_key': 'offline', 'consumer_secret': 'offline', 'access_token': 'offline', 'webhook_secret': HOOK}
PERSONAL = ('Jordan', 'Placeholder', 'Invented Way', 'Unit 9', 'buyer@example.com', '555', '0100', 'Leave with')
CONTRACT = {'kind', 'order_id', 'store_platform', 'paid_at', 'currency', 'ship_to', 'lines', 'shipping', 'fees',
            'tax_total', 'order_total', 'reconciliation', 'idempotency_key'}


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


def store_api(kind, data):
    """One store answering the official read endpoints from a recorded fixture."""
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, dict(request.url.params)))
        assert request.method in ('GET', 'POST')
        path = request.url.path
        if kind == 'woocommerce':
            assert path == '/wp-json/wc/v3/orders/' + str(data['id'])
            return httpx.Response(200, json=data)
        if kind == 'shopify':
            body = json.loads(request.content)
            assert path == '/admin/api/2026-10/graphql.json' and body['variables'] == {'id': data['id']}
            for personal in ('address1', 'address2', 'email', 'phone', 'firstName', 'lastName', 'customer'):
                assert personal not in body['query']
            return httpx.Response(200, json={'data': {'order': data}})
        base = '/stores/abc123'
        routes = {base + '/v2/orders/120': data['order'], base + '/v2/orders/120/products': data['products'],
                  base + '/v2/orders/120/shipping_addresses': data['shipping_addresses'],
                  base + '/v2/orders/120/taxes': data['taxes'], base + '/v3/orders/120/transactions': data['transactions']}
        return httpx.Response(200, json=routes[path])
    return handler, seen


def platform_for(kind, handler):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    site = 'https://shop.myshopify.com' if kind == 'shopify' else 'https://store.example'
    return client, Platform(client, {'platform': kind, 'site': site, 'store_hash': 'abc123'}, CREDS)


def job(kind, order_id):
    key = tax_reports.idempotency_key(TENANT, kind, order_id)
    return {'id': tax_reports.job_id(key), 'kind': 'sale', 'idempotency_key': key, 'platform': kind, 'order_id': order_id}


async def report(kind, data, order_id, lines, catalogue=()):
    handler, seen = store_api(kind, data)
    client, platform = platform_for(kind, handler)
    try:
        order = await tax_order(platform, order_id)
    finally:
        await client.aclose()
    body = tax_reports.build(TENANT, job(kind, order_id), order, lines, list(catalogue))
    assert set(body) == CONTRACT and 'tenant_id' not in json.dumps(body)
    return body, seen


def stock_line(mapping, rig_id='li_stock', sku='stock'):
    return {'id': rig_id, 'product_id': sku, 'kind': 'stock', 'title': 'Stock item', 'quantity': 2,
            'platform_product': mapping}


@pytest.mark.asyncio
async def test_woocommerce_taxed_order_with_shipping_tax_and_fee():
    catalogue = [{'sku': 'stock', 'regulated_class': 'alcohol'}]
    body, _ = await report('woocommerce', fixture('woocommerce_taxed.json'), '501',
                           [stock_line({'product_id': 1})], catalogue)
    assert body['kind'] == 'sale' and body['store_platform'] == 'woocommerce' and body['order_id'] == '501'
    assert body['paid_at'] == '2026-11-03T12:05:00Z' and body['currency'] == 'USD'
    assert body['ship_to'] == {'country': 'US', 'state': 'TX', 'county': None, 'city': 'Austin', 'postal_code': '78701'}
    assert body['lines'] == [{'line_id': '11', 'sku': 'stock', 'catalogue_id': 'stock', 'regulated_class': 'alcohol',
                              'quantity': 2, 'net_amount': '20.00', 'tax_charged': '1.65', 'tax_lines': [
                                  {'name': 'Texas State', 'rate': '0.0625', 'amount': '1.25'},
                                  {'name': 'Austin City', 'rate': '0.02', 'amount': '0.40'}]}]
    assert body['shipping'] == {'net_amount': '5.00', 'tax_charged': '0.41'}
    assert body['fees'] == [{'name': 'Handling', 'net_amount': '2.00', 'tax_charged': '0.17'}]
    assert (body['tax_total'], body['order_total'], body['reconciliation']) == ('2.23', '29.23', 'matched')


@pytest.mark.asyncio
async def test_woocommerce_tax_exempt_order_uses_billing_place_without_catalogue_class():
    body, _ = await report('woocommerce', fixture('woocommerce_exempt.json'), '502',
                           [stock_line({'product_id': 1})], [{'sku': 'stock'}])
    assert body['ship_to'] == {'country': 'US', 'state': 'OR', 'county': None, 'city': 'Portland', 'postal_code': '97201'}
    assert [(line['tax_charged'], line['tax_lines'], line['regulated_class']) for line in body['lines']] == [('0.00', [], None)]
    assert body['shipping'] == {'net_amount': '0.00', 'tax_charged': '0.00'} and body['fees'] == []
    assert (body['tax_total'], body['order_total'], body['reconciliation']) == ('0.00', '20.00', 'matched')


@pytest.mark.asyncio
async def test_shopify_multi_jurisdiction_lines_discounts_shipping_tax_and_fee():
    lines = [stock_line({'variant_id': 'gid://shopify/ProductVariant/1'}),
             {'id': 'li_located', 'product_id': 'located', 'kind': 'locate', 'title': 'Located item', 'quantity': 1}]
    body, seen = await report('shopify', fixture('shopify_multi_jurisdiction.json'), 'gid://shopify/Order/7001', lines)
    assert len(seen) == 1
    assert body['paid_at'] == '2026-11-03T12:07:30Z'  # The successful capture, not the order time.
    assert body['ship_to'] == {'country': 'US', 'state': 'CO', 'county': None, 'city': 'Denver', 'postal_code': '80202'}
    first, located = body['lines']
    assert (first['catalogue_id'], first['net_amount'], first['tax_charged']) == ('stock', '90.00', '7.93')
    assert [(t['name'], t['rate'], t['amount']) for t in first['tax_lines']] == [
        ('Colorado State Tax', '0.029', '2.61'), ('Denver City Tax', '0.0481', '4.33'),
        ('RTD Special District Tax', '0.01', '0.90'), ('Cultural Facilities District Tax', '0.001', '0.09')]
    assert (located['catalogue_id'], located['sku'], located['net_amount'], located['tax_charged']) == ('located', None, '30.00', '2.64')
    assert body['shipping'] == {'net_amount': '10.00', 'tax_charged': '0.29'}
    assert body['fees'] == [{'name': 'Retail Delivery Fee', 'net_amount': '0.29', 'tax_charged': '0.00'}]
    assert (body['tax_total'], body['order_total'], body['reconciliation']) == ('10.86', '141.15', 'matched')


@pytest.mark.asyncio
async def test_shopify_taxes_included_amounts_are_split_into_net_and_tax():
    data = fixture('shopify_multi_jurisdiction.json')
    data['taxesIncluded'] = True
    for item in data['lineItems']['nodes']:
        gross = sum(float(t['priceSet']['shopMoney']['amount']) for t in item['taxLines'])
        item['originalTotalSet']['shopMoney']['amount'] = '%.2f' % (float(item['originalTotalSet']['shopMoney']['amount']) + gross)
    data['shippingLines']['nodes'][0]['discountedPriceSet']['shopMoney']['amount'] = '10.29'
    body, _ = await report('shopify', data, data['id'], [])
    assert [line['net_amount'] for line in body['lines']] == ['90.00', '30.00']
    assert body['shipping'] == {'net_amount': '10.00', 'tax_charged': '0.29'}
    assert body['lines'][0]['catalogue_id'] == 'store:gid://shopify/ProductVariant/1'
    assert body['reconciliation'] == 'matched'


@pytest.mark.asyncio
async def test_bigcommerce_taxed_order_with_handling_fee_discount_and_custom_line():
    lines = [{'id': 'li_custom', 'product_id': 'located', 'kind': 'locate', 'title': 'Located item', 'quantity': 2},
             stock_line({'product_id': 1, 'variant_id': 5}, sku='stock-bc')]
    body, seen = await report('bigcommerce', fixture('bigcommerce_taxed.json'), '120', lines,
                              [{'sku': 'located', 'regulated_class': 'tobacco'}])
    assert {path for _, path, _ in seen} == {'/stores/abc123/v2/orders/120', '/stores/abc123/v2/orders/120/products',
        '/stores/abc123/v2/orders/120/shipping_addresses', '/stores/abc123/v2/orders/120/taxes',
        '/stores/abc123/v3/orders/120/transactions'}
    assert ('GET', '/stores/abc123/v2/orders/120/taxes', {'details': 'true'}) in seen
    assert body['paid_at'] == '2026-11-03T12:09:00Z'
    assert body['ship_to'] == {'country': 'US', 'state': 'Texas', 'county': None, 'city': 'Austin', 'postal_code': '78701'}
    stock, custom = body['lines']
    assert (stock['catalogue_id'], stock['regulated_class'], stock['net_amount'], stock['tax_charged']) == ('stock-bc', None, '40.00', '3.30')
    assert (custom['catalogue_id'], custom['regulated_class'], custom['net_amount'], custom['tax_charged']) == ('located', 'tobacco', '20.50', '1.69')
    assert custom['tax_lines'] == [{'name': 'Texas State', 'rate': '0.0625', 'amount': '1.28'},
                                   {'name': 'Austin Local', 'rate': '0.02', 'amount': '0.41'}]
    assert body['shipping'] == {'net_amount': '8.00', 'tax_charged': '0.66'}
    assert body['fees'] == [{'name': 'handling', 'net_amount': '1.00', 'tax_charged': '0.08'},
                            {'name': 'Card surcharge', 'net_amount': '1.50', 'tax_charged': '0.00'}]
    assert (body['tax_total'], body['order_total'], body['reconciliation']) == ('5.73', '76.73', 'matched')


@pytest.mark.asyncio
async def test_rounding_within_platform_cents_is_matched():
    body, _ = await report('woocommerce', fixture('woocommerce_rounding.json'), '503', [])
    assert [line['tax_charged'] for line in body['lines']] == ['0.27'] * 3
    assert [line['tax_lines'][0]['amount'] for line in body['lines']] == ['0.27'] * 3
    assert (body['tax_total'], body['order_total'], body['reconciliation']) == ('0.82', '10.81', 'matched')
    assert body['lines'][0]['catalogue_id'] == 'store:10'


@pytest.mark.asyncio
@pytest.mark.parametrize('name,kind,order_id,path', [
    ('woocommerce_taxed.json', 'woocommerce', '501', ('total',)),
    ('woocommerce_rounding.json', 'woocommerce', '503', ('total_tax',)),
    ('shopify_multi_jurisdiction.json', 'shopify', 'gid://shopify/Order/7001', ('totalPriceSet', 'shopMoney', 'amount')),
    ('bigcommerce_taxed.json', 'bigcommerce', '120', ('order', 'total_inc_tax'))])
async def test_totals_that_do_not_reconcile_are_flagged_mismatch(name, kind, order_id, path):
    data = fixture(name)
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = str(float(target[path[-1]]) + 5)
    body, _ = await report(kind, data, order_id, [])
    assert body['reconciliation'] == 'mismatch' and set(body) == CONTRACT


# End to end through the existing signed paid-order webhook and a Tank fake.

class Woo:
    def __init__(self):
        self.orders = {}

    def __call__(self, request):
        data = json.loads(request.content) if request.content else None
        route = request.url.path.removeprefix('/wp-json/wc/v3')
        if route == '/products' and request.method == 'GET':
            return httpx.Response(200, json=[{'id': 9, 'sku': 'tervory-rig-line'}])
        if route == '/products/1':
            return httpx.Response(200, json={'id': 1, 'sku': 'stock', 'price': '10.00', 'stock_status': 'instock', 'stock_quantity': 5})
        if route == '/orders' and request.method == 'POST':
            order = {'id': 501, **data, 'date_paid': None, 'total': '20.00',
                     'payment_url': 'https://store.example/checkout/order-pay/501/'}
            self.orders['501'] = order
            return httpx.Response(201, json=order)
        if route == '/orders/501':
            return httpx.Response(200, json=self.orders['501'])
        raise AssertionError((request.method, route))

    def pay(self, line_id):
        recorded = fixture('woocommerce_taxed.json')
        recorded['line_items'][0]['meta_data'] = [{'key': '_tervory_line_id', 'value': line_id}]
        self.orders['501'].update(recorded)


class Tank:
    """Answers like Tank: 404 until the route exists; it dedupes on idempotency_key."""
    def __init__(self, statuses):
        self.statuses, self.bodies, self.seen = list(statuses), [], {}

    def __call__(self, request):
        assert request.url.path == '/v1/access/tax/orders' and request.headers['x-tank-key'] == 'offline-room-key'
        body = json.loads(request.content)
        self.bodies.append(body)
        status = self.statuses.pop(0) if self.statuses else 200
        if status == 'lost':
            self.seen.setdefault(body['idempotency_key'], body)
            raise httpx.ReadTimeout('offline lost response')
        if status != 200:
            return httpx.Response(status, json={'detail': 'Not Found'})
        duplicate = body['idempotency_key'] in self.seen
        self.seen.setdefault(body['idempotency_key'], body)
        return httpx.Response(200, json={'accepted': True, 'duplicate': duplicate})


def signed(raw):
    return {'x-wc-webhook-signature': base64.b64encode(hmac.digest(HOOK.encode(), raw, 'sha256')).decode()}


def key_packet(monkeypatch, tenant=TENANT, store='store.example', **overrides):
    # Exercise Tank's actual AES-GCM envelope writer.
    import importlib.util
    vault_path = ROOT / 'tank/vault.py'
    if not vault_path.exists():
        vault_path = Path(os.environ['TANK_SOURCE_DIR']) / 'tank/vault.py'
    spec = importlib.util.spec_from_file_location('rig_test_vault', vault_path)
    vault = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vault)
    encoded = base64.urlsafe_b64encode(bytes(range(32))).decode()
    monkeypatch.setenv('ACCESS_BROWSER_KEY_RIG', base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode())
    payload = dict(tenant_id=tenant, store_id=store, key_id=str(uuid4()), generation=1, key=encoded,
                   at=int(time.time()), nonce=str(uuid4()))
    payload.update(overrides)
    sealed = vault.seal(payload, 'access:browser:rig:tax-order-report', key_name='ACCESS_BROWSER_KEY_RIG')
    return payload, {'sealed': sealed}


async def paid_cart(monkeypatch, *, regulated=None, keyed=True):
    store, fake = MemoryStore(), Woo()
    await store.put_retailer(TENANT, 'invented-us-store', None, None)
    product = {'sku': 'stock', 'name': 'Stock item', 'price': '10', 'currency': 'USD', 'active': True,
               'brand': 'Invented', 'category': 'Parts', 'image_url': '', 'attributes': {}}
    if regulated:
        product['regulated_class'] = regulated
    await store.upsert_product(TENANT, product)
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake))

    async def platforms(tenant, config):
        return Platform(client, config, CREDS)
    clock = [NOW]
    cart = Cart(Service(store), platforms, clock=lambda: clock[0])
    await cart.set_group_site(TENANT, True, founder=True)
    await cart.connect(TENANT, {'mode': 'cart', 'region': 'US', 'delivery': {'ship_days': 2}, 'platform': 'woocommerce',
                                'site': 'https://store.example', 'vault_name': 'store-platform',
                                'products': {'stock': {'product_id': 1}}})
    if keyed:
        _, packet = key_packet(monkeypatch)
        assert await tax_keys.receive(cart.rows, TENANT, packet['sealed']) == 204
    line = (await cart.add(TENANT, SESSION, 'stock', 2))['lines'][0]
    checkout = await cart.checkout(TENANT, SESSION)
    fake.pay(line['id'])
    return cart, client, checkout, clock


def tank_client(handler):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return http, TankClient('https://tank.example', 'offline-room-key', 'rig', http)


async def queued(cart):
    return await cart.rows.prefixed(TENANT, tax_reports.PREFIX)


@pytest.mark.asyncio
async def test_setting_off_queues_nothing_and_calls_nothing(monkeypatch):
    monkeypatch.delenv(tax_reports.SETTING, raising=False)
    cart, client, checkout, _ = await paid_cart(monkeypatch)
    calls = []
    http, tank = tank_client(lambda request: calls.append(request) or httpx.Response(200, json={}))
    try:
        raw = b'{"id":501}'
        assert await cart.webhook(TENANT, raw, signed(raw)) == {'accepted': True, 'matched': 1}
        assert (await cart.rows.get(TENANT, checkout['id']))['state'] == 'placed'
        assert await queued(cart) == []
        from rigbox import cart_runtime
        service = cart.service
        task = cart_runtime.install(service, client, tank)
        await asyncio.sleep(0.05)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert calls == []
    finally:
        await client.aclose()
        await http.aclose()


@pytest.mark.asyncio
async def test_paid_webhook_holds_alcohol_and_queues_once_then_404_then_success(monkeypatch, caplog):
    monkeypatch.setenv(tax_reports.SETTING, '1')
    caplog.set_level(logging.DEBUG)
    cart, client, checkout, clock = await paid_cart(monkeypatch, regulated='alcohol')
    fake_tank = Tank([404])
    http, tank = tank_client(fake_tank)
    try:
        raw = b'{"id":501}'
        await cart.webhook(TENANT, raw, signed(raw))
        await cart.webhook(TENANT, raw, signed(raw))  # Store retries the same webhook.
        order = await cart.rows.get(TENANT, checkout['id'])
        assert order['state'] == 'held_jurisdiction_check'
        assert order['jurisdiction']['status'] == 'pending'
        assert order['lines'][0]['regulated_class'] == 'alcohol'
        assert all(not line.get('fulfilment_state') for line in order['lines'])
        jobs = await queued(cart)
        assert len(jobs) == 1 and jobs[0]['report'] is None and fake_tank.bodies == []
        assert await cart.store.commerce_config(OTHER) == {'mode': 'quote'} and await cart.rows.prefixed(OTHER, 'tx_') == []

        assert await tax_reports.drain(cart, tank, TENANT, now=clock[0]) == {'sent': 0, 'waiting': 1}
        (first,) = await queued(cart)
        assert first['attempts'] == 1 and first['last_error'] == 'tank_unavailable' and first['report'] is not None
        assert await tax_reports.drain(cart, tank, TENANT, now=clock[0] + timedelta(seconds=29)) == {'sent': 0, 'waiting': 1}
        assert len(fake_tank.bodies) == 1  # Backoff: no call before the next attempt time.

        assert await tax_reports.drain(cart, tank, TENANT, now=clock[0] + timedelta(seconds=30)) == {'sent': 1, 'waiting': 0}
        assert await queued(cart) == []
        sent = fake_tank.bodies[-1]
        assert fake_tank.bodies[0] == sent and set(sent) == CONTRACT
        assert sent['kind'] == 'sale' and sent['order_id'] == '501' and sent['reconciliation'] == 'matched'
        assert sent['lines'][0]['catalogue_id'] == 'stock' and sent['lines'][0]['regulated_class'] == 'alcohol'
        assert sent['idempotency_key'] == tax_reports.idempotency_key(TENANT, 'woocommerce', '501')
        assert 'tenant' not in json.dumps(sent)
        text = json.dumps(fake_tank.bodies) + caplog.text + json.dumps(await queued(cart))
        for value in PERSONAL:
            assert value not in text
    finally:
        await client.aclose()
        await http.aclose()


@pytest.mark.asyncio
async def test_lost_answer_is_resent_with_the_same_key_and_body(monkeypatch):
    monkeypatch.setenv(tax_reports.SETTING, 'on')
    cart, client, _, clock = await paid_cart(monkeypatch)
    fake_tank = Tank(['lost'])
    http, tank = tank_client(fake_tank)
    try:
        raw = b'{"id":501}'
        await cart.webhook(TENANT, raw, signed(raw))
        await tax_reports.drain(cart, tank, TENANT, now=clock[0])
        assert len(await queued(cart)) == 1
        await tax_reports.drain(cart, tank, TENANT, now=clock[0] + timedelta(hours=1))
        assert await queued(cart) == []
        first, second = fake_tank.bodies
        assert first == second and len(fake_tank.seen) == 1
        assert tax_reports.idempotency_key(TENANT, 'woocommerce', '501') != tax_reports.idempotency_key(OTHER, 'woocommerce', '501')
        assert tax_reports.idempotency_key(TENANT, 'woocommerce', '501', 'refund') != first['idempotency_key']
    finally:
        await client.aclose()
        await http.aclose()


@pytest.mark.asyncio
async def test_unconfigured_tank_keeps_reports_and_queue_is_capped_oldest_first(monkeypatch, caplog):
    monkeypatch.setenv(tax_reports.SETTING, '1')
    monkeypatch.setattr(tax_reports, 'CAP', 3)
    cart, client, _, clock = await paid_cart(monkeypatch)
    try:
        raw = b'{"id":501}'
        await cart.webhook(TENANT, raw, signed(raw))
        unset = TankClient('https://tank.example', '', 'rig', client)
        await tax_reports.drain(cart, unset, TENANT, now=clock[0])
        await tax_reports.drain(cart, None, TENANT, now=clock[0] + timedelta(hours=2))
        (kept,) = await queued(cart)
        assert kept['attempts'] == 2 and kept['last_error'] == 'not_configured'
        assert tax_reports._delay(1) == 30 and tax_reports._delay(2) == 60 and tax_reports._delay(30) == 3600
        for index in range(4):
            row = copy.deepcopy(kept)
            row.update(id='tx_extra' + str(index), queued_at=(NOW + timedelta(minutes=index + 1)).isoformat(),
                       next_at=(NOW + timedelta(days=1)).isoformat())
            await cart.rows.put(TENANT, row['id'], row)
        await tax_reports.drain(cart, None, TENANT, now=clock[0] + timedelta(hours=3))
        assert sorted(job['id'] for job in await queued(cart)) == ['tx_extra1', 'tx_extra2', 'tx_extra3']
        assert '2 oldest reports dropped' in caplog.text
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_queue_failure_never_blocks_payment_or_fulfilment(monkeypatch):
    monkeypatch.setenv(tax_reports.SETTING, '1')
    cart, client, checkout, _ = await paid_cart(monkeypatch)
    try:
        real = cart.rows.put

        async def put(self, tenant, identity, data):
            if identity.startswith('tx_'):
                raise RuntimeError('offline queue write failure')
            return await real(tenant, identity, data)
        monkeypatch.setattr(type(cart.rows), 'put', put)
        raw = b'{"id":501}'
        assert await cart.webhook(TENANT, raw, signed(raw)) == {'accepted': True, 'matched': 1}
        assert (await cart.rows.get(TENANT, checkout['id']))['state'] == 'placed'
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_setting_on_runs_the_tax_worker_beside_the_cart_sweep(monkeypatch):
    from rigbox import cart_runtime
    monkeypatch.setenv(tax_reports.SETTING, '1')
    started = []

    async def worker(service, tank):
        started.append(tank)
        await asyncio.sleep(3600)
    monkeypatch.setattr(tax_reports, 'worker', worker)
    service = Service(MemoryStore())
    task = cart_runtime.install(service, None, 'tank-client')
    await asyncio.sleep(0.05)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert started == ['tank-client']


@pytest.mark.asyncio
async def test_postgres_queue_rows_share_the_paid_transaction_and_tenant_rls():
    import os
    from urllib.parse import urlsplit, urlunsplit
    from uuid import uuid4
    import asyncpg
    from chassis.tenant_db import TenantPool, tenant_scope
    from rigbox.cart_store import CartStore
    from rigbox.store import PgStore
    url = os.environ['RIG_TEST_DATABASE_URL']  # scripts/run_tests.py requires a loopback throwaway database.
    parts = urlsplit(url)
    name = 'rig_tax_' + uuid4().hex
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
        async with owner.acquire() as conn:
            await conn.execute((ROOT / 'db/migrations/tenant_rls/agent_rig.sql').read_text())
            await conn.execute(f'GRANT USAGE ON SCHEMA agent_rig TO "{role}"')
            await conn.execute(f'GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA agent_rig TO "{role}"')
        raw = await asyncpg.create_pool(dsn(name, role), min_size=1, max_size=2)
        rows = CartStore(PgStore(TenantPool(raw)))
        paid = {'id': 'co_paid', 'state': 'paid_pending', 'paid_order_id': '501'}
        with tenant_scope(TENANT):
            async with rows.lock(TENANT, 'co_paid') as locked:
                await locked.put(TENANT, 'co_paid', paid)
                await tax_reports.enqueue(locked, TENANT, paid, 'woocommerce', now=NOW)
                await tax_reports.enqueue(locked, TENANT, paid, 'woocommerce', now=NOW)
            (job,) = await rows.prefixed(TENANT, tax_reports.PREFIX)
            assert job['idempotency_key'] == tax_reports.idempotency_key(TENANT, 'woocommerce', '501')
            assert [row['id'] for row in await rows.checkouts(TENANT)] == ['co_paid']
            broken = {**paid, 'id': 'co_broken', 'paid_order_id': None}

            class Failing(CartStore):
                async def put(self, tenant, identity, data):
                    if identity.startswith('tx_'):
                        await self.conn.execute('SELECT 1/0')
                    return await super().put(tenant, identity, data)
            async with rows.lock(TENANT, 'co_broken') as locked:
                await locked.put(TENANT, 'co_broken', broken)
                failing = Failing(locked.store, locked.conn)
                await tax_reports.enqueue(failing, TENANT, {**broken, 'paid_order_id': '502'}, 'woocommerce', now=NOW)
            assert (await rows.get(TENANT, 'co_broken'))['state'] == 'paid_pending'  # The savepoint kept the payment.
            assert len(await rows.prefixed(TENANT, tax_reports.PREFIX)) == 1
        with tenant_scope(OTHER):
            assert await rows.prefixed(TENANT, tax_reports.PREFIX) == []
        with tenant_scope(TENANT):
            await rows.delete(TENANT, job['id'])
            assert await rows.prefixed(TENANT, tax_reports.PREFIX) == []
    finally:
        if raw is not None:
            await raw.close()
        if owner is not None:
            await owner.close()
        await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await admin.execute(f'DROP ROLE IF EXISTS "{role}"')
        await admin.close()


def test_tax_signing_fixed_vector():
    actual = tax_keys.signature(bytes(range(32)), '00000000-0000-0000-0000-000000000001',
                                '00000000-0000-0000-0000-000000000002', '2026-11-26T19:36:00Z',
                                '00000000-0000-0000-0000-000000000003', b'{}')
    assert actual == '710nGoapFlPYGVpi6IjkXcrnAcIY2r06UeK7c54I8-0'


@pytest.mark.asyncio
async def test_tax_key_corridor_and_generation_order(monkeypatch, caplog):
    from rigbox.cart_store import CartStore
    from rigbox.retailer_server import create_retailer_app
    from app import app as public
    from rigbox.rooms import PREFIX
    path = '/internal/tax/order-report-key'
    room = Service(MemoryStore())
    private = create_retailer_app(room)
    data, packet = key_packet(monkeypatch)
    monkeypatch.setenv('TANK_KEY', 'offline-room-key')
    monkeypatch.setenv('RIG_ROOM_TENANT', TENANT)
    headers = {'x-tank-key': 'offline-room-key'}
    url = path + '?tenant_id=' + TENANT
    rows = CartStore(room.store)
    caplog.set_level(logging.DEBUG)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=public), base_url='http://rig') as client:
        for route in (url, PREFIX + TENANT + url):
            assert (await client.post(route, json=packet, headers=headers)).status_code == 404
    from fastapi import FastAPI
    isolated_room = FastAPI()
    isolated_room.state.rig = room
    tax_keys.mount_store_room(isolated_room)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=isolated_room),
                                 base_url=f'http://rig-room-{TENANT}:8000') as direct:
        assert (await direct.post(url, json=packet, headers={**headers, 'forwarded': 'gateway'})).status_code == 404
        assert (await direct.post(url, json=packet, headers=headers)).status_code == 204
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=private), base_url='http://room') as client:
        assert (await client.post(url, json=packet)).status_code == 401
        assert (await client.post(url, json=data, headers=headers)).status_code == 400
        assert (await client.post(url, json={'sealed': 'invalid'}, headers=headers)).status_code == 403
        _, foreign = key_packet(monkeypatch, tenant=OTHER)
        assert (await client.post(url, json=foreign, headers=headers)).status_code == 403
        assert (await client.post(path + '?tenant_id=' + OTHER, json=foreign, headers=headers)).status_code == 403
        _, stale = key_packet(monkeypatch, at=int(time.time()) - 90)
        assert (await client.post(url, json=stale, headers=headers)).status_code == 403

        async def accepted(packet):
            result = await client.post(url, json=packet, headers=headers)
            assert result.status_code == 204 and result.content == b''

        await accepted(packet)
        await accepted(packet)
        identity = tax_keys.key_row(data['store_id'])
        persisted = await rows.get(TENANT, identity)
        assert data['key'] not in json.dumps(persisted) and persisted['sealed'] == packet['sealed']
        assert await rows.get(OTHER, identity) is None
        for tenant, store in ((OTHER, data['store_id']), (TENANT, 'different-store')):
            with pytest.raises(ValueError):
                tax_keys.signing_key(persisted, tenant, store)
        newer, rotated = key_packet(monkeypatch, generation=2)
        await accepted(rotated)
        assert (await client.post(url, json=packet, headers=headers)).status_code == 409
        _, revoke = key_packet(monkeypatch, action='revoke', key_id=data['key_id'], key=None)
        await accepted(revoke)
        assert (await rows.get(TENANT, identity))['key_id'] == newer['key_id']
        _, revoke = key_packet(monkeypatch, action='revoke', key_id=newer['key_id'], key=None)
        await accepted(revoke)
        await accepted(revoke)
        assert 'sealed' not in await rows.get(TENANT, identity)
        assert (await client.post(url, json=rotated, headers=headers)).status_code == 409
    assert data['key'] not in caplog.text and packet['sealed'] not in caplog.text


@pytest.mark.asyncio
async def test_signed_wire_retry_missing_revoked_and_live_product(monkeypatch):
    import hashlib
    monkeypatch.setenv(tax_reports.SETTING, 'on')
    cart, client, _, clock = await paid_cart(monkeypatch, keyed=False)
    data, packet = key_packet(monkeypatch)
    requests = []

    def receive(request):
        fields = [request.headers['x-tervory-' + name] for name in ('tenant', 'key-id', 'timestamp', 'nonce')]
        assert fields[:2] == [TENANT, data['key_id']]
        assert datetime.fromisoformat(fields[2]).utcoffset() == timedelta(0)
        assert request.headers['x-tank-key'] == 'offline-room-key'
        digest = hashlib.sha256(request.content).hexdigest()
        mac = hmac.digest(base64.urlsafe_b64decode(data['key']), '\n'.join([*fields, digest]).encode(), 'sha256')
        assert request.headers['x-tervory-signature'] == base64.urlsafe_b64encode(mac).decode().rstrip('=')
        requests.append((fields[3], request.content))
        return httpx.Response(503 if len(requests) == 1 else 200, json={'accepted': True})

    http, tank = tank_client(receive)

    async def drain():
        clock[0] += timedelta(hours=1)
        return await tax_reports.drain(cart, tank, TENANT, now=clock[0])

    try:
        raw = b'{"id":501}'
        await cart.webhook(TENANT, raw, signed(raw))
        _, different_packet = key_packet(monkeypatch, store='different-store')
        assert await tax_keys.receive(cart.rows, TENANT, different_packet['sealed']) == 204
        assert await drain() == {'sent': 0, 'waiting': 1} and requests == []
        assert len(await queued(cart)) == 1
        assert await tax_keys.receive(cart.rows, TENANT, packet['sealed']) == 204
        assert await drain() == {'sent': 0, 'waiting': 1} and len(requests) == 1
        _, revoke = key_packet(monkeypatch, key_id=data['key_id'], action='revoke', key=None)
        assert await tax_keys.receive(cart.rows, TENANT, revoke['sealed']) == 204
        assert await drain() == {'sent': 0, 'waiting': 1} and len(requests) == 1
        data, rotated = key_packet(monkeypatch, generation=2)
        assert await tax_keys.receive(cart.rows, TENANT, rotated['sealed']) == 204
        with pytest.raises(tax_reports.TaxReportError):
            await tax_reports.live_proof(cart, TENANT, 'store.example')
        assert await drain() == {'sent': 1, 'waiting': 0}
        assert requests[0][0] != requests[1][0] and requests[0][1] == requests[1][1]
        assert await queued(cart) == []
        from fastapi import FastAPI
        from rigbox.api import mount
        from rigbox.cart_api import mount as mount_cart
        proof_app = FastAPI()
        mount(proof_app)
        mount_cart(proof_app)
        proof_app.state.rig = cart.service
        cart.service.cart = cart
        monkeypatch.setenv('RIG_ADMIN_KEY', 'offline-admin')
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=proof_app), base_url='http://room') as admin:
            path = '/v1/rig/admin/commerce/tax-proof'
            args = {'tenant_id': TENANT, 'site': 'store.example'}
            headers = {'x-rig-key': 'offline-admin'}
            assert (await admin.get(path, params=args)).status_code == 401
            for mismatch in ({'tenant_id': OTHER}, {'site': 'other.example'}):
                assert (await admin.get(path, params={**args, **mismatch}, headers=headers)).status_code == 409
            proof = await admin.get(path, params=args, headers=headers)
            assert proof.status_code == 200 and proof.headers['cache-control'] == 'no-store'
            assert proof.json() == {'verified': True, 'tenant_id': TENANT, 'site': 'https://store.example'}
    finally:
        await http.aclose()
        await client.aclose()


@pytest.mark.asyncio
async def test_same_order_number_in_two_stores_and_existing_queue_rows():
    from rigbox.cart_store import CartStore
    rows = CartStore(MemoryStore())
    first = {'id': 'co_first', 'paid_order_id': '501'}
    await tax_reports.enqueue(rows, TENANT, first, 'woocommerce', now=NOW)
    for checkout, store in [('co_first', 'one'), ('co_second', 'two'), ('co_third', 'three')]:
        order = {**first, 'id': checkout, 'config': {'store_id': store}}
        await tax_reports.enqueue(rows, TENANT, order, 'woocommerce', now=NOW)
        await tax_reports.enqueue(rows, TENANT, order, 'woocommerce', now=NOW)
    jobs = await rows.prefixed(TENANT, tax_reports.PREFIX)
    assert sorted(job['checkout_id'] for job in jobs) == ['co_first', 'co_second', 'co_third']


@pytest.mark.asyncio
async def test_delayed_jobs_do_not_block_another_stores_due_report(monkeypatch):
    from rigbox.cart_store import CartStore
    from types import SimpleNamespace
    cart = SimpleNamespace(rows=CartStore(MemoryStore()))
    monkeypatch.setattr(tax_reports, 'BATCH', 1)
    base = {'queued_at': NOW.isoformat(), 'next_at': NOW.isoformat(), 'attempts': 0}
    await cart.rows.put(TENANT, 'tx_1', {**base, 'id': 'tx_1', 'next_at': (NOW + timedelta(hours=1)).isoformat()})
    await cart.rows.put(TENANT, 'tx_2', {**base, 'id': 'tx_2'})

    async def deliver(cart, tank, tenant, job):
        assert tenant == TENANT and job['id'] == 'tx_2'

    monkeypatch.setattr(tax_reports, 'deliver', deliver)
    assert await tax_reports.drain(cart, None, TENANT, now=NOW) == {'sent': 1, 'waiting': 1}
    assert [job['id'] for job in await queued(cart)] == ['tx_1']
