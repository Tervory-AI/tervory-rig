import { describe, expect, it, vi } from "vitest";
import { RigClient } from "../widget/src/api/client";
import type { Product, Setup } from "../widget/src/api/types";
import { customNation } from "../widget/src/theme/themes";
import { renderView, type View } from "../widget/src/ui/render";

const product: Product = {
  id: "CORE-1", name: "Core One", brand: "Sample", category: "core", image: "",
  price: { amount: 100, currency: "ZAR", indicative: true }, attributes: {},
};
const setup: Setup = {
  tier: "essential", label: "A simple setup", parts: [{ role: "core", product }],
  total: product.price, why: ["Approved parts only"],
};

function view(sample: boolean, screen: "results" | "explore"): View {
  const item = { ...product, attributes: { sample } };
  return {
    theme: customNation, screen, query: "Core", results: [item], selectedId: item.id,
    product: item, setups: [], activeTier: null, graph: { centre: item, branches: [] },
    expanded: [], swap: null, askQuestion: "", askAnswer: null, askCites: "",
    linkUrl: "", linkNote: "", linkRequestId: null, linkError: null,
    quote: null, message: null, customizedTiers: [],
  };
}

describe("RIG-4 live data and delivery", () => {
  it.each(["results", "explore"] as const)("labels %s only when sample is true", (screen) => {
    expect(renderView(view(false, screen))).not.toContain("SAMPLE DATA");
    expect(renderView(view(true, screen))).toContain("SAMPLE DATA");
  });

  it("shows stored but pending handoffs and escapes the retailer portal", () => {
    const pending = view(false, "results");
    pending.quote = {
      kind: "product", title: product.name, name: "", email: "", totalLabel: "R 100",
      error: null, requestId: "req_sample",
      ack: { request_id: "req_sample", delivery: "pending", portal_url: "javascript:alert(1)" },
    };
    expect(renderView(pending)).toContain("Delivery to the retailer is pending");
    expect(renderView(pending)).not.toContain("javascript:");
    pending.quote.ack!.portal_url = "https://portal.example/quotes";
    expect(renderView(pending)).toContain('href="https://portal.example/quotes"');
    pending.quote.ack!.delivery = "sent";
    expect(renderView(pending)).toContain("Request received. Reference");
    expect(renderView(pending)).not.toContain("Delivery to the retailer is pending");
  });

  it("sends a missing-product contact and counts only committed swaps", async () => {
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({ request_id: "req_sample" })));
    const client = new RigClient({ apiBase: "https://rig.example", key: "rk_pub_sample", fetchImpl });
    const contact = { name: "Sample Shopper", email: "sample@example.com" };
    await client.linkQuote({ url: "https://example.com/item", note: "Please source it", contact });
    await client.swap(setup, "Part");
    await client.swap(setup, "Part", true);
    const calls = fetchImpl.mock.calls as unknown as [string, RequestInit][];
    expect(JSON.parse(String(calls[0]?.[1].body)).contact).toEqual(contact);
    expect(JSON.parse(String(calls[1]?.[1].body)).commit).toBe(false);
    expect(JSON.parse(String(calls[2]?.[1].body)).commit).toBe(true);
  });
});
