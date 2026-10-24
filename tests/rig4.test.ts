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
    linkUrl: "", linkRequestId: null, linkError: null,
    quote: null, message: null, customizedTiers: [],
  };
}

describe("RIG-4 live data and delivery", () => {
  it.each(["results", "explore"] as const)("labels %s only when sample is true", (screen) => {
    expect(renderView(view(false, screen))).not.toContain("SAMPLE DATA");
    expect(renderView(view(true, screen))).toContain("SAMPLE DATA");
  });

  it("shows shopper receipt copy and never exposes retailer portal links", () => {
    const pending = view(false, "results");
    pending.quote = {
      kind: "product", title: product.name, name: "", email: "", totalLabel: "R 100",
      error: null, requestId: "req_sample",
      ack: { request_id: "req_sample", delivery: "pending", portal_url: "javascript:alert(1)" },
    };
    expect(renderView(pending)).toContain("We&#39;ve got your request. The store will be in touch.");
    expect(renderView(pending)).not.toContain("javascript:");
    pending.quote.ack!.portal_url = "https://portal.example/quotes";
    expect(renderView(pending)).not.toContain("portal.example");
    pending.quote.ack!.delivery = "sent";
    expect(renderView(pending)).toContain("Request received. Reference");
    expect(renderView(pending)).not.toContain("We&#39;ve got your request. The store will be in touch.");
  });

  it("sends a missing-product contact and counts only committed swaps", async () => {
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({ request_id: "req_sample" })));
    const client = new RigClient({ apiBase: "https://rig.example", key: "rk_pub_sample", fetchImpl });
    const contact = { name: "Sample Shopper", email: "sample@example.com", phone: "+1 202-555-0123" };
    await client.linkQuote({ url: "https://example.com/item", note: "Please source it", contact });
    await client.swap(setup, "Part");
    await client.swap(setup, "Part", true);
    const calls = fetchImpl.mock.calls as unknown as [string, RequestInit][];
    expect(JSON.parse(String(calls[0]?.[1].body)).contact).toEqual(contact);
    expect(JSON.parse(String(calls[1]?.[1].body)).commit).toBe(false);
    expect(JSON.parse(String(calls[2]?.[1].body)).commit).toBe(true);
  });
});

it("uses themed delivery text, including requests needing store attention", () => {
  const state = view(false, "results");
  state.theme = { ...customNation, copy: { ...customNation.copy,
    quotePending: "Saved <pending>", quoteNeedsPerson: "Contact <shop>" } };
  state.quote = { kind: "product", title: "", totalLabel: "", name: "", email: "", error: null,
    requestId: "req_sample", ack: { request_id: "req_sample", delivery: "pending", portal_url: "https://portal.example" } };
  expect(renderView(state)).toContain("Saved &lt;pending&gt;");
  expect(renderView(state)).not.toContain("portal.example");
  state.quote.ack!.delivery = "needs_person";
  expect(renderView(state)).toContain("Contact &lt;shop&gt;");
});

it("has one sample label, selected state, and singular setup wording", () => {
  const state = view(true, "results");
  expect(renderView(state).match(/SAMPLE DATA/g)).toHaveLength(1);
  expect(renderView(state)).toContain("Selected ✓");
  expect(renderView(state)).not.toContain('data-action="explore"');
  state.screen = "setup";
  state.setups = [setup];
  expect(renderView(state)).toContain("1 option</h2>");
  expect(renderView(state).match(/SAMPLE DATA/g)).toHaveLength(1);
  expect(renderView(state)).toContain("✓ Approved parts only");
  state.product = product;
  state.setups = [{ ...setup, parts: [{ role: "part", product: { ...product, attributes: { sample: true } } }] }];
  expect(renderView(state).match(/SAMPLE DATA/g)).toHaveLength(1);
});

it("orders all missing-product fields before the request button", () => {
  const state = view(false, "results");
  state.screen = "missing";
  const html = renderView(state);
  const positions = ['id="link-url"', 'id="link-name"', 'id="link-email"', 'id="link-phone"', '>Request a quote</button>']
    .map((needle) => html.indexOf(needle));
  expect(positions.every((position) => position >= 0)).toBe(true);
  expect(positions).toEqual([...positions].sort((a, b) => a - b));
});

it("sends one-off search receipts without the query or a visitor identifier", async () => {
  const fetchImpl = vi.fn(async () => new Response('{"counted":true}'));
  const client = new RigClient({ apiBase: "https://rig.example", key: "rk_pub_sample", fetchImpl });
  await client.settledSearch("event-id", true);
  const calls = fetchImpl.mock.calls as unknown as [string, RequestInit][];
  expect(calls[0]?.[0]).toBe("https://rig.example/v1/rig/search-events");
  expect(JSON.parse(String(calls[0]?.[1].body))).toEqual({ event_id: "event-id", no_results: true });
});
