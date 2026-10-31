import { describe, expect, it, vi } from "vitest";
import { RigClient } from "../widget/src/api/client";
import type { Product } from "../widget/src/api/types";
import { neutral } from "../widget/src/theme/themes";
import { availabilityChip, renderView, type View } from "../widget/src/ui/render";

describe("supplier locate client", () => {
  it("posts only the store product identifier to the public locate route", async () => {
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({
      status: "available_to_order", eta: null, price: { amount: "56.25", currency: "USD" },
    }), { status: 200 }));
    const client = new RigClient({ apiBase: "https://offline.example", key: "public-test-role", fetchImpl });
    expect(await client.locate("store-product")).toEqual({
      status: "available_to_order", eta: null, price: { amount: "56.25", currency: "USD" },
    });
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("https://offline.example/v1/rig/locate");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ product_id: "store-product" });
  });

  it("does not manufacture a supplier observation in offline mode", async () => {
    const fetchImpl = vi.fn();
    const client = new RigClient({ apiBase: "mock", key: "public-test-role", fetchImpl });
    expect(await client.locate("store-product")).toEqual({ status: "unavailable" });
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});

describe("live locate confirm client", () => {
  it("posts only the product identifier to the confirm route and returns the public hold", async () => {
    const body = {
      status: "available_to_order", eta: "2026-11-12",
      price: { amount: "5400.00", currency: "ZAR" },
      expires_at: "2026-10-31T20:15:00Z", hold: "opaque.hold.value",
    };
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify(body), { status: 200 }));
    const client = new RigClient({ apiBase: "https://offline.example/", key: "public-test-role", fetchImpl });
    expect(await client.locateConfirm("store-product")).toEqual(body);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("https://offline.example/v1/rig/locate/confirm");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ product_id: "store-product" });
  });

  it("surfaces a store that has not switched Locate on as an error, not a fake availability", async () => {
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({
      error: { code: "locate_disabled", message: "Not offered by this store." },
    }), { status: 403 }));
    const client = new RigClient({ apiBase: "https://offline.example", key: "public-test-role", fetchImpl });
    await expect(client.locateConfirm("store-product")).rejects.toMatchObject({ code: "locate_disabled", status: 403 });
  });

  it("never manufactures a live observation or a hold in offline mode", async () => {
    const fetchImpl = vi.fn();
    const client = new RigClient({ apiBase: "mock", key: "public-test-role", fetchImpl });
    expect(await client.locateConfirm("store-product")).toEqual({ status: "unavailable" });
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});

describe("availability chip", () => {
  const product = (availability?: Product["availability"]): Product => ({
    id: "p1", name: "Item", brand: "Brand", category: "cat", image: "",
    price: { amount: 10, currency: "USD", indicative: true },
    attributes: {}, ...(availability ? { availability } : {}),
  });
  const view = { theme: neutral } as unknown as View;

  it("shows the founder copy with the ETA only when the API gives one", () => {
    expect(availabilityChip(view, product({ status: "available_to_order", eta: "12 Nov" })))
      .toBe('<span class="availability" data-availability="available_to_order">Available to order, ETA 12 Nov</span>');
    expect(availabilityChip(view, product({ status: "available_to_order", eta: null })))
      .toContain(">Available to order</span>");
  });

  it("renders nothing for other statuses or when Locate is off", () => {
    expect(availabilityChip(view, product())).toBe("");
    expect(availabilityChip(view, product({ status: "check_with_store" }))).toBe("");
    expect(availabilityChip(view, product({ status: "unavailable" }))).toBe("");
    expect(availabilityChip(view, product({ status: "in_stock" }))).toBe("");
  });

  it("escapes the ETA and has no accept or checkout control", () => {
    const html = availabilityChip(view, product({ status: "available_to_order", eta: "<b>x</b>" }));
    expect(html).toContain("&lt;b&gt;x&lt;/b&gt;");
    expect(html).not.toMatch(/button|accept|checkout|data-action/i);
  });

  it("puts the chip on a result card beside the brand", () => {
    const html = renderView({
      ...emptyView(), screen: "results", query: "item",
      results: [product({ status: "available_to_order", eta: "12 Nov" })],
    });
    expect(html).toContain("Available to order, ETA 12 Nov");
    expect(html).not.toMatch(/data-action="(accept|checkout|locate)/);
  });
});

function emptyView(): View {
  return {
    theme: neutral, query: "", screen: "home", results: [], selectedId: null, product: null,
    setups: [], activeTier: null, graph: null, expanded: [], swap: null, askQuestion: "",
    askAnswer: null, askCites: "", linkUrl: "", linkRequestId: null, linkError: null,
    quote: null, message: null, customizedTiers: [],
  };
}
