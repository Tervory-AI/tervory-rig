import { expect, test } from "@playwright/test";

for (const width of [390, 1440]) {
  test(`Explore heading, Escape and browser history restore views at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.addInitScript(() => history.replaceState({ retailerRoute: "catalogue" }, ""));
    await page.goto("/demo/index.html");
    const initialLength = await page.evaluate(() => history.length);
    const url = page.url();
    await page.getByRole("searchbox").fill("staccato");
    await page.getByRole("searchbox").press("Enter");
    await page.locator(".card", { hasText: "Staccato P" }).getByRole("button", { name: "Complete my setup" }).click();
    const featured = page.locator(".setup.featured");
    await featured.getByRole("button", { name: /^Swap/ }).first().click();
    await featured.getByRole("button", { name: "Holosun 507C X2" }).click();
    await expect(featured.getByText("R 90 200")).toBeVisible();
    const explore = page.getByRole("button", { name: "Explore", exact: true });
    const back = page.getByRole("button", { name: "Find it. We source it. Back to setups", exact: true });
    await explore.click();
    await expect(page.locator(".graph-canvas")).toBeVisible();
    await expect(back.locator(".sr")).toHaveText("Back to setups");
    await back.press("Space");
    await expect(featured.getByText("R 90 200")).toBeVisible();
    await expect(explore).toBeFocused();
    expect(page.url()).toBe(url);

    await page.goForward();
    await expect(back).toBeFocused();
    // Escape closes a modal first; the next Escape returns to setups.
    await page.locator('[data-action="quote-setup"]').click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.locator(".graph-canvas")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(featured.getByText("R 90 200")).toBeVisible();
    await expect(explore).toBeFocused();

    await page.goForward();
    await expect(page.locator(".graph-canvas")).toBeVisible();
    await page.goBack();
    await expect(featured.getByText("R 90 200")).toBeVisible();
    await page.goBack();
    await expect(page.locator(".card")).toHaveCount(3);
    expect(await page.evaluate(() => history.length)).toBe(initialLength + 2);
    expect(await page.evaluate(() => history.state.retailerRoute)).toBe("catalogue");
    // No query, catalogue, contact or embed key is serialized to browser history.
    expect(await page.evaluate(() => Object.entries(history.state)
      .filter(([key]) => key.startsWith("__tervoryRig")).map(([, value]) => typeof value))).toEqual(["number"]);
    expect(page.url()).toBe(url);
  });
}
