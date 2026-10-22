import { expect, test } from "@playwright/test";

for (const theme of ["custom-nation", "neutral"]) {
  for (const width of [390, 1440]) {
    test(`missing-product contact validation in ${theme} at ${width}`, async ({ page }) => {
      const sent: Record<string, unknown>[] = [];
      await page.setViewportSize({ width, height: 900 });
      await page.route("**/v1/rig/**", async (route) => {
        if (route.request().url().endsWith("/link-quote")) {
          sent.push(route.request().postDataJSON());
          await route.fulfill({ json: { request_id: "req_sample", delivery: "pending" } });
        } else await route.fulfill({ json: { results: [] } });
      });
      await page.goto("/demo/index.html");
      await page.locator("tervory-rig").evaluate((el, selected) => {
        el.setAttribute("theme", selected);
        el.setAttribute("api-base", "");
      }, theme);
      await page.getByRole("searchbox").fill("missing item");
      await page.getByRole("searchbox").press("Enter");
      await expect(page.locator(".link-form input")).toHaveCount(4);
      await expect(page.locator(".link-form textarea")).toHaveCount(0);
      await expect(page.locator(".link-form label")).toHaveText(["Link", "Name", "Email", "Phone"]);
      const email = page.getByRole("textbox", { name: "Email", exact: true });
      const phone = page.getByRole("textbox", { name: "Phone", exact: true });
      const submit = page.getByRole("button", { name: "Request a quote", exact: true });
      await page.getByRole("textbox", { name: "Link", exact: true }).fill("https://example.com/item");
      await page.getByRole("textbox", { name: "Name", exact: true }).fill("Sample Shopper");
      await submit.click();
      await expect(email).toHaveAccessibleDescription("Enter your email address.");
      await expect(phone).toHaveAccessibleDescription("Enter your phone number.");
      await expect(email).toHaveAttribute("aria-invalid", "true");
      await expect(phone).toHaveAttribute("aria-invalid", "true");
      await expect(email).toBeFocused();
      expect(sent).toHaveLength(0);

      for (const address of ["not-an-email", "name@domain", "name@.com"]) {
        await email.fill(address);
        await phone.fill("123");
        await submit.click();
        await expect(email).toHaveAccessibleDescription("Enter a valid email address, such as name@example.com.");
        await expect(phone).toHaveAccessibleDescription("Enter a valid phone number with 7 to 15 digits.");
        expect(sent).toHaveLength(0);
      }
      await email.fill("sample@example.com");
      await expect(email).not.toHaveAttribute("aria-invalid", "true");
      await expect(page.locator("#link-email-error")).toHaveCount(0);
      for (const number of ["call me", "+1 202-CALL-NOW", "++12025550123", "(12025550123", "1234567890123456"]) {
        await phone.fill(number);
        await submit.click();
        await expect(phone).toBeFocused();
        await expect(phone).toHaveAccessibleDescription("Enter a valid phone number with 7 to 15 digits.");
        expect(sent).toHaveLength(0);
      }
      const bounds = await page.locator(".link-form").evaluate((form) => {
        const input = form.querySelector("#link-phone")!.getBoundingClientRect();
        const error = form.querySelector("#link-phone-error")!.getBoundingClientRect();
        return { nearby: error.top >= input.bottom && error.top - input.bottom < 12,
          overflow: form.scrollWidth > form.clientWidth };
      });
      expect(bounds).toEqual({ nearby: true, overflow: false });
      await phone.fill("+1 (202) 555-0123");
      await expect(phone).not.toHaveAttribute("aria-invalid", "true");
      await expect(page.locator("#link-phone-error")).toHaveCount(0);
      await submit.click();
      await expect(page.locator(".ack")).toContainText("We've got your request. The store will be in touch.");
      expect(sent).toEqual([{ url: "https://example.com/item", note: "", contact: {
        name: "Sample Shopper", email: "sample@example.com", phone: "+1 (202) 555-0123",
      } }]);
      await expect(submit).toBeDisabled();
      await expect(submit).toHaveCSS("opacity", "0.5");
      await expect(submit).toHaveCSS("cursor", "default");
      // Programmatic form submission cannot submit the sent request twice either.
      await page.locator(".link-form").evaluate((form) => (form as HTMLFormElement).requestSubmit());
      expect(sent).toHaveLength(1);
      // History restores this receipt, not another missing query's empty form.
      await page.getByRole("searchbox").fill("");
      await expect(page.locator(".steps")).toBeVisible();
      await page.getByRole("searchbox").fill("another missing item");
      await page.getByRole("searchbox").press("Enter");
      await expect(submit).toBeEnabled();
      await expect(email).toHaveValue("");
      await page.goBack();
      await expect(page.locator(".steps")).toBeVisible();
      await page.goBack();
      await expect(submit).toBeDisabled();
      await expect(email).toHaveValue("sample@example.com");
      await expect(page.locator(".ack")).toBeVisible();
    });
  }
}
