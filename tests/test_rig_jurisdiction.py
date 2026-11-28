"""Verified payment, authenticated decisions, retries and store alerts."""
import asyncio
from contextlib import aclosing
from datetime import timedelta

import httpx
import pytest

import test_rig_cart as base
from test_rig_proxy import ROOM_KEY, _load_rig_app
from rigbox import jurisdiction
from rigbox.cart_api import commerce_operation
from rigbox.commerce import CommerceError

RAW = b'{"id":1}'
TENANT = base.TENANT


async def product(cart, sku, **fields):
    row = next(p for p in await cart.store.products(TENANT) if p['sku'] == sku)
    await cart.store.upsert_product(TENANT, {**row, **fields})


async def paid(cart, shop):
    checkout = await cart.checkout(TENANT, base.SESSION)
    shop.orders['1'].update(status='processing', date_paid=base.NOW.isoformat())
    await cart.webhook(TENANT, RAW, base.signed(RAW))
    return checkout['id']


@pytest.mark.asyncio
@pytest.mark.parametrize('fields', [{'min_age': 18}, {'regulated_class': 'alcohol'}, {}])
async def test_whole_order_hold_or_ordinary_placement(monkeypatch, fields):
    cart, shop, _, calls, _, client = await base.setup(monkeypatch)
    async with aclosing(client):
        await product(cart, 'stock', **fields)
        await product(cart, 'back', min_age=21)  # An unrelated restricted SKU doesn't hold the order.
        for sku in ('stock', 'located'):
            await cart.add(TENANT, base.SESSION, sku, 1)
        checkout = await paid(cart, shop)
        await cart.webhook(TENANT, RAW, base.signed(RAW))
        await cart.sweep(TENANT)
        order = await cart.order(TENANT, base.SESSION, checkout)
        assert order['payment_confirmed']
        if fields:
            assert order['state'] == jurisdiction.HELD and not calls
            assert 'jurisdiction' not in order
        else:
            assert order['state'] == 'placed' and len(calls) == 1


@pytest.mark.asyncio
async def test_verified_result_route_tenant_condition_and_duplicate(monkeypatch):
    cart, shop, _, calls, _, client = await base.setup(monkeypatch)
    async with aclosing(client):
        await cart.add(TENANT, base.SESSION, 'located', 1)
        pending = await cart.checkout(TENANT, base.SESSION)
        await product(cart, 'located', min_age=21)  # Restricted after the checkout was created.
        checkout = await paid(cart, shop)
        assert checkout == pending['id'] and not calls
        module = _load_rig_app()
        module.app.state.rig = cart.service
        cart.service.cart = cart
        monkeypatch.setenv('TANK_KEY', ROOM_KEY)
        path = f'/internal/zinzan/{TENANT}/orders/{checkout}/jurisdiction'
        result = {'order_id': '1', 'result': {'status': 'passed', 'review': 'review-one'}}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=module.app), base_url='http://rig') as room:
            assert (await room.post(path, json=result)).status_code == 401
            room.headers['x-tank-key'] = ROOM_KEY
            assert (await room.post(path.replace(TENANT, base.OTHER), json=result)).status_code == 409
            assert (await room.post(path, params={'tenant_id': base.OTHER}, json=result)).status_code == 403
            assert (await room.post(path, json={**result, 'order_id': '2'})).status_code == 409
            async def refuse(*args):
                raise jurisdiction.CommerceError('private_diagnostic')
            with monkeypatch.context() as patch:
                patch.setattr(jurisdiction, 'apply_result', refuse)
                refused = await room.post(path, json=result)
                assert refused.status_code == 409 and refused.json() == {'error': {'code': 'invalid'}}
            waiting = {'status': 'awaiting_store', 'review': 'review-one', 'conditions': [{'version': 2}]}
            assert (await room.post(path, json={**result, 'result': waiting})).json()['state'] == jurisdiction.HELD
            assert (await room.post(path, json={**result, 'result': {'status':'passed', 'review':'stale'}})).status_code == 409
            await cart.sweep(TENANT)
            assert not calls
            replies = await asyncio.gather(*(room.post(path, json=result) for _ in range(3)))
            assert all(reply.is_success for reply in replies)
            assert (await cart.order(TENANT, base.SESSION, checkout))['state'] == 'placed'
            assert len(calls) == 1


@pytest.mark.asyncio
async def test_blocked_and_timeout_alerts_are_durable_and_tenant_private(monkeypatch):
    cart, shop, _, calls, clock, client = await base.setup(monkeypatch)
    async with aclosing(client):
        await product(cart, 'located', min_age=18)
        await commerce_operation(cart, TENANT, 'jurisdiction-timeout', {'seconds': 120})
        await cart.add(TENANT, base.SESSION, 'located', 1)
        checkout = await paid(cart, shop)
        sent = []
        async def alert(cart, tenant, row, action):
            sent.append((tenant, row['id'], action))
        monkeypatch.setattr(jurisdiction, 'send_alert', alert)
        clock[0] += timedelta(seconds=119)
        await cart.sweep(TENANT)
        assert sent == []
        clock[0] += timedelta(seconds=1)
        await asyncio.gather(cart.sweep(TENANT), cart.sweep(TENANT))
        assert sent == [(TENANT, checkout, 'jurisdiction_timeout')] and not calls
        blocked = {'status': 'blocked', 'reason': 'item_blocked', 'items': ['located'], 'store_alert': 'cancel_or_refund'}
        for _ in range(2):
            await jurisdiction.apply_result(cart, TENANT, checkout, '1', blocked)
        await jurisdiction.apply_result(cart, TENANT, checkout, '1', {'status': 'passed', 'review': 'old'})
        clock[0] += timedelta(minutes=1)
        await cart.sweep(TENANT)
        assert sent[-1] == (TENANT, checkout, 'cancel_or_refund') and len(sent) == 2
        await cart.webhook(TENANT, RAW, base.signed(RAW))
        listed, = (await commerce_operation(cart, TENANT, 'orders', {}))['orders']
        assert listed['state'] == jurisdiction.HELD and not calls
        assert listed['jurisdiction']['reason'] == 'item_blocked'
        assert listed['jurisdiction']['alert_sent'] == 'cancel_or_refund'
        assert (await commerce_operation(cart, base.OTHER, 'orders', {}))['orders'] == []


@pytest.mark.asyncio
async def test_preview_locked_before_remote_create_and_real_ship_to_review(monkeypatch):
    cart, shop, _, calls, clock, client = await base.setup(monkeypatch)
    async with aclosing(client):
        await product(cart, 'located', regulated_class='alcohol')
        line, = (await cart.add(TENANT, base.SESSION, 'located', 1))['lines']
        preview = {'lines': [{'line_id': line['id'], 'sku': 'located', 'quantity': 1, 'regulated_class': 'alcohol'}]}
        with pytest.raises(CommerceError, match='recheck_changed'):
            await cart.checkout_with_fulfilment_hold(TENANT, base.SESSION, {'lines': []})
        assert not shop.orders
        pending = await cart.checkout_with_fulfilment_hold(TENANT, base.SESSION, preview)
        row = await cart.rows.get(TENANT, pending['id'])
        assert row['jurisdiction_preview'] == preview
        shop.orders['1'].update(billing={'country':'US', 'state':'CO', 'city':'Denver'}, shipping={})
        shop.orders['1']['line_items'][0].update(id=1, total_tax='0')
        checkout = await paid(cart, shop)
        reviews = []
        async def reviewer(tenant, identity, report, *, verified_ship_to):
            assert (tenant, identity, report['order_id']) == (TENANT, checkout, '1')
            assert report['lines'][0]['regulated_class'] == 'alcohol'
            assert report['reconciliation'] == 'matched'
            reviews.append(verified_ship_to)
            return ({'status': 'passed', 'review': 'checked'} if verified_ship_to else
                    {'status': 'pending', 'reason': 'destination_unverified'})
        cart.paid_review = reviewer
        await cart.sweep(TENANT)
        assert reviews == [False] and not calls
        shop.orders['1']['shipping'] = dict(shop.orders['1']['billing'])
        clock[0] += timedelta(minutes=1)
        await cart.sweep(TENANT)
        assert reviews == [False, True] and len(calls) == 1


@pytest.mark.asyncio
async def test_paid_store_line_swap_is_held_even_at_the_same_price(monkeypatch):
    cart, shop, _, calls, _, client = await base.setup(monkeypatch)
    async with aclosing(client):
        await product(cart, 'back', min_age=21)
        await cart.add(TENANT, base.SESSION, 'stock', 1)
        checkout = await cart.checkout(TENANT, base.SESSION)
        shop.orders['1']['line_items'][0].update(product_id=9, sku='back')
        assert await paid(cart, shop) == checkout['id']
        assert (await cart.rows.get(TENANT, checkout['id']))['state'] == jurisdiction.HELD
        assert not calls


@pytest.mark.asyncio
async def test_legacy_paid_retry_checks_catalogue_and_honours_the_release(monkeypatch):
    cart, shop, _, calls, _, client = await base.setup(monkeypatch)
    async with aclosing(client):
        await cart.add(TENANT, base.SESSION, 'located', 1)
        checkout = (await cart.checkout(TENANT, base.SESSION))['id']
        row = await cart.rows.get(TENANT, checkout)
        row.update(state='paid_pending', paid_order_id='1')
        row['lines'][0].pop('min_age')
        row['lines'][0].pop('regulated_class')
        await cart.rows.put(TENANT, checkout, row)
        await product(cart, 'located', min_age=21)
        await cart.sweep(TENANT)
        assert (await cart.rows.get(TENANT, checkout))['state'] == jurisdiction.HELD and not calls
        result = await jurisdiction.apply_result(cart, TENANT, checkout, '1', {'status': 'passed', 'review': 'accepted'})
        assert result['state'] == 'placed' and len(calls) == 1


@pytest.mark.asyncio
async def test_live_proof_requires_held_payment_and_real_store_readback(monkeypatch):
    cart, shop, config, _, _, client = await base.setup(monkeypatch)
    target = {'tenant_id': TENANT, 'site': 'store.example'}
    async with aclosing(client):
        with pytest.raises(CommerceError, match='store_mismatch'):
            await commerce_operation(cart, TENANT, 'jurisdiction-proof', {**target, 'tenant_id': base.OTHER})
        with pytest.raises(CommerceError, match='store_mismatch'):
            await commerce_operation(cart, TENANT, 'jurisdiction-proof', {**target, 'site': 'other.example'})
        with pytest.raises(CommerceError, match='awaiting_paid_order'):
            await commerce_operation(cart, TENANT, 'jurisdiction-proof', target)
        await product(cart, 'stock', min_age=18)
        await cart.add(TENANT, base.SESSION, 'stock', 1)
        checkout = (await cart.checkout(TENANT, base.SESSION))['id']
        shop.orders['1']['line_items'][0].update(id=1, total_tax='0')
        assert await paid(cart, shop) == checkout
        before = len(shop.calls)
        assert await commerce_operation(cart, TENANT, 'jurisdiction-proof', target) == {**target, 'checked': 1}
        assert any(method == 'GET' and path.endswith('/orders/1') for method, path, _ in shop.calls[before:])
        row = await cart.rows.get(TENANT, checkout)
        row['state'] = 'placed'
        await cart.rows.put(TENANT, checkout, row)
        with pytest.raises(CommerceError, match='invalid_hold'):
            await commerce_operation(cart, TENANT, 'jurisdiction-proof', target)
