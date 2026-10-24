import { test, expect } from "@playwright/test";
import { mkdirSync } from "node:fs";

test("embedded textures decode locally without permitting external resource requests", async ({ page }) => {
  const errors: string[] = [];
  page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
  await page.goto("/3d/");
  const decoded = await page.evaluate(async () => {
    const config = await (await fetch("/3d/config")).json();
    const headers = { "X-Rig-Key": config.publishable_key, "Content-Type": "application/json" };
    const assembly = await (await fetch("/v1/rig/3d/assembly", { method: "POST", headers,
      body: JSON.stringify({ product_id: "centre" }) })).json();
    const model = assembly.models[0];
    const source = new Uint8Array(await (await fetch(model.url, { headers })).arrayBuffer());
    const view = new DataView(source.buffer), size = view.getUint32(12, true);
    const doc = JSON.parse(new TextDecoder().decode(source.slice(20, 20 + size)));
    const binary = source.slice(28 + size);
    const pixel = document.createElement("canvas"); pixel.width = pixel.height = 1;
    pixel.getContext("2d")!.fillRect(0, 0, 1, 1);
    const png = new Uint8Array(await (await new Promise<Blob>(resolve => pixel.toBlob(blob => resolve(blob!)))) .arrayBuffer());
    doc.buffers[0].byteLength = binary.length + png.length;
    doc.images = [{ bufferView: doc.bufferViews.length, mimeType: "image/png" }];
    doc.bufferViews.push({ buffer: 0, byteOffset: binary.length, byteLength: png.length });
    doc.textures = [{ source: 0 }]; doc.materials[0].pbrMetallicRoughness.baseColorTexture = { index: 0 };
    const json = new TextEncoder().encode(JSON.stringify(doc));
    const jsonSize = Math.ceil(json.length / 4) * 4, binSize = Math.ceil((binary.length + png.length) / 4) * 4;
    const data = new Uint8Array(28 + jsonSize + binSize), header = new DataView(data.buffer);
    header.setUint32(0, 0x46546c67, true); header.setUint32(4, 2, true); header.setUint32(8, data.length, true);
    header.setUint32(12, jsonSize, true); header.setUint32(16, 0x4e4f534a, true);
    data.fill(32, 20, 20 + jsonSize); data.set(json, 20);
    header.setUint32(20 + jsonSize, binSize, true); header.setUint32(24 + jsonSize, 0x004e4942, true);
    data.set(binary, 28 + jsonSize); data.set(png, 28 + jsonSize + binary.length);
    let count = 0;
    const original = globalThis.createImageBitmap;
    globalThis.createImageBitmap = ((...args: Parameters<typeof original>) => {
      count++; return original(...args);
    }) as typeof original;
    const modulePath = "/3d/preview/runtime.js";
    const { createStage } = await import(/* @vite-ignore */ modulePath);
    const canvas = document.createElement("canvas"); canvas.style.cssText = "width:400px;height:300px"; document.body.append(canvas);
    const stage = await createStage(canvas, [model], [data.buffer], true);
    stage.dispose(); canvas.remove(); globalThis.createImageBitmap = original;
    return count;
  });
  expect(decoded).toBe(1);
  expect(errors.filter(message => /texture|external resource/i.test(message))).toEqual([]);
});

test("a shop without the add-on never downloads a 3D chunk or model", async ({ page }) => {
  const urls: string[] = []; page.on("request", (request) => urls.push(request.url()));
  await page.goto("/3d/?photos");
  const openBtn = page.getByRole("button", { name: "Open 3D", exact: true });
  const kioskBtn = page.getByRole("button", { name: "Open terminal", exact: true });
  await expect(openBtn).toBeDisabled();
  await expect(kioskBtn).toBeDisabled();
  await expect(openBtn).toHaveAttribute("aria-describedby", "message");
  await expect(kioskBtn).toHaveAttribute("aria-describedby", "message");
  await expect(openBtn).toHaveAttribute("aria-disabled", "true");
  await expect(page.locator("#message")).toContainText("not included");
  await expect(page.locator("#addon")).toContainText("not included");
  await expect(page.locator("#addon")).toContainText("Not available yet");
  await page.waitForTimeout(250);
  expect(urls.some((url) => /viewer-|runtime|basis|\/v1\/rig\/3d\/assets\//.test(url))).toBe(false);
});

test("entitled shops still download no viewer until they open 3D", async ({ page }) => {
  const urls: string[] = []; page.on("request", (request) => urls.push(request.url()));
  await page.goto("/3d/");
  await expect(page.getByRole("button", { name: "Open 3D", exact: true })).toBeEnabled();
  expect(urls.some((url) => /viewer-|\/v1\/rig\/3d\/assets\//.test(url))).toBe(false);
});

test("approved parts snap to both mounts, explode, swap and quote", async ({ page }) => {
  const errors: string[] = []; page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/3d/");
  await page.getByRole("button", { name: "Open 3D", exact: true }).click();
  const viewer = page.locator(".rig-3d");
  await expect(viewer).toHaveAttribute("data-models", "3");
  const snapped = JSON.parse((await viewer.getAttribute("data-positions"))!);
  expect(snapped.find((part: { role: string }) => part.role === "module").position[0]).toBeCloseTo(-0.1, 4);
  expect(snapped.find((part: { role: string }) => part.role === "end").position[0]).toBeCloseTo(0.1, 4);
  await page.getByRole("button", { name: "Exploded view" }).click();
  const separated = JSON.parse((await viewer.getAttribute("data-positions"))!);
  expect(separated.find((part: { role: string }) => part.role === "end").position[0]).toBeCloseTo(0.22, 4);
  await page.getByLabel("Swap module").selectOption("part-tall");
  await expect(page.getByText(/Indicative total/)).toContainText("155");
  await page.getByLabel("Your name").fill("Sample Shopper");
  await page.getByLabel("Your email").fill("sample@example.test");
  await page.getByRole("button", { name: "Request a quote" }).click();
  await expect(page.getByRole("status").last()).toContainText(/quote request was saved|quote request was sent/);
  await expect(page.getByLabel("Your email")).toHaveValue("");
  expect(errors).toEqual([]);
});

test("photos are used before loading the viewer if a model is unapproved", async ({ page }) => {
  const urls: string[] = []; page.on("request", (request) => urls.push(request.url()));
  await page.route("**/v1/rig/3d/assembly", (route) => route.fulfill({ json: { available: false, photo: "", models: [] } }));
  await page.goto("/3d/"); await page.getByRole("button", { name: "Open 3D", exact: true }).click();
  await expect(page.locator("#viewer")).toContainText("photos");
  expect(urls.some((url) => /viewer-|\/v1\/rig\/3d\/assets\//.test(url))).toBe(false);
});

test("kiosk remote reset clears contact and build, reduced motion stops attract rotation", async ({ page }) => {
  let revision = 0;
  await page.route("**/v1/rig/3d/kiosks/*", (route) => route.fulfill({ json: { revision } }));
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.goto("/3d/"); await page.getByRole("button", { name: "Open terminal" }).click();
  await expect(page.locator(".rig-3d")).toHaveAttribute("data-models", "3");
  await expect(page.getByRole("status").last()).toContainText("Touch the product");
  const canvas = page.locator("canvas");
  const first = await canvas.screenshot(); await page.waitForTimeout(200);
  expect(first.equals(await canvas.screenshot())).toBe(true);
  await page.getByLabel("Your email").fill("sample@example.test");
  await page.getByLabel("Swap module").selectOption("part-tall");
  await expect(page.getByText(/Indicative total/)).toContainText("155");
  revision = 1;
  await expect(page.getByLabel("Your email")).toHaveValue("", { timeout: 8000 });
  await expect(page.getByText(/Indicative total/)).toContainText("150");
});

test("offline kiosk keeps approved view briefly and never claims to send a quote", async ({ page, context }) => {
  await page.goto("/3d/"); await page.getByRole("button", { name: "Open terminal" }).click();
  await expect(page.locator(".rig-3d")).toHaveAttribute("data-models", "3");
  await page.getByLabel("Your name").fill("Sample Shopper"); await page.getByLabel("Your email").fill("sample@example.test");
  await context.setOffline(true);
  await page.getByRole("button", { name: "Request a quote" }).click();
  await expect(page.getByRole("status").last()).toContainText("could not be confirmed");
  await expect(page.locator("canvas")).toBeVisible();
  // Only approved models/catalogue enter IndexedDB, never contact input.
  const saved = await page.evaluate(async () => new Promise<string>((resolve) => {
    const request = indexedDB.open("rig-3d-approved-v1");
    request.onsuccess = () => {
      const read = request.result.transaction("models").objectStore("models").getAll();
      read.onsuccess = () => { resolve(JSON.stringify(read.result)); request.result.close(); };
    };
  }));
  expect(saved).not.toContain("sample@example.test"); expect(saved).not.toContain("Sample Shopper");
  await context.setOffline(false);
});

test("keyboard controls and screenshots at phone, desktop and kiosk sizes", async ({ page }) => {
  mkdirSync("widget/src/three/evidence", { recursive: true });
  for (const width of [375, 390, 1440, 1920]) {
    await page.setViewportSize({ width, height: width === 1920 ? 1080 : width < 500 ? 1000 : 1100 });
    await page.goto("/3d/");
    await page.getByRole("button", { name: width === 1920 ? "Open terminal" : "Open 3D", exact: true }).click();
    await expect(page.locator(".rig-3d")).toHaveAttribute("data-models", "3");
    await page.getByRole("button", { name: "Exploded view" }).focus(); await page.keyboard.press("Enter");
    await expect(page.getByRole("button", { name: "Exploded view" })).toHaveAttribute("aria-pressed", "true");
    await page.locator("canvas").focus(); await page.keyboard.press("ArrowLeft"); await page.keyboard.press("+");
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
    if (width === 1920) expect(await page.evaluate(() => document.documentElement.scrollHeight - innerHeight)).toBeLessThanOrEqual(1);
    await page.screenshot({ path: `widget/src/three/evidence/rig5-${width}.png`, fullPage: true });
  }
});

test("kiosk accepts a phone without email and clears all contact fields", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.goto("/3d/"); await page.getByRole("button", { name: "Open terminal" }).click();
  await expect(page.locator(".rig-3d")).toHaveAttribute("data-models", "3");
  await page.getByLabel("Your name").fill("Sample Shopper");
  await page.getByRole("button", { name: "Request a quote", exact: true }).click();
  await expect(page.getByRole("status").last()).toContainText("phone number or email");
  await page.getByLabel("Your phone").fill("+1 202 555 0100");
  const sent = page.waitForResponse(response => response.url().endsWith("/3d/quote"));
  await page.getByRole("button", { name: "Request a quote", exact: true }).click();
  const response = await sent;
  expect(response.status()).toBe(200);
  expect(response.request().postDataJSON()).toMatchObject({ phone: "+1 202 555 0100", email: "" });
  await expect(page.getByRole("status").last()).toContainText(/quote request was saved|quote request was sent/);
  await expect(page.getByLabel("Your phone")).toHaveValue("");
  await expect(page.getByLabel("Your name")).toHaveValue("");
});

test("viewer inherits the embedding shop's theme tokens", async ({ page }) => {
  await page.goto("/3d/");
  await page.locator("#viewer").evaluate(element => {
    element.style.setProperty("--rig-ink", "rgb(40, 50, 60)");
    element.style.setProperty("--rig-accent", "rgb(80, 90, 100)");
    element.style.setProperty("--rig-card", "rgb(240, 241, 242)");
  });
  await page.getByRole("button", { name: "Open 3D", exact: true }).click();
  await expect(page.locator(".rig-3d")).toHaveAttribute("data-models", "3");
  await expect(page.locator(".rig-3d")).toHaveCSS("color", "rgb(40, 50, 60)");
  await expect(page.locator(".quote-button")).toHaveCSS("background-color", "rgb(80, 90, 100)");
  await expect(page.getByLabel("Your phone")).toHaveCSS("background-color", "rgb(240, 241, 242)");
  const background = await page.locator("canvas").evaluate(canvas => {
    if (!(canvas instanceof HTMLCanvasElement)) throw new Error("No canvas");
    // Render and read in the same task: the WebGL buffer is not preserved.
    canvas.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight" }));
    const gl = canvas.getContext("webgl2") ?? canvas.getContext("webgl");
    if (!gl) throw new Error("No WebGL context");
    const pixel = new Uint8Array(4);
    gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
    return Array.from(pixel);
  });
  expect(background).toEqual([240, 241, 242, 255]);
});
