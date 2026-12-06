"""Offline box (founder, 6 Nov): the whole shopper journey with no outside network.

The box runs in its own network namespace with no interfaces up: no outside
route exists, and the test talks to it over a Unix socket. Reconnection is the
real sync client against the real cloud receiver, with the existing quote
service and the existing cart over the store-platform protocol fake. Neutral
outdoor-gear and furniture fixtures only; no store, card, model or network.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi import FastAPI

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agents/rig"))
sys.path.insert(0, str(ROOT / "agents/_chassis"))
from rigbox.cart import Cart
from rigbox.commerce import Platform
from rigbox.offline_box import receiver, settings
from rigbox.offline_box.app import ConfigError, OfflineHandoff, create_app, load_store
from rigbox.offline_box.journal import Journals
from rigbox.offline_box.signing import envelope, sign
from rigbox.offline_box.sync import Offline, Syncer
from rigbox.quotes.service import QuoteService
from rigbox.quotes.store import MemoryQuotes
from rigbox.service import RecordingHandoff, hash_key
from rigbox.store import MemoryStore
from test_rig_cart import CREDS, Woo

FIXTURES = ROOT / "tests/fixtures/rig_offline_box"
GLB = ROOT / "agents/rig/rigbox/three_d/offline/approved.glb"
REPORT = json.loads((ROOT / "agents/rig/rigbox/three_d/offline/response.json").read_text())["report"]
OUTDOOR = "30000000-0000-4000-8000-00000000000a"
FURNITURE = "30000000-0000-4000-8000-00000000000b"
BOX = "expo-box-0001"
ORIGIN = "http://box.local"
KEYS = {OUTDOOR: "rk_pub_box_outdoor", FURNITURE: "rk_pub_box_furniture"}
SIGNING = {OUTDOOR: b"outdoor-box-signing-fixture-" * 2, FURNITURE: b"furniture-box-signing-fixture-" * 2}
MODELS = {"TENT-2P": "40000000-0000-4000-8000-000000000001", "FOOTPRINT-2P": "40000000-0000-4000-8000-000000000002",
          "STAKES-AL": "40000000-0000-4000-8000-000000000003"}
SESSION = "t" * 43


def write_box(tmp_path: Path) -> dict[str, str]:
    """Local files only: manifest, catalogues, the 3D pack and per-store signing keys."""
    box = tmp_path / "box"
    box.mkdir()
    shutil.copy(FIXTURES / "outdoor.json", box / "outdoor.json")
    shutil.copy(FIXTURES / "furniture.csv", box / "furniture.csv")
    shutil.copy(GLB, box / "model.glb")
    pack = {"enabled": True,
            "models": [{"id": MODELS[sku], "product_id": sku, "file": "model.glb", "report": REPORT} for sku in MODELS],
            "mounts": [{"part": part, "target": "TENT-2P", "centre_anchor": "attach", "part_anchor": "attach"}
                       for part in ("FOOTPRINT-2P", "STAKES-AL")]}
    (box / "outdoor-3d.json").write_text(json.dumps(pack))
    stores = [
        {"tenant_id": OUTDOOR, "slug": "neutral-outdoor", "name": "Neutral Outdoor",
         "catalogue": {"file": "outdoor.json", "format": "json", "currency": "USD"},
         "approved_fits": [{"part_sku": "FOOTPRINT-2P", "fits_sku": "TENT-2P"},
                           {"part_sku": "STAKES-AL", "fits_sku": "TENT-2P"}],
         "keys": [{"sha256": hash_key(KEYS[OUTDOOR]), "origins": [ORIGIN]}],
         "commerce": {"mode": "cart"}, "three_d": "outdoor-3d.json"},
        {"tenant_id": FURNITURE, "slug": "neutral-furniture", "name": "Neutral Furniture",
         "catalogue": {"file": "furniture.csv", "format": "csv", "currency": "USD"},
         "keys": [{"sha256": hash_key(KEYS[FURNITURE]), "origins": [ORIGIN]}]},
    ]
    (box / "box.json").write_text(json.dumps({"stores": stores}))
    keys = tmp_path / "keys"
    keys.mkdir()
    for tenant, key in SIGNING.items():
        (keys / tenant).write_bytes(key)
    return {"RIG_OFFLINE_BOX_ENABLED": "true", "RIG_OFFLINE_BOX_ID": BOX,
            "RIG_OFFLINE_BOX_MANIFEST": str(box / "box.json"), "RIG_OFFLINE_BOX_DATA_DIR": str(tmp_path / "data"),
            "RIG_OFFLINE_BOX_KEY_DIR": str(keys)}


PROBE = """
import errno, socket, sys
s = socket.socket(); s.settimeout(2)
code = s.connect_ex(("192.0.2.1", 443))
assert code == errno.ENETUNREACH, code
open(sys.argv[2], "w").write("no-route")
import uvicorn
uvicorn.run("rigbox.offline_box.app:app", uds=sys.argv[1], log_level="warning")
"""


class NoNetworkBox:
    """The box process in a fresh network namespace; only the Unix socket reaches it."""

    def __init__(self, tmp_path: Path, env: dict[str, str]) -> None:
        self.sock, self.marker = tmp_path / "box.sock", tmp_path / "no-route"
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith("RIG_OFFLINE_BOX")}, **env,
                    "PYTHONPATH": str(ROOT / "agents/rig") + os.pathsep + os.environ.get("PYTHONPATH", "")}
        self.process = None

    def __enter__(self):
        for path in (self.sock, self.marker):
            path.unlink(missing_ok=True)
        start = time.monotonic()
        self.process = subprocess.Popen(["unshare", "-rn", sys.executable, "-c", PROBE, str(self.sock), str(self.marker)],
                                        env=self.env, cwd=str(ROOT))
        self.client = httpx.Client(transport=httpx.HTTPTransport(uds=str(self.sock)), base_url=ORIGIN, timeout=20)
        while True:
            assert self.process.poll() is None, "box exited"
            assert time.monotonic() - start < 60, "box did not start from cold within a minute"
            if self.sock.exists():
                try:
                    health = self.client.get("/health")
                    if health.status_code == 200:
                        break
                except httpx.TransportError:
                    pass
            time.sleep(0.1)
        self.cold_start_seconds = time.monotonic() - start
        assert self.marker.read_text() == "no-route"
        return self

    def __exit__(self, *_):
        self.client.close()
        self.process.send_signal(signal.SIGTERM)
        try:
            self.process.wait(20)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(5)

    def call(self, method: str, path: str, tenant: str, **kwargs):
        headers = {"X-Rig-Key": KEYS[tenant], "Origin": ORIGIN, **kwargs.pop("headers", {})}
        return self.client.request(method, path, headers=headers, **kwargs)


def journal_rows(env: dict[str, str], tenant: str) -> list[dict]:
    with sqlite3.connect(Path(env["RIG_OFFLINE_BOX_DATA_DIR"]) / tenant / "outbox.sqlite3") as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("SELECT seq, kind, key, stream, prev, status, reason FROM outbox ORDER BY seq")]


def shopper_journey(box: NoNetworkBox) -> dict:
    found = box.call("GET", "/v1/rig/search", OUTDOOR, params={"q": "tent"}).json()
    assert [row["id"] for row in found["results"]][0] == "TENT-2P"
    other = box.call("GET", "/v1/rig/search", FURNITURE, params={"q": "tent"}).json()
    assert "TENT-2P" not in json.dumps(other)  # Each store searches only its own catalogue.
    detail = box.call("GET", "/v1/rig/products/TENT-2P", OUTDOOR)
    assert detail.status_code == 200 and detail.json()["id"] == "TENT-2P"
    assert box.call("GET", "/v1/rig/products/TENT-2P", FURNITURE).status_code == 404
    setups = box.call("POST", "/v1/rig/setups", OUTDOOR, json={"product_id": "TENT-2P"}).json()["setups"]
    parts = {part["product"]["id"] for part in setups[0]["parts"]}
    assert {"TENT-2P", "FOOTPRINT-2P", "STAKES-AL"} <= parts and "LANTERN" not in parts

    capabilities = box.call("GET", "/v1/rig/3d/capabilities", OUTDOOR).json()
    assert capabilities["rig_3d"] is True
    assembly = box.call("POST", "/v1/rig/3d/assembly", OUTDOOR, json={"product_id": "TENT-2P"}).json()
    assert assembly["available"] is True and {m["product_id"] for m in assembly["models"]} == set(MODELS)
    asset = box.call("GET", assembly["models"][0]["url"], OUTDOOR)
    assert asset.status_code == 200 and hashlib.sha256(asset.content).hexdigest() == REPORT["sha256"]
    assert box.call("GET", "/v1/rig/3d/capabilities", FURNITURE).json()["rig_3d"] is False

    # Quotes: saved on the box; the existing pending-delivery wording, never a delivered claim.
    setup = setups[0]
    quote = box.call("POST", "/v1/rig/quote", OUTDOOR,
                     json={"setup": setup, "contact": {"name": "Expo Visitor", "email": "visitor@example.test"}}).json()
    assert quote["delivery"] == "pending"
    assert quote["message"] == "Your request is saved. Delivery to the retailer is pending."
    kiosk = box.call("POST", "/v1/rig/3d/quote", OUTDOOR,
                     json={"assembly": {"product_id": "TENT-2P"}, "name": "Expo Visitor", "phone": "+1 555 010 0199"}).json()
    assert kiosk["delivery"] == "pending" and kiosk["request_id"].startswith("req_")
    furniture = box.call("POST", "/v1/rig/quote", FURNITURE,
                         json={"product_id": "DESK-OAK", "contact": {"name": "Expo Visitor", "email": "desk@example.test"}}).json()
    assert furniture["delivery"] == "pending"

    # Cart: adds and the store-cart hand-off are saved in order; no checkout link, no payment.
    first = box.call("POST", "/v1/rig/cart/add", OUTDOOR, json={"session": SESSION, "product_id": "TENT-2P", "quantity": 1}).json()
    assert [line["product_id"] for line in first["lines"]] == ["TENT-2P"]
    second = box.call("POST", "/v1/rig/cart/add", OUTDOOR, json={"session": SESSION, "product_id": "FOOTPRINT-2P", "quantity": 2}).json()
    assert [line["quantity"] for line in second["lines"]] == [1, 2] and second["saved"]["queued"] == 2
    handoff = box.call("POST", "/v1/rig/cart/checkout", OUTDOOR, json={"session": SESSION}).json()
    assert handoff["state"] == "saved" and handoff["payment_confirmed"] is False and "checkout_url" not in handoff
    again = box.call("POST", "/v1/rig/cart/checkout", OUTDOOR, json={"session": SESSION}).json()
    assert again == handoff  # One hand-off per cart, however often it is pressed.
    assert box.call("POST", "/v1/rig/cart/add", OUTDOOR,
                    json={"session": SESSION, "product_id": "LANTERN", "quantity": 1}).json() == {"error": {"code": "cart_locked"}}
    # A quote-only store keeps quotes only; it never gains a cart on the box.
    assert box.call("POST", "/v1/rig/cart/add", FURNITURE, json={"session": SESSION, "product_id": "DESK-OAK",
                                                               "quantity": 1}).json() == {"error": {"code": "cart_disabled"}}
    return {"quote": quote, "kiosk": kiosk, "furniture": furniture, "handoff": handoff}


async def cloud(env: dict[str, str], monkeypatch) -> tuple[FastAPI, dict]:
    """The real receiver over the existing quote service and the existing US cart."""
    monkeypatch.setenv("RIG_OFFLINE_BOX_ENABLED", "true")
    monkeypatch.setenv("RIG_OFFLINE_BOX_REGISTRY", json.dumps(
        [{"box_id": BOX, "tenant_id": tenant, "key": key.decode()} for tenant, key in SIGNING.items()]))
    store = MemoryStore()
    handoff = RecordingHandoff()
    service = QuoteService(store, None, handoff, MemoryQuotes(store))
    manifest = Path(env["RIG_OFFLINE_BOX_MANIFEST"])
    for row in json.loads(manifest.read_text())["stores"]:
        await load_store(service, manifest.parent, row)
    for tenant in SIGNING:
        await store.put_retailer(tenant, "store", "orders@store.example", None)
    woo = Woo()
    woo.products[1]["sku"] = "TENT-2P"
    woo.products[3] = {"id": 3, "sku": "FOOTPRINT-2P", "price": "39.00", "stock_status": "instock", "stock_quantity": 9}
    http = httpx.AsyncClient(transport=httpx.MockTransport(woo))

    async def platforms(tenant, config):
        return Platform(http, config, CREDS)
    service.cart = Cart(service, platforms)
    await service.cart.set_group_site(OUTDOOR, True, founder=True)
    await service.cart.connect(OUTDOOR, {"mode": "cart", "region": "US", "delivery": {"ship_days": 2},
                                         "platform": "woocommerce", "site": "https://store.example",
                                         "vault_name": "store-platform",
                                         "products": {"TENT-2P": {"product_id": 1}, "FOOTPRINT-2P": {"product_id": 3}}})
    app = FastAPI()
    assert receiver.mount(app)
    app.state.rig = service
    return app, {"store": store, "handoff": handoff, "woo": woo, "http": http, "service": service}


def poster(app: FastAPI, calls: list):
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://rig.cloud")

    async def post(value, signature):
        calls.append(value["key"])
        response = await client.post("/v1/rig/offline-box/sync", json=value, headers={"X-Rig-Box-Signature": signature})
        return response.status_code, response.json()
    return post, client


def syncer(env, post) -> tuple[Syncer, Journals]:
    journals = Journals(Path(env["RIG_OFFLINE_BOX_DATA_DIR"]), list(SIGNING))
    return Syncer(BOX, journals, lambda tenant: settings.signing_key(tenant, env), post), journals


@pytest.mark.asyncio
async def test_whole_journey_without_network_then_sync_exactly_once(tmp_path, monkeypatch):
    env = write_box(tmp_path)
    with NoNetworkBox(tmp_path, env) as box:
        assert box.cold_start_seconds < 60
        health = box.client.get("/health").json()
        assert health["ok"] and health["mode"] == "offline_box" and health["stores"] == 2 and health["products"] == 6
        assert health["sync"] == "not_configured" and health["ready_ms"] < 60000
        results = shopper_journey(box)
        assert box.client.get("/health").json()["saved"] == {"queued": 6, "failed": 0, "synced": 0}
    outdoor = journal_rows(env, OUTDOOR)
    assert [row["kind"] for row in outdoor] == ["quote", "quote", "cart_add", "cart_add", "cart_handoff"]
    cart_stream = [row for row in outdoor if row["stream"].startswith("cart:")]
    assert [row["prev"] for row in cart_stream] == [None, cart_stream[0]["seq"], cart_stream[1]["seq"]]
    assert [row["kind"] for row in journal_rows(env, FURNITURE)] == ["quote"]
    assert all(row["status"] == "queued" for row in outdoor)

    # Cold restart, still with no network: nothing saved is lost.
    with NoNetworkBox(tmp_path, env) as box:
        assert box.client.get("/health").json()["saved"] == {"queued": 6, "failed": 0, "synced": 0}
        status = box.call("POST", "/v1/rig/cart/order", OUTDOOR,
                          json={"session": SESSION, "checkout_id": results["handoff"]["id"]}).json()
        assert status["state"] == "saved"

    app, state = await cloud(env, monkeypatch)
    calls: list = []
    post, client = poster(app, calls)
    sync, journals = syncer(env, post)
    try:
        report = await sync.run_once()
        assert report == {"synced": 6, "failed": 0, "online": True}
        assert len(calls) == 6
        # Quotes reached the retailer through the existing delivery path, once each.
        assert len(state["handoff"].sent) == 3
        assert {q["quote"]["id"] for q in state["handoff"].sent} == {q["id"] for t in SIGNING for q in await state["store"].quotes_for(t)}
        # The store's own checkout received exactly one cart with both lines, unpaid.
        assert len(state["woo"].orders) == 1
        order = state["woo"].orders["1"]
        assert [line["product_id"] for line in order["line_items"]] == [1, 3] and order["date_paid"] is None
        synced = await journals(OUTDOOR).get(results["handoff"]["id"])
        assert synced["status"] == "synced" and synced["result"]["checkout_url"].startswith("https://store.example/")

        # Nothing left: a second run sends nothing.
        assert await sync.run_once() == {"synced": 0, "failed": 0, "online": True} and len(calls) == 6
        # Replay every item (e.g. a restored backup): duplicates only, nothing new created.
        with sqlite3.connect(journals(OUTDOOR).path) as db:
            db.execute("UPDATE outbox SET status='queued'")
        with sqlite3.connect(journals(FURNITURE).path) as db:
            db.execute("UPDATE outbox SET status='queued'")
        assert (await sync.run_once())["synced"] == 6
        assert len(state["handoff"].sent) == 3 and len(state["woo"].orders) == 1
        stored = [quote for tenant in SIGNING for quote in await state["store"].quotes_for(tenant)]
        assert len(stored) == 3
    finally:
        journals.close()
        await client.aclose()
        await state["http"].aclose()


@pytest.mark.asyncio
async def test_signatures_bind_box_and_store_and_keep_stores_apart(tmp_path, monkeypatch):
    env = write_box(tmp_path)
    app, state = await cloud(env, monkeypatch)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://rig.cloud")
    item = {"seq": 1, "prev": None, "stream": "quote:req_x", "kind": "quote", "key": "req_x",
            "created_at": "2026-11-24T00:00:00+00:00",
            "body": {"payload": {"kind": "product", "product": {"id": "DESK-OAK"}}, "contact": {"name": "A"}}}
    try:
        async def send(value, key):
            return await client.post("/v1/rig/offline-box/sync", json=value,
                                     headers={"X-Rig-Box-Signature": sign(key, value)})
        # The outdoor store's key cannot speak for the furniture store, and vice versa.
        foreign = envelope(BOX, FURNITURE, item)
        assert (await send(foreign, SIGNING[OUTDOOR])).status_code == 401
        # An unregistered box cannot sync a registered store, even with that store's key.
        assert (await send(envelope("other-box-0002", FURNITURE, item), SIGNING[FURNITURE])).status_code == 401
        # A changed item fails its signature.
        signed = envelope(BOX, FURNITURE, item)
        signature = sign(SIGNING[FURNITURE], signed)
        tampered = {**signed, "body": {**signed["body"], "contact": {"name": "B"}}}
        response = await client.post("/v1/rig/offline-box/sync", json=tampered, headers={"X-Rig-Box-Signature": signature})
        assert response.status_code == 401 and response.json() == {"error": {"code": "signature"}}
        assert not state["handoff"].sent and not await state["store"].quotes_for(FURNITURE)
        async def refuse(*args):
            raise receiver.CommerceError("private_diagnostic")
        with monkeypatch.context() as patch:
            patch.setattr(receiver, "apply", refuse)
            refused = await send(signed, SIGNING[FURNITURE])
            assert refused.status_code == 422 and refused.json() == {"error": {"code": "invalid"}}
        # The genuine item is accepted for its own store only.
        accepted = (await send(signed, SIGNING[FURNITURE])).json()
        assert accepted["status"] == "accepted"
        assert len(await state["store"].quotes_for(FURNITURE)) == 1 and not await state["store"].quotes_for(OUTDOOR)
        assert (await send(signed, SIGNING[FURNITURE])).json() == {"status": "duplicate", "result": accepted["result"]}
        assert len(await state["store"].quotes_for(FURNITURE)) == 1
        # Each store's journal is its own file; one store's rows never appear in another's.
        journals = Journals(tmp_path / "isolated", [OUTDOOR, FURNITURE])
        try:
            await journals(OUTDOOR).append("quote", "req_outdoor", {"contact": {}}, stream="quote:req_outdoor")
            assert await journals(FURNITURE).get("req_outdoor") is None
            assert journals(OUTDOOR).path.parent.name == OUTDOOR and journals(FURNITURE).path.parent.name == FURNITURE
            with pytest.raises(KeyError):
                journals("30000000-0000-4000-8000-00000000000c")
        finally:
            journals.close()
    finally:
        await client.aclose()
        await state["http"].aclose()


@pytest.mark.asyncio
async def test_failed_items_stay_queued_with_safe_reasons_and_order_holds(tmp_path, monkeypatch):
    env = write_box(tmp_path)
    data = Path(env["RIG_OFFLINE_BOX_DATA_DIR"])
    journals = Journals(data, list(SIGNING))
    try:
        cart = "cart:session"
        await journals(OUTDOOR).append("cart_add", "add_1", {"session": SESSION, "product_id": "STAKES-AL", "quantity": 1},
                                       stream=cart)
        await journals(OUTDOOR).append("cart_handoff", "co_1", {"session": SESSION}, stream=cart)
        await journals(OUTDOOR).append("quote", "req_ok", {"payload": {"kind": "product", "product": {"id": "LANTERN"}},
                                                           "contact": {"name": "Expo Visitor"}}, stream="quote:req_ok")
    finally:
        journals.close()

    # Network still down: the run stops at the first item, which stays queued as offline; nothing lost.
    async def unreachable(value, signature):
        raise Offline()
    sync, journals = syncer(env, unreachable)
    try:
        assert await sync.run_once() == {"synced": 0, "failed": 0, "online": False}
        rows = await journals(OUTDOOR).queued()
        assert rows[0]["reason"] == "offline" and len(rows) == 3
    finally:
        journals.close()

    # Online, but the store has no stock mapping for the stakes: that add is refused
    # with a safe code; its hand-off waits behind it; the unrelated quote still syncs.
    app, state = await cloud(env, monkeypatch)
    calls: list = []
    post, client = poster(app, calls)
    sync, journals = syncer(env, post)
    try:
        report = await sync.run_once()
        assert report == {"synced": 1, "failed": 1, "online": True}
        queued = {row["key"]: row for row in await journals(OUTDOOR).queued()}
        assert set(queued) == {"add_1", "co_1"}
        assert queued["add_1"]["reason"] == "rejected:invalid" and queued["co_1"]["reason"] is None
        assert "co_1" not in calls and not state["woo"].orders
        assert (await journals(OUTDOOR).get("req_ok"))["status"] == "synced"
        assert (await journals(OUTDOOR).counts())["failed"] == 1

        # A crash after the cloud started applying an item is never repeated silently.
        original = receiver.apply
        attempts = []

        async def crash_once(service, tenant, kind, body):
            if kind != "quote":
                return await original(service, tenant, kind, body)
            attempts.append(kind)
            raise RuntimeError("lost")
        monkeypatch.setattr(receiver, "apply", crash_once)
        await journals(FURNITURE).append("quote", "req_crash", {"payload": {"kind": "product", "product": {"id": "DESK-OAK"}},
                                                                "contact": {"name": "Expo Visitor"}}, stream="quote:req_crash")
        with pytest.raises(RuntimeError):
            await sync.run_once()
        monkeypatch.setattr(receiver, "apply", original)
        await sync.run_once()
        row = await journals(FURNITURE).get("req_crash")
        assert row["status"] == "queued" and row["reason"] == "uncertain" and attempts == ["quote"]
        assert not await state["store"].quotes_for(FURNITURE)
    finally:
        journals.close()
        await client.aclose()
        await state["http"].aclose()


def test_unset_setting_keeps_main_behaviour(tmp_path):
    env = write_box(tmp_path)
    for value in (None, "", "1", "True", "yes", "TRUE"):
        variant = {k: v for k, v in env.items() if k != "RIG_OFFLINE_BOX_ENABLED"}
        if value is not None:
            variant["RIG_OFFLINE_BOX_ENABLED"] = value
        assert settings.enabled(variant) is False
        with pytest.raises(ConfigError):
            create_app(variant)
        plain = FastAPI()
        assert receiver.mount(plain, variant) is False
        assert not [route for route in plain.routes if "offline-box" in getattr(route, "path", "")]
    # Main's cloud app: with the setting unset, its routes are exactly the routes without this module.
    script = ("import json, sys; sys.path[:0] = [sys.argv[1]]; import app\n"
              "def walk(routes, prefix=''):\n"
              "    for r in routes:\n"
              "        inner = getattr(r, 'original_router', None)\n"
              "        if inner is not None:\n"
              "            yield from walk(inner.routes, prefix + r.include_context.prefix)\n"
              "        else:\n"
              "            yield prefix + getattr(r, 'path', '')\n"
              "print(json.dumps(sorted(set(walk(app.app.routes)))))")
    clean = {k: v for k, v in os.environ.items() if not k.startswith("RIG_OFFLINE_BOX")}
    paths = json.loads(subprocess.run([sys.executable, "-c", script, str(ROOT / "agents/rig")], env=clean, cwd=str(ROOT),
                                      capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])
    assert "/v1/rig/offline-box/sync" not in paths and "/v1/rig/quote" in paths
    enabled = json.loads(subprocess.run([sys.executable, "-c", script, str(ROOT / "agents/rig")],
                                        env={**clean, "RIG_OFFLINE_BOX_ENABLED": "true"}, cwd=str(ROOT),
                                        capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1])
    assert sorted(set(enabled) - set(paths)) == ["/v1/rig/offline-box/sync"]


@pytest.mark.asyncio
async def test_every_existing_import_format_loads_from_a_local_file(tmp_path):
    from rigbox.retailer import Retailer
    store = MemoryStore()
    service = QuoteService(store, None, OfflineHandoff(), MemoryQuotes(store))
    samples = ROOT / "tests/fixtures/rig_feed_formats"
    shutil.copy(samples / "distributor.xlsx", tmp_path / "tools.xlsx")
    shutil.copy(FIXTURES / "furniture.csv", tmp_path / "furniture.csv")
    shutil.copy(FIXTURES / "outdoor.json", tmp_path / "outdoor.json")
    for index, (name, kind) in enumerate([("tools.xlsx", "xlsx"), ("furniture.csv", "csv"), ("outdoor.json", "json")]):
        tenant = f"30000000-0000-4000-8000-00000000010{index}"
        counts = await load_store(service, tmp_path, {"tenant_id": tenant, "catalogue": {"file": name, "format": kind,
                                                                                          "currency": "USD"}})
        assert counts["products"] >= 1
        receipts = await store.receipts(tenant)
        assert len(receipts) == 1 and receipts[0]["feed_id"] == "offline-box"
    assert isinstance(Retailer(service), Retailer)
    # A file outside the box folder is refused.
    with pytest.raises(ConfigError):
        await load_store(service, tmp_path, {"tenant_id": OUTDOOR, "catalogue": {"file": "../x.csv", "format": "csv"}})


def test_compose_profile_is_one_internal_box_on_4_cpu_8_gb():
    compose = yaml.safe_load((ROOT / "agents/rig/docker-compose.offline-box.yml").read_text())
    services = compose["services"]
    assert set(services) == {"rig-offline-box"}
    box = services["rig-offline-box"]
    assert box["profiles"] == ["offline-box"]
    assert not any(name.startswith("R2_") for name in box["environment"])
    assert box["cpus"] == 4 and box["mem_limit"] == "8g"
    assert box["environment"]["RIG_OFFLINE_BOX_ENABLED"] == "${RIG_OFFLINE_BOX_ENABLED:-}"
    assert box["command"][:2] == ["uvicorn", "rigbox.offline_box.app:app"]
    assert box["networks"] == ["offline-box"] and compose["networks"]["offline-box"]["internal"] is True
    assert "ports" not in box and box["read_only"] is True and box["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in box["security_opt"]
    assert "/health" in " ".join(box["healthcheck"]["test"])
    assert all(not str(volume).startswith("/") for volume in box["volumes"])


@pytest.mark.asyncio
async def test_staff_view_shows_each_approved_state_from_the_real_journal(tmp_path, monkeypatch):
    """Approved Figma states (24 Nov): each appears only for its journal condition."""
    from rigbox.offline_box import staff

    env = write_box(tmp_path)
    with NoNetworkBox(tmp_path, env) as box:
        assert box.client.get("/staff").status_code == 404  # Two stores: staff choose theirs.
        assert box.client.get("/staff", params={"store": "not-a-store"}).status_code == 404
        assert box.client.get("/staff/assets/stand-in.svg").status_code == 200
        assert box.client.get("/staff/assets/..%2Fapp.py.svg").status_code == 404
        empty = box.client.get("/staff", params={"store": OUTDOOR}).text
        assert "Store box" in empty and "This box is offline" not in empty and "<strong>Offline</strong><span>0 waiting to send</span>" in empty
        assert "Needs a connection" in empty and empty.count("disabled>") == 4
        for name in staff.CONNECTION_ACTIONS:
            assert f'alt="">{name}</button>' in empty

        box.call("POST", "/v1/rig/cart/add", OUTDOOR, json={"session": SESSION, "product_id": "TENT-2P", "quantity": 1})
        saved = box.client.get("/staff", params={"store": OUTDOOR}).text
        assert 'data-state="saved"' in saved and "Saved on this box" in saved
        assert "It&#39;s added to the store&#39;s cart when the box is back online." in saved
        assert '<p class="sb-title">Two-person tent</p><p class="sb-sku">TENT-2P</p><p class="sb-price">$249.00</p></div></div><p class="sb-foot">Saved</p>' in saved
        assert "<strong>Offline</strong><span>1 waiting to send</span>" in saved
        assert "This box is offline" in saved and "<strong>1</strong><p>waiting</p>" in saved
        assert 'data-state="handoff"' not in saved and "visitor@example.test" not in saved

        box.call("POST", "/v1/rig/cart/checkout", OUTDOOR, json={"session": SESSION})
        box.call("POST", "/v1/rig/quote", OUTDOOR, json={"product_id": "LANTERN", "contact": {"name": "Expo Visitor", "email": "visitor@example.test"}})
        waiting = box.client.get("/staff", params={"store": OUTDOOR}).text
        assert 'data-state="handoff"' in waiting and "Ready to send to the store" in waiting
        assert "Saved on this box. It goes to the store as soon as the box is back online." in waiting
        assert "<p>TENT-2P</p><p>Two-person tent</p>" in waiting and "<p>Waiting to send</p>" in waiting
        assert 'data-state="saved"' not in waiting  # The hand-off now carries that line.
        assert "<strong>Offline</strong><span>3 waiting to send</span>" in waiting and "<strong>3</strong>" in waiting
        assert "Camp lantern" in waiting and "visitor@example.test" not in waiting and "Expo Visitor" not in waiting
        furniture = box.client.get("/staff", params={"store": FURNITURE}).text
        assert "Two-person tent" not in furniture  # One store never sees another's items.

    app, state = await cloud(env, monkeypatch)
    calls: list = []
    post, client = poster(app, calls)
    sync, journals = syncer(env, post)
    try:
        original = receiver.apply

        async def lost_quote(service, tenant, kind, body):
            if kind == "quote":
                raise RuntimeError("lost")
            return await original(service, tenant, kind, body)
        monkeypatch.setattr(receiver, "apply", lost_quote)
        with pytest.raises(RuntimeError):
            await sync.run_once()
        monkeypatch.setattr(receiver, "apply", original)
        # The cart synced before the lost quote; the quote now comes back uncertain.
        assert await sync.run_once() == {"synced": 0, "failed": 1, "online": True}
        assert len(state["woo"].orders) == 1
        products = {p["sku"]: p["name"] for p in await state["store"].products(OUTDOOR)}
        online = await staff.staff_state(journals(OUTDOOR), products, True)
        assert [card["state"] for card in online["cards"]] == ["uncertain", "sent"] and online["waiting"] == 0
        page = staff.render(online)
        assert "Sent to the store" in page and "The store has it and takes it from here." in page
        handoff = next(row for row in await journals(OUTDOOR).stream_all() if row["kind"] == "cart_handoff")
        assert f"<p>Sent {staff._time(handoff['synced_at'])}</p>" in page and staff._time(handoff["synced_at"])
        assert "Check this item" in page and "<p>Needs staff to check</p>" in page and "<p>LANTERN</p><p>Camp lantern</p>" in page
        assert "We couldn&#39;t confirm it reached the store, so it won&#39;t be sent again automatically." in page
        assert "Offline" not in page and "Needs a connection" not in page and "This box is offline" not in page
        # As the state says: an uncertain item is not sent again automatically.
        sent = len(calls)
        assert await sync.run_once() == {"synced": 0, "failed": 0, "online": True} and len(calls) == sent
        assert (await journals(OUTDOOR).get(handoff["key"]))["status"] == "synced"
    finally:
        journals.close()
        await client.aclose()
        await state["http"].aclose()

@pytest.mark.asyncio
async def test_staff_serves_only_registered_regular_files(tmp_path, monkeypatch):
    from rigbox.offline_box import staff
    assets = tmp_path / "icons"
    assets.mkdir()
    outside = tmp_path / "outside.svg"
    outside.write_text("outside")
    (assets / "check.svg").write_text("<svg/>")
    (assets / "send.svg").symlink_to(outside)
    monkeypatch.setattr(staff, "ASSETS", assets)
    app = FastAPI()
    staff.mount(app)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://box") as client:
        assert (await client.get("/staff/assets/check.svg")).text == "<svg/>"
        for invalid in ("../outside", str(outside), "a%2Fb", "a%5Cb", "send"):
            response = await client.get(f"/staff/assets/{invalid}.svg")
            assert response.status_code == 404
