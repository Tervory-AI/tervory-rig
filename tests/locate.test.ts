import { describe, expect, it, vi } from "vitest";
import { RigClient } from "../widget/src/api/client";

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
