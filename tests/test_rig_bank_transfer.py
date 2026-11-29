"""Pay by bank transfer: unpaid store order, awaiting_payment hold and Tank's signed events.

Offline only: protocol fakes for the store platform and for Tank. No money moves anywhere.
"""
import base64
import hmac
import importlib.util
import json
import os
import time
from contextlib import aclosing
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

import test_rig_cart as base
from rigbox import bank_transfer, jurisdiction, tax_keys
from rigbox.cart_api import action, commerce_operation
from rigbox.commerce import CommerceError

TENANT = base.TENANT
BUYER = {'email': 'buyer@example.invalid'}
KEY = bytes(range(32))


def vault():
    path = base.ROOT / 'tank/vault.py'
    if not path.exists():
        path = Path(os.environ['TANK_SOURCE_DIR']) / 'tank/vault.py'
    spec = importlib.util.spec_from_file_location('rig_bank_vault', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BankWoo(base.Woo):
    """WooCommerce REST v3: an on-hold order (set_paid false), then processing + set_paid."""

    def __call__(self, request):
        data = json.loads(request.content) if request.content else None
        route = request.url.path.removeprefix('/wp-json/wc/v3')
        if route == '/orders' and request.method == 'POST' and data['status'] == 'on-hold':
            self.calls.append((request.method, request.url.path, data))
            assert data['set_paid'] is False and data['billing'] == {'email': BUYER['email']}
            order_id = len(self.orders) + 1
            total = sum(Decimal(line['total']) for line in data['line_items'])
            order = {'id': order_id, 'number': str(order_id), **data, 'date_paid': None, 'total': str(total + 5),
                     'shipping_total': '5.00', 'total_tax': '0.00', 'discount_total': '0.00'}
            self.orders[str(order_id)] = order
            return httpx.Response(201, json=order)
        if route.startswith('/orders/') and request.method == 'PUT' and data.get('set_paid'):
            self.calls.append((request.method, request.url.path, data))
            order = self.orders[route.split('/')[-1]]
            order.update(status=data['status'], date_paid=base.NOW.isoformat())
            return httpx.Response(200, json=order)
        return super().__call__(request)


class Tank:
    """Tank's bank-transfer routes as a protocol fake: verifies the store's signature."""

    def __init__(self):
        self.available, self.invoices, self.nonces, self.down = True, {}, set(), False

    def __call__(self, request):
        assert request.headers['x-tank-key'] == 'offline-tank-key'
        fields = [request.headers['x-tervory-' + n] for n in ('tenant', 'key-id', 'timestamp', 'nonce')]
        expected = tax_keys.signature(KEY, *fields, request.content)
        assert hmac.compare_digest(expected, request.headers['x-tervory-signature']) and fields[0] == TENANT
        assert fields[3] not in self.nonces
        self.nonces.add(fields[3])
        if self.down:
            return httpx.Response(503)
        if request.url.path.endswith('/availability'):
            return httpx.Response(200, json={'available': self.available})
        body = json.loads(request.content)
        assert set(body) == {'order_id', 'order_number', 'platform', 'lines', 'totals', 'currency', 'buyer_email'}
        invoice = self.invoices.setdefault(body['order_id'], {
            'invoice_id': str(uuid4()), 'order_id': body['order_id'], 'payment_reference': 'AB12CD34E5',
            'amount': body['totals']['total'], 'currency': body['currency'], 'status': 'open',
            'due_at': '2026-11-08T12:00:00Z', 'sent': True, 'body': body})
        return httpx.Response(200, json={k: v for k, v in invoice.items() if k != 'body'})


async def bank_cart(monkeypatch, *, regulated=None):
    cart, shop, config, calls, clock, client = await base.setup(monkeypatch)
    shop.__class__ = BankWoo
    tank = Tank()
    cart.tank = SimpleNamespace(_http=httpx.AsyncClient(transport=httpx.MockTransport(tank)),
                                _base='https://tank.invalid', _api_key='offline-tank-key')
    monkeypatch.setenv('ACCESS_BROWSER_KEY_RIG', base64.urlsafe_b64encode(bytes(reversed(range(32)))).decode())
    key_id = str(uuid4())
    payload = dict(tenant_id=TENANT, store_id='store.example', key_id=key_id, generation=1,
                   key=base64.urlsafe_b64encode(KEY).decode(), at=int(time.time()), nonce=str(uuid4()))
    sealed = vault().seal(payload, 'access:browser:rig:bank-transfer', key_name='ACCESS_BROWSER_KEY_RIG')
    assert await tax_keys.receive(cart.rows, TENANT, sealed, context=bank_transfer.KEY_CONTEXT,
                                  row_name=bank_transfer.key_row) == 204
    if regulated:
        row = next(p for p in await cart.store.products(TENANT) if p['sku'] == 'located')
        await cart.store.upsert_product(TENANT, {**row, **regulated})
    published = []

    async def paid(tenant, checkout, row):
        published.append(('paid', checkout, row['state']))

    async def expired(tenant, checkout, row):
        published.append(('expired', checkout, row['state']))

    cart.bank_paid, cart.bank_expired = paid, expired
    return SimpleNamespace(cart=cart, shop=shop, calls=calls, clock=clock, client=client, tank=tank,
                           key_id=key_id, published=published)


def event(t, kind, order_id, invoice, **changes):
    body = {'kind': kind, 'order_id': order_id, 'invoice_id': invoice['invoice_id'],
            'payment_reference': invoice['payment_reference'], 'amount': invoice['amount'], 'currency': 'USD',
            'at': '2026-11-03T12:00:00Z', 'idempotency_key': f"bank-{kind}-{invoice['invoice_id']}"}
    body.update(changes)
    return json.dumps(body, separators=(',', ':'), sort_keys=True).encode()


def signed(t, raw, *, key=KEY, tenant=TENANT, key_id=None, stamp=None, nonce=None):
    stamp = stamp or base.NOW.isoformat().replace('+00:00', 'Z')
    nonce = nonce or str(uuid4())
    key_id = key_id or t.key_id
    return {'x-tank-key': 'offline-room-key', 'x-tervory-tenant': tenant, 'x-tervory-key-id': key_id,
            'x-tervory-timestamp': stamp, 'x-tervory-nonce': nonce,
            'x-tervory-signature': tax_keys.signature(key, tenant, key_id, stamp, nonce, raw),
            'content-type': 'application/json'}


def room(t, monkeypatch):
    from fastapi import FastAPI
    monkeypatch.setenv('TANK_KEY', 'offline-room-key')
    app = FastAPI()
    app.state.rig = t.cart.service
    t.cart.service.cart = t.cart
    app.include_router(bank_transfer.router)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://room')


PATH = '/internal/bank-transfer/events?tenant_id=' + TENANT


async def ordered(t, *skus):
    for sku in skus or ('stock', 'located'):
        await t.cart.add(TENANT, base.SESSION, sku, 1)
    result = await t.cart.checkout_bank_transfer(TENANT, base.SESSION, BUYER)
    row = await t.cart.rows.get(TENANT, result['id'])
    return result, row, t.tank.invoices[row['remote']['order_id']]


@pytest.mark.asyncio
async def test_option_off_unless_tank_says_available_and_saving_only_from_store_setting(monkeypatch):
    t = await bank_cart(monkeypatch)
    async with aclosing(t.client):
        await t.cart.add(TENANT, base.SESSION, 'stock', 2)
        t.tank.available = False
        assert await action(t.cart, TENANT, 'bank-transfer', {'session': base.SESSION}) == {'available': False}
        with pytest.raises(CommerceError, match='bank_transfer_unavailable'):
            await t.cart.checkout_bank_transfer(TENANT, base.SESSION, BUYER)
        assert not t.shop.orders
        t.tank.available = True
        assert await action(t.cart, TENANT, 'bank-transfer', {'session': base.SESSION}) == {'available': True}
        assert await commerce_operation(t.cart, TENANT, 'bank-transfer-surcharge', {'percent': '3'}) == {'saved': True}
        option = await action(t.cart, TENANT, 'bank-transfer', {'session': base.SESSION})
        assert option == {'available': True, 'saving': {'amount': '0.60', 'currency': 'USD'}}
        await commerce_operation(t.cart, TENANT, 'bank-transfer-surcharge', {})
        assert 'saving' not in await action(t.cart, TENANT, 'bank-transfer', {'session': base.SESSION})
        with pytest.raises(CommerceError):
            await commerce_operation(t.cart, TENANT, 'bank-transfer-surcharge', {'percent': '-1'})
        # No room key installed for another store: never available.
        await t.cart.rows.delete(TENANT, bank_transfer.key_row('store.example'))
        assert await action(t.cart, TENANT, 'bank-transfer', {'session': base.SESSION}) == {'available': False}


@pytest.mark.asyncio
async def test_unpaid_store_order_invoice_requested_once_and_nothing_ships_while_held(monkeypatch):
    t = await bank_cart(monkeypatch)
    async with aclosing(t.client):
        result, row, invoice = await ordered(t)
        assert result['state'] == bank_transfer.STATE and result['payment'] == 'bank_transfer'
        assert result['holds'] == ['awaiting_payment'] and result['payment_reference'] == 'AB12CD34E5'
        assert 'checkout_url' not in result and not result['payment_confirmed']
        order = t.shop.orders[row['remote']['order_id']]
        assert order['status'] == 'on-hold' and order['date_paid'] is None
        assert invoice['body']['totals'] == {'subtotal': '30.00', 'shipping': '5.00', 'tax': '0.00',
                                             'discount': '0.00', 'total': '35.00'}
        assert invoice['body']['buyer_email'] == BUYER['email'] and invoice['body']['platform'] == 'woocommerce'
        assert 'buyer' not in row['bank_transfer'] and BUYER['email'] not in json.dumps(row)
        again = await t.cart.checkout_bank_transfer(TENANT, base.SESSION, BUYER)
        assert again['id'] == result['id'] and len(t.tank.invoices) == 1 and len(t.shop.orders) == 1
        with pytest.raises(CommerceError):
            await t.cart.checkout(TENANT, base.SESSION)  # the card checkout cannot replace it
        # Nothing ships: sweeps, the store window and a store webhook never release it.
        t.clock[0] += timedelta(days=3)
        for _ in range(3):
            await t.cart.sweep(TENANT)
        t.shop.orders[row['remote']['order_id']].update(status='processing', date_paid=base.NOW.isoformat())
        await t.cart.webhook(TENANT, b'{"id":1}', base.signed(b'{"id":1}'))
        current = await t.cart.rows.get(TENANT, result['id'])
        assert current['state'] == bank_transfer.STATE and not t.calls
        assert (await t.cart._fulfil(TENANT, {**current, 'state': 'paid_pending'}))['state'] == 'paid_pending'
        assert not t.calls


@pytest.mark.asyncio
async def test_invoice_retried_by_sweep_when_tank_is_down(monkeypatch):
    t = await bank_cart(monkeypatch)
    async with aclosing(t.client):
        await t.cart.add(TENANT, base.SESSION, 'stock', 1)
        original = bank_transfer.tank_call
        down = [True]

        async def flaky(cart, tenant, config, route, body):
            if route == bank_transfer.INVOICE_ROUTE and down[0]:
                raise bank_transfer.BankTransferError('tank_unavailable')
            return await original(cart, tenant, config, route, body)

        monkeypatch.setattr(bank_transfer, 'tank_call', flaky)
        result = await t.cart.checkout_bank_transfer(TENANT, base.SESSION, BUYER)
        row = await t.cart.rows.get(TENANT, result['id'])
        assert not row['bank_transfer'].get('invoice_id') and row['bank_transfer']['buyer'] == BUYER
        down[0] = False
        await t.cart.sweep(TENANT)
        assert not t.tank.invoices  # backoff
        t.clock[0] += timedelta(seconds=bank_transfer.RETRY)
        await t.cart.sweep(TENANT)
        row = await t.cart.rows.get(TENANT, result['id'])
        assert len(t.tank.invoices) == 1 and row['bank_transfer']['invoice_id'] and 'buyer' not in row['bank_transfer']


@pytest.mark.asyncio
async def test_signed_paid_event_accepted_once_marks_paid_and_releases(monkeypatch):
    t = await bank_cart(monkeypatch)
    async with aclosing(t.client), room(t, monkeypatch) as client:
        result, row, invoice = await ordered(t)
        order_id = row['remote']['order_id']
        raw = event(t, 'paid', order_id, invoice)
        assert (await client.post(PATH, content=raw)).status_code == 401  # no room key
        assert (await client.post(PATH, content=raw, headers=signed(t, raw, key=b'\x01' * 32))).status_code == 401
        assert (await client.post(PATH, content=raw, headers=signed(t, raw, key_id=str(uuid4())))).status_code == 401
        assert (await client.post(PATH, content=raw, headers=signed(t, raw, tenant=base.OTHER))).status_code in (401, 403)
        tampered = raw.replace(invoice['amount'].encode(), b'1.00')
        assert tampered != raw
        assert (await client.post(PATH, content=tampered, headers=signed(t, raw))).status_code == 401
        stale = (base.NOW - timedelta(minutes=6)).isoformat().replace('+00:00', 'Z')
        assert (await client.post(PATH, content=raw, headers=signed(t, raw, stamp=stale))).status_code == 401
        assert (await t.cart.rows.get(TENANT, result['id']))['state'] == bank_transfer.STATE
        headers = signed(t, raw)
        accepted = await client.post(PATH, content=raw, headers=headers)
        assert accepted.status_code == 200 and accepted.json()['state'] == 'placed'
        assert (await client.post(PATH, content=raw, headers=headers)).status_code == 409  # replayed nonce
        assert (await client.post(PATH, content=raw, headers=signed(t, raw))).status_code == 200  # idempotent retry
        current = await t.cart.rows.get(TENANT, result['id'])
        assert current['holds'] == {} and current['paid_order_id'] == order_id and current['state'] == 'placed'
        assert t.shop.orders[order_id]['status'] == 'processing' and t.shop.orders[order_id]['date_paid']
        assert len(t.calls) == 1 and t.published == [('paid', result['id'], 'placed')]
        puts = [c for c in t.shop.calls if c[0] == 'PUT' and c[2].get('set_paid')]
        assert len(puts) == 1
        wrong = event(t, 'paid', order_id, invoice, amount='1.00', idempotency_key='bank-paid-other')
        assert (await client.post(PATH, content=wrong, headers=signed(t, wrong))).status_code == 409


@pytest.mark.asyncio
async def test_paid_clears_only_awaiting_payment_and_another_hold_stays_with_its_owner(monkeypatch):
    t = await bank_cart(monkeypatch, regulated={'min_age': 21})
    async with aclosing(t.client), room(t, monkeypatch) as client:
        result, row, invoice = await ordered(t, 'located')
        # A second, unrelated hold reason placed by its own owner stays exactly as it is.
        async with t.cart.rows.lock(TENANT, result['id']) as rows:
            current = await rows.get(TENANT, result['id'])
            current['holds']['store_review'] = {'owner': 'store', 'held_at': base.NOW.isoformat()}
            await rows.put(TENANT, result['id'], current)
        raw = event(t, 'paid', row['remote']['order_id'], invoice)
        assert (await client.post(PATH, content=raw, headers=signed(t, raw))).status_code == 200
        current = await t.cart.rows.get(TENANT, result['id'])
        assert current['holds'] == {'store_review': {'owner': 'store', 'held_at': base.NOW.isoformat()}}
        assert current['state'] == jurisdiction.HELD and current['jurisdiction']['status'] == 'pending'
        assert not t.calls
        for _ in range(3):
            await t.cart.sweep(TENANT)
        assert not t.calls and (await t.cart.rows.get(TENANT, result['id']))['holds'] == current['holds']


@pytest.mark.asyncio
async def test_restricted_order_paid_by_bank_transfer_waits_for_its_jurisdiction_result(monkeypatch):
    t = await bank_cart(monkeypatch, regulated={'regulated_class': 'alcohol'})
    async with aclosing(t.client), room(t, monkeypatch) as client:
        result, row, invoice = await ordered(t, 'located')
        raw = event(t, 'paid', row['remote']['order_id'], invoice)
        assert (await client.post(PATH, content=raw, headers=signed(t, raw))).json()['state'] == jurisdiction.HELD
        assert not t.calls
        await jurisdiction.apply_result(t.cart, TENANT, result['id'], row['remote']['order_id'],
                                        {'status': 'passed', 'review': 'review-one'})
        assert (await t.cart.rows.get(TENANT, result['id']))['state'] == 'placed' and len(t.calls) == 1


@pytest.mark.asyncio
async def test_expired_event_cancels_in_store_releases_stock_once_and_never_pays(monkeypatch):
    t = await bank_cart(monkeypatch)
    async with aclosing(t.client), room(t, monkeypatch) as client:
        result, row, invoice = await ordered(t)
        order_id = row['remote']['order_id']
        raw = event(t, 'expired', order_id, invoice)
        assert (await client.post(PATH, content=raw, headers=signed(t, raw))).json()['state'] == 'expired'
        assert (await client.post(PATH, content=raw, headers=signed(t, raw))).status_code == 200
        assert t.shop.orders[order_id]['status'] == 'cancelled'
        cancels = [c for c in t.shop.calls if c[0] == 'PUT' and c[2] == {'status': 'cancelled'}]
        assert len(cancels) == 1 and not t.calls
        assert t.published == [('expired', result['id'], 'expired')]
        holds = t.cart.service.store.supply_state[TENANT]['holds']
        assert all(holds[line['hold_id']].get('used_at') for line in row['lines'])
        paid = event(t, 'paid', order_id, invoice)
        assert (await client.post(PATH, content=paid, headers=signed(t, paid))).status_code == 409
        assert (await t.cart.rows.get(TENANT, result['id']))['state'] == 'expired' and not t.calls


@pytest.mark.asyncio
async def test_tenant_isolation_events_for_another_tenant_never_reach_this_order(monkeypatch):
    t = await bank_cart(monkeypatch)
    async with aclosing(t.client), room(t, monkeypatch) as client:
        result, row, invoice = await ordered(t)
        raw = event(t, 'paid', row['remote']['order_id'], invoice)
        async def refuse(*args):
            raise bank_transfer.BankTransferError('private_diagnostic')
        with monkeypatch.context() as patch:
            patch.setattr(bank_transfer, 'verify', refuse)
            refused = await client.post(PATH, content=raw, headers=signed(t, raw))
            assert refused.status_code == 409 and refused.json() == {'error': {'code': 'invalid'}}
        other = '/internal/bank-transfer/events?tenant_id=' + base.OTHER
        answer = await client.post(other, content=raw, headers=signed(t, raw, tenant=base.OTHER))
        assert answer.status_code in (401, 403)
        assert (await t.cart.rows.get(TENANT, result['id']))['state'] == bank_transfer.STATE
        unknown = event(t, 'paid', 'not-this-order', invoice, idempotency_key='bank-paid-x')
        assert (await client.post(PATH, content=unknown, headers=signed(t, unknown))).status_code == 409


@pytest.mark.asyncio
async def test_platform_fields_for_shopify_and_bigcommerce(monkeypatch):
    from rigbox.commerce import Platform
    seen = []

    def shopify(request):
        body = json.loads(request.content)
        seen.append(body)
        query = body['query']
        if 'paymentTermsTemplates' in query:
            return httpx.Response(200, json={'data': {'paymentTermsTemplates': [
                {'id': 'gid://shopify/PaymentTermsTemplate/1', 'paymentTermsType': 'RECEIPT'},
                {'id': 'gid://shopify/PaymentTermsTemplate/2', 'paymentTermsType': 'NET'}]}})
        if 'draftOrderCreate' in query:
            assert body['variables']['input']['paymentTerms'] == {'paymentTermsTemplateId': 'gid://shopify/PaymentTermsTemplate/1'}
            return httpx.Response(200, json={'data': {'draftOrderCreate': {'draftOrder': {'id': 'gid://shopify/DraftOrder/9'}, 'userErrors': []}}})
        if 'draftOrderComplete' in query:
            assert 'paymentPending' not in query
            money = lambda v: {'shopMoney': {'amount': v, 'currencyCode': 'USD'}}
            return httpx.Response(200, json={'data': {'draftOrderComplete': {'userErrors': [], 'draftOrder': {'order': {
                'id': 'gid://shopify/Order/7', 'name': '#1007', 'displayFinancialStatus': 'PENDING',
                'subtotalPriceSet': money('10.00'), 'totalShippingPriceSet': money('0.00'), 'totalTaxSet': money('0.80'),
                'totalDiscountsSet': money('0.00'), 'totalPriceSet': money('10.80')}}}}})
        if 'displayFinancialStatus' in query and 'order(id' in query:
            return httpx.Response(200, json={'data': {'order': {'displayFinancialStatus': 'PENDING'}}})
        if 'orderMarkAsPaid' in query:
            assert body['variables'] == {'input': {'id': 'gid://shopify/Order/7'}}
            return httpx.Response(200, json={'data': {'orderMarkAsPaid': {'order': {'id': 'x'}, 'userErrors': []}}})
        if 'orderCancel' in query:
            assert 'restock:true' in query and 'notifyCustomer:false' in query
            return httpx.Response(200, json={'data': {'orderCancel': {'job': {'id': 'j'}, 'orderCancelUserErrors': []}}})
        raise AssertionError(query)

    line = {'id': 'l1', 'kind': 'stock', 'quantity': 1, 'price': '10.00', 'title': 'Item', 'delivery': {},
            'platform_product': {'variant_id': 'gid://shopify/ProductVariant/1', 'product_id': '1'}}
    async with httpx.AsyncClient(transport=httpx.MockTransport(shopify)) as client:
        platform = Platform(client, {'platform': 'shopify', 'site': 'https://shop-one.myshopify.com'}, base.CREDS)
        remote = await platform.create_unpaid('co_x', [line], 'USD', BUYER)
        assert remote['order_id'] == 'gid://shopify/Order/7' and remote['total'] == '10.80'
        await platform.mark_paid(remote)
        await platform.cancel_order(remote)

    def bigcommerce(request):
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, body))
        if request.method == 'POST':
            assert body['status_id'] == 7 and body['billing_address']['email'] == BUYER['email']
            return httpx.Response(201, json={'id': 55, 'subtotal_ex_tax': '10.0000', 'shipping_cost_ex_tax': '0.0000',
                                             'total_tax': '0.0000', 'discount_amount': '0.0000',
                                             'total_inc_tax': '10.0000', 'currency_code': 'USD'})
        if request.method == 'GET':
            return httpx.Response(200, json={'id': 55, 'status_id': 7})
        return httpx.Response(200, json={'id': 55})

    async with httpx.AsyncClient(transport=httpx.MockTransport(bigcommerce)) as client:
        platform = Platform(client, {'platform': 'bigcommerce', 'site': 'https://store.example', 'store_hash': 'abc'},
                            base.CREDS)
        with pytest.raises(CommerceError, match='billing_address_required'):
            bank_transfer.buyer_fields(BUYER, 'bigcommerce')
        buyer = bank_transfer.buyer_fields({**BUYER, 'billing_address': {
            'first_name': 'A', 'last_name': 'B', 'street_1': '1 Road', 'city': 'Town', 'state': 'TX', 'zip': '75001',
            'country_iso2': 'US'}}, 'bigcommerce')
        remote = await platform.create_unpaid('co_y', [{**line, 'platform_product': {'product_id': 3}}], 'USD', buyer)
        await platform.mark_paid(remote)
        await platform.cancel_order(remote)
    puts = [entry[2] for entry in seen if isinstance(entry, tuple) and entry[0] == 'PUT']
    assert puts == [{'status_id': 11}, {'status_id': 5}]


@pytest.mark.asyncio
async def test_live_proof_needs_a_released_order_paid_in_the_store(monkeypatch):
    t = await bank_cart(monkeypatch)
    async with aclosing(t.client), room(t, monkeypatch) as client:
        with pytest.raises(CommerceError, match='awaiting_paid_order'):
            await commerce_operation(t.cart, TENANT, 'bank-transfer-proof', {'tenant_id': TENANT, 'site': 'store.example'})
        result, row, invoice = await ordered(t)
        raw = event(t, 'paid', row['remote']['order_id'], invoice)
        await client.post(PATH, content=raw, headers=signed(t, raw))
        proof = await commerce_operation(t.cart, TENANT, 'bank-transfer-proof', {'tenant_id': TENANT, 'site': 'store.example'})
        assert proof == {'tenant_id': TENANT, 'site': 'store.example', 'released': 1}
