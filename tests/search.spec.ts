import { expect, test, type Page } from "@playwright/test";

const product = { id: "core", name: "Core One", brand: "Sample", category: "Core", image: "",
  price: { amount: 74900, currency: "ZAR", indicative: true }, attributes: {} };
const setup = { tier: "essential", label: "Simple", parts: [{ role: "Core", product }],
  total: product.price, why: ["✓ Approved fit"] };

async function prepare(page: Page, cryptoMode: "fallback" | "broken" = "fallback") {
  const receipts: Record<string, unknown>[] = [];
  const searches: string[] = [];
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript((mode) => {
    Object.defineProperty(crypto, "randomUUID", { value: undefined });
    if (mode === "broken") Object.defineProperty(crypto, "getRandomValues", { value: () => { throw new Error("Unavailable"); } });
  }, cryptoMode);
  await page.route("**/v1/rig/**", async (route) => {
    const url = new URL(route.request().url());
    let body: unknown;
    if (url.pathname.endsWith("/search-events")) {
      receipts.push(route.request().postDataJSON()); body = { counted: true };
    } else if (url.pathname.endsWith("/search")) {
      searches.push(url.searchParams.get("q") ?? ""); body = { results: [product] };
    } else if (url.pathname.endsWith("/setups")) body = { setups: [setup] };
    else if (url.pathname.includes("/graph/")) body = { centre: product, branches: [] };
    else body = { ...product, categories_that_fit: [] };
    await route.fulfill({ json: body });
  });
  await page.goto("/demo/index.html");
  await page.locator("tervory-rig").evaluate((el) => el.setAttribute("api-base", ""));
  await page.clock.install();
  await page.clock.pauseAt(new Date());
  return { receipts, searches, errors };
}

async function typeahead(page: Page, query: string) {
  await page.getByRole("searchbox").fill(query);
  await page.clock.runFor(250);
  await expect(page.locator(".card")).toHaveCount(1);
  await expect(page.locator(".meta-row")).toContainText(`“${query}”`);
}

test("five alternating typeahead searches replace history; only setup and Explore add entries", async ({ page }) => {
  await prepare(page);
  const initialLength = await page.evaluate(() => history.length);
  const url = page.url();
  await page.route("**/search?**", (route) => route.fulfill({ json: {
    results: new URL(route.request().url()).searchParams.get("q")?.startsWith("missing") ? [] : [product],
  } }));
  for (const query of ["core", "missing one", "core again", "missing two", "core final"]) {
    await page.getByRole("searchbox").fill(query);
    await page.clock.runFor(250);
    if (query.startsWith("missing")) await expect(page.locator(".link-form")).toBeVisible();
    else await expect(page.locator(".meta-row")).toContainText(`“${query}”`);
    expect(await page.evaluate(() => history.length)).toBe(initialLength);
  }
  await page.locator('[data-action="complete"]').click();
  await expect(page.locator(".setup")).toHaveCount(1);
  expect(await page.evaluate(() => history.length)).toBe(initialLength + 1);
  await page.locator('[data-action="explore"]').click();
  await expect(page.locator(".graph-canvas")).toBeVisible();
  expect(await page.evaluate(() => history.length)).toBe(initialLength + 2);
  // Searching out of Explore replaces it too, including clearing to Home.
  await page.getByRole("searchbox").fill("missing three");
  await page.clock.runFor(250);
  await expect(page.locator(".link-form")).toBeVisible();
  await page.getByRole("searchbox").fill("");
  await expect(page.locator(".steps")).toBeVisible();
  expect(await page.evaluate(() => history.length)).toBe(initialLength + 2);
  await page.goBack();
  await expect(page.locator(".setup")).toHaveCount(1);
  await page.goBack();
  await expect(page.locator(".meta-row")).toContainText("“core final”");
  expect(page.url()).toBe(url);
});

test("HTTP/older Safari fallback, settlement, and edit-back deduplication", async ({ page }) => {
  const { receipts, searches, errors } = await prepare(page);
  await typeahead(page, "core");
  await page.clock.runFor(749);
  expect(receipts).toHaveLength(0);
  await page.clock.runFor(1);
  await expect.poll(() => receipts.length).toBe(1);
  expect(receipts[0]?.event_id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  expect(Object.keys(receipts[0]!).sort()).toEqual(["event_id", "no_results"]);
  await typeahead(page, "cor");
  await typeahead(page, "core");
  await page.clock.runFor(1000);
  expect(receipts).toHaveLength(1);
  await page.getByRole("searchbox").press("Enter");
  await expect.poll(() => searches.length).toBe(4);
  expect(receipts).toHaveLength(1);
  await typeahead(page, "other");
  await page.clock.runFor(750);
  await expect.poll(() => receipts.length).toBe(2);
  expect(receipts[1]?.event_id).not.toBe(receipts[0]?.event_id);
  expect(errors).toEqual([]);
});

test("failed receipt ID creation cannot break submitted or typeahead search", async ({ page }) => {
  const { receipts, errors } = await prepare(page, "broken");
  await typeahead(page, "core");
  await page.clock.runFor(1000);
  await page.getByRole("searchbox").fill("other");
  await page.getByRole("searchbox").press("Enter");
  await expect(page.locator(".meta-row")).toContainText("other");
  expect(receipts).toHaveLength(0);
  expect(errors).toEqual([]);
});

for (const destination of ["complete", "quote-product", "explore"] as const) {
  test(`${destination} cancels abandoned debounce and settlement`, async ({ page }) => {
    const { receipts, searches, errors } = await prepare(page);
    await typeahead(page, "core");
    if (destination === "explore") {
      await page.locator('[data-action="complete"]').click();
      await expect(page.locator(".setup")).toHaveCount(1);
    }
    const before = receipts.length;
    await page.getByRole("searchbox").fill("abandoned");
    await page.clock.runFor(100);
    await page.locator(`[data-action="${destination}"]`).click();
    const target = destination === "complete" ? ".setup" : destination === "explore" ? ".graph-canvas" : '[role="dialog"]';
    await expect(page.locator(target)).toBeVisible();
    await page.clock.runFor(2000);
    await expect(page.locator(target)).toBeVisible();
    expect(searches).toEqual(["core"]);
    expect(receipts).toHaveLength(before);
    expect(errors).toEqual([]);
  });
}

test("leaving results invalidates an in-flight search response", async ({ page }) => {
  const { receipts } = await prepare(page);
  await typeahead(page, "core");
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  let started = false;
  await page.route("**/search?**", async (route) => {
    started = true;
    await gate;
    await route.fulfill({ json: { results: [product] } });
  });
  await page.getByRole("searchbox").fill("abandoned");
  await page.clock.runFor(250);
  await expect.poll(() => started).toBe(true);
  await page.locator('[data-action="quote-product"]').click();
  release();
  await page.clock.runFor(2000);
  await expect(page.getByRole("dialog")).toBeVisible();
  expect(receipts).toHaveLength(0);
});

test("Back cancels a pending Explore load; Forward can finish that view", async ({ page }) => {
  await prepare(page);
  await typeahead(page, "core");
  await page.locator('[data-action="complete"]').click();
  await expect(page.locator(".setup")).toHaveCount(1);
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  let requests = 0;
  await page.route("**/graph/core", async (route) => {
    requests += 1;
    if (requests === 1) await gate;
    await route.fulfill({ json: { centre: product, branches: [] } });
  });
  await page.locator('[data-action="explore"]').click();
  await expect.poll(() => requests).toBe(1);
  await page.getByRole("button", { name: "Find it. We source it. Back to setups", exact: true }).click();
  await expect(page.locator(".setup")).toHaveCount(1);
  release();
  await expect(page.locator(".graph-canvas")).toHaveCount(0);
  await page.goForward();
  await expect.poll(() => requests).toBe(2);
  await expect(page.locator(".panel-kicker")).toContainText("essential");
  await expect(page.locator(".status")).toHaveCount(0);
});

test("heading and Escape still work when the retailer owns primitive history state", async ({ page }) => {
  await prepare(page);
  await page.evaluate(() => history.replaceState("retailer-route", ""));
  await typeahead(page, "core");
  await page.locator('[data-action="complete"]').click();
  for (const action of ["heading", "escape"]) {
    await page.locator('[data-action="explore"]').click();
    const heading = page.getByRole("button", { name: "Find it. We source it. Back to setups", exact: true });
    if (action === "heading") await heading.click();
    else await heading.press("Escape");
    await expect(page.locator(".setup")).toHaveCount(1);
  }
  expect(await page.evaluate(() => history.state)).toBe("retailer-route");
});

for (const width of [390, 1440]) {
  test(`More is plain text when all returned parts are visible at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await prepare(page);
    await page.route("**/graph/core", (route) => route.fulfill({ json: { centre: product,
      branches: [0, 1, 4].map((count) => ({ category: `Category ${count}`, count: 20,
        products: Array.from({ length: count }, (_, i) => ({ ...product, id: `part-${count}-${i}` })),
      })),
    } }));
    await typeahead(page, "core");
    await page.locator('[data-action="complete"]').click();
    await page.locator('[data-action="explore"]').click();
    for (const count of [0, 1, 4]) {
      const row = page.locator(".branch-row").filter({ hasText: `Category ${count}` });
      await row.locator(".branch").click();
      await expect(row.locator(".g-chip")).toHaveCount(count);
      const more = row.locator(".more");
      await expect(more).toHaveText(`+ ${20 - count} more fitted category ${count}`);
      expect(await more.evaluate((el) => el.tagName)).toBe("SPAN");
      await expect(more).not.toHaveAttribute("tabindex");
      await expect(more).not.toHaveAttribute("aria-expanded");
      await expect(row.getByRole("button", { name: /^\+/ })).toHaveCount(0);
    }
  });

  test(`Ask sends with Enter, keeps Shift+Enter and composition at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await prepare(page);
    const questions: string[] = [];
    let release!: () => void;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    await page.route("**/ask", async (route) => {
      questions.push(route.request().postDataJSON().question);
      await gate;
      await route.fulfill({ json: { answer: "Approved answer", cites: ["core"] } });
    });
    await typeahead(page, "core");
    await page.locator('[data-action="complete"]').click();
    await page.locator('[data-action="explore"]').click();
    const ask = page.locator("#ask-q");
    await expect(ask).toHaveCSS("resize", "none");
    await ask.fill("Will it fit?");
    await ask.press("Shift+Enter");
    await expect(ask).toHaveValue("Will it fit?\n");
    await ask.pressSequentially("For travel");
    await ask.dispatchEvent("keydown", { key: "Enter", isComposing: true });
    expect(questions).toEqual([]);
    await ask.press("Enter");
    await expect.poll(() => questions.length).toBe(1);
    await ask.press("Enter");
    await expect(ask).toHaveValue("Will it fit?\nFor travel");
    release();
    await expect(page.locator(".answer")).toContainText("Approved answer");
    await expect(ask).toBeFocused();
    expect(questions).toEqual(["Will it fit?\nFor travel"]);
  });

  test(`graph controls, geometry and setup details at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await prepare(page);
    const parts = Array.from({ length: 5 }, (_, i) => ({ ...product, id: `part-${i}`, name: `Part ${i}`, category: "Holsters" }));
    await page.route("**/setups", (route) => route.fulfill({ json: { setups: [{ ...setup,
      parts: [...setup.parts, { role: "Part", product: parts[0] }] }] } }));
    await page.route("**/graph/core", (route) => route.fulfill({ json: { centre: product, branches: [
      { category: "Holsters", count: 24, products: parts },
      ...["Red dots", "Weapon lights", "Magazines"].map((category) => ({ category, count: 12, products: [] })),
    ] } }));
    await typeahead(page, "core");
    await page.locator('[data-action="complete"]').click();
    await expect(page.locator(".setup")).toHaveCount(1);
    await expect(page.locator(".fit-line")).toHaveText("✓ Approved fit");
    await expect(page.locator(".chosen .photo")).toHaveText("PHOTO");
    expect(await page.locator("h3").evaluate((el) => getComputedStyle(el).margin)).toBe("0px");
    await page.locator('[data-action="explore"]').click();
    await expect(page.locator(".g-chip")).toHaveCount(4);
    const more = page.locator(".more");
    await expect(more).toHaveText("+ 20 more fitted holsters");
    await expect(more).toHaveAccessibleName("+ 20 more fitted holsters");
    await expect(more).toHaveAttribute("aria-expanded", "false");
    await more.focus();
    await page.keyboard.press("Enter");
    await expect(page.locator(".g-chip")).toHaveCount(5);
    await expect(more).toBeFocused();
    await expect(more).toHaveAttribute("aria-expanded", "true");
    await expect(more).toHaveAccessibleName("+ 20 more fitted holsters");
    await page.keyboard.press("Enter");
    await expect(page.locator(".g-chip")).toHaveCount(4);
    await expect(more).toBeFocused();
    await expect(page.locator(".connectors path.on")).toHaveCount(2);
    await expect(page.locator(".connectors path").last()).toHaveClass("on");
    const geometry = await page.locator("tervory-rig").evaluate((host) => {
      const root = host.shadowRoot!;
      const centre = root.querySelector(".centre")!.getBoundingClientRect();
      const canvas = root.querySelector(".graph-canvas")!.getBoundingClientRect();
      const paths = [...root.querySelectorAll<SVGPathElement>(".connectors path")];
      const catFits = [...root.querySelectorAll<HTMLElement>(".cat")].every((el) => {
        const box = el.getBoundingClientRect(), parent = el.parentElement!.getBoundingClientRect();
        return box.right <= parent.right - 5 && box.height < 20;
      });
      const ask = root.querySelector<HTMLTextAreaElement>("#ask-q")!;
      const copy = document.createElement("textarea");
      copy.style.cssText = getComputedStyle(ask).cssText;
      // Use the actual control's dimensions and font to check the full placeholder.
      copy.style.width = `${ask.clientWidth}px`;
      copy.style.font = getComputedStyle(ask).font;
      copy.style.padding = getComputedStyle(ask).padding;
      copy.style.lineHeight = getComputedStyle(ask).lineHeight;
      copy.rows = ask.rows;
      copy.value = ask.placeholder;
      root.append(copy);
      const askFits = copy.scrollHeight <= copy.clientHeight + 1;
      copy.remove();
      const mobilePathsClear = paths.every((path) => {
        for (let n = 0; n <= 100; n++) {
          const point = path.getPointAtLength(path.getTotalLength() * n / 100);
          if (point.y + canvas.top < centre.bottom - 1) return false;
        }
        return true;
      });
      return { catFits, askFits, mobilePathsClear,
        overflow: root.querySelector(".shell")!.scrollWidth > host.clientWidth,
        nowrap: [...root.querySelectorAll(".amount")].every((el) => getComputedStyle(el).whiteSpace === "nowrap"),
        accent: getComputedStyle(host).getPropertyValue("--rig-accent").trim(),
        selectedStroke: getComputedStyle(root.querySelector("path.on")!).stroke };
    });
    expect(geometry.catFits).toBe(true);
    expect(geometry.askFits).toBe(true);
    expect(geometry.overflow).toBe(false);
    expect(geometry.nowrap).toBe(true);
    expect(geometry.selectedStroke).toBe("rgb(173, 50, 44)");
    if (width === 390) expect(geometry.mobilePathsClear).toBe(true);
  });
}
