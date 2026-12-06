"""Founder, 6 Dec 2026: on client sites Rig stops at add to cart and hands the shopper to the
store's own cart. Price holds, regulated steps, bank transfer, supplier orders and tax reports
run only on the Tactical Nation, Inc group's own sites, which only the founder marks."""
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'agents/rig'))

from rigbox.cart import Cart, handoff_link
from rigbox.cart_api import action
from rigbox.commerce import CommerceError
from rigbox.service import RigError, Service
from rigbox.store import MemoryStore

TENANT = '00000000-0000-0000-0000-0000000000c1'
WOO = {'mode': 'cart', 'region': 'US', 'platform': 'woocommerce', 'site': 'https://client.example',
       'vault_name': 'client-platform', 'products': {'stock': {'product_id': 1}}}


async def platforms(tenant, config):
    raise AssertionError('a client site never reaches its platform through Rig')


@pytest.mark.asyncio
async def test_client_site_never_runs_the_flow_past_add_to_cart():
    cart = Cart(Service(MemoryStore()), platforms)
    with pytest.raises(CommerceError, match='cart_group_only'):
        await cart.connect(TENANT, WOO)
    # A client cannot mark itself: the connect fields refuse it and the flag needs the founder.
    with pytest.raises(CommerceError, match='config'):
        await cart.connect(TENANT, {**WOO, 'group_site': True})
    with pytest.raises(CommerceError, match='forbidden'):
        await cart.set_group_site(TENANT, True)
    with pytest.raises(CommerceError, match='forbidden'):
        await cart.set_group_site(TENANT, True, founder='true')
    # A store left in cart mode without the flag is refused at every step past add to cart.
    await cart.store.save_commerce_config(TENANT, WOO)
    for operation, data in [('session', {}), ('add', {'product_id': 'stock', 'quantity': 1}),
                            ('checkout', {}), ('bank-transfer', {}), ('checkout-bank-transfer', {})]:
        with pytest.raises(CommerceError, match='cart_group_only'):
            await action(cart, TENANT, operation, data)


@pytest.mark.asyncio
async def test_founder_marks_a_group_site_and_can_unmark_it():
    cart = Cart(Service(MemoryStore()), platforms)
    assert await cart.set_group_site(TENANT, True, founder=True) == {'group_site': True}
    assert (await cart.store.commerce_config(TENANT))['group_site'] is True
    with pytest.raises(CommerceError, match='config'):
        await cart.set_group_site(TENANT, 'yes', founder=True)
    await cart.store.save_commerce_config(TENANT, {**WOO, 'group_site': True})
    assert (await cart.config(TENANT))['group_site'] is True
    await cart.set_group_site(TENANT, False, founder=True)
    with pytest.raises(CommerceError, match='cart_group_only'):
        await cart.config(TENANT)


@pytest.mark.asyncio
async def test_handoff_sends_the_shopper_to_the_store_cart_and_creates_nothing():
    store = MemoryStore()
    cart = Cart(Service(store), platforms)
    shopify = {'mode': 'handoff', 'platform': 'shopify', 'site': 'https://client.example',
               'products': {'a': {'product_id': '7', 'variant_id': 'gid://shopify/ProductVariant/41'},
                            'b': {'product_id': '8', 'variant_id': '42'}}}
    assert await cart.connect(TENANT, shopify) == {'saved': True}
    link = await action(cart, TENANT, 'handoff', {'items': [{'product_id': 'a', 'quantity': 2},
                                                           {'product_id': 'b', 'quantity': 1}]})
    assert link == {'url': 'https://client.example/cart/41:2,42:1', 'platform': 'shopify'}
    assert await cart.rows.checkouts(TENANT) == []
    # Every step past add to cart stays closed on a hand-off store.
    with pytest.raises(CommerceError, match='cart_disabled'):
        await action(cart, TENANT, 'checkout', {})
    with pytest.raises(CommerceError, match='product'):
        await action(cart, TENANT, 'handoff', {'items': [{'product_id': 'unmapped', 'quantity': 1}]})
    with pytest.raises(CommerceError, match='quantity'):
        await action(cart, TENANT, 'handoff', {'items': [{'product_id': 'a', 'quantity': 0}]})
    with pytest.raises(CommerceError, match='invalid'):
        await action(cart, TENANT, 'handoff', {'items': [], 'price': '1.00'})

    woo = handoff_link({'platform': 'woocommerce', 'site': 'https://client.example/',
                        'products': {'a': {'product_id': 5, 'variant_id': 9}}}, [{'product_id': 'a', 'quantity': 3}])
    parts = urlsplit(woo['url'])
    assert (parts.netloc, parts.path, parse_qs(parts.query)) == ('client.example', '/', {'add-to-cart': ['9'], 'quantity': ['3']})
    big = handoff_link({'platform': 'bigcommerce', 'site': 'https://client.example',
                        'products': {'a': {'product_id': 77}}}, [{'product_id': 'a', 'quantity': 1}])
    assert big['url'] == 'https://client.example/cart.php?action=add&product_id=77&qty=1'
    for bad in ('http://client.example', 'https://client.example/shop', 'https://client.example?x=1'):
        with pytest.raises(CommerceError, match='config'):
            handoff_link({**shopify, 'site': bad}, [])
    with pytest.raises(CommerceError, match='one_product'):
        handoff_link({'platform': 'woocommerce', 'site': 'https://client.example',
                      'products': {'a': {'product_id': 1}, 'b': {'product_id': 2}}},
                     [{'product_id': 'a', 'quantity': 1}, {'product_id': 'b', 'quantity': 1}])


@pytest.mark.asyncio
async def test_ordering_from_other_stores_is_refused_on_a_client_site(monkeypatch, tmp_path):
    from test_rig_no_payments import KEY, mount, retailer_router
    from test_rig_optional_auto_order import auto_shop
    store, service, _, _, body = await auto_shop(monkeypatch, tmp_path)
    from test_rig_locate_checkout import TENANT as SHOP
    config = await store.commerce_config(SHOP)
    await store.save_commerce_config(SHOP, {**config, 'group_site': False})
    with pytest.raises(RigError) as refused:
        await service.locate_accept(SHOP, body)
    assert refused.value.status == 503 and not store.locate_orders

    await store.save_commerce_config(SHOP, {**config, 'group_site': True})
    accepted = await service.locate_accept(SHOP, body)
    await store.save_commerce_config(SHOP, {**config, 'group_site': False})
    with pytest.raises(RigError) as refused:
        await service.confirm_store_payment(SHOP, accepted['request_id'])
    assert refused.value.status == 503 and not store.locate_orders

    # Only the founder marks a group site over the retailer control route.
    monkeypatch.setenv('RIG_RETAILER_KEY', KEY)
    app = FastAPI()
    app.state.rig = service
    mount(app)
    app.include_router(retailer_router)
    headers = {'x-rig-retailer-key': KEY}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://rig-placeholder.invalid') as client:
        url = '/internal/retailer/group-site'
        request = {'tenant_id': SHOP, 'data': {'group_site': True}}
        assert (await client.post(url, json=request, headers=headers)).status_code == 403
        assert (await client.post(url, json={**request, 'data': {'group_site': True, 'founder': True}},
                                  headers=headers)).status_code == 422
        marked = await client.post(url, json={**request, 'founder': True}, headers=headers)
        assert marked.status_code == 200, marked.text
    assert (await store.commerce_config(SHOP))['group_site'] is True
