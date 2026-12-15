import assert from 'node:assert/strict';
import { mkdir, writeFile, readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import { execFileSync } from 'node:child_process';
import { serve } from './serve.mjs';

const require = createRequire(new URL('../../scripts/browser-check/package.json', import.meta.url));
const { chromium } = require('playwright');
const output = new URL('../../.tmp/neutral-showroom-proof/', import.meta.url);
await mkdir(output, { recursive: true });
const server = await serve();
const base = `http://127.0.0.1:${server.address().port}`;
let browser;
const report = { head: execFileSync('git', ['rev-parse', 'HEAD']).toString().trim(), sourceHashes: {}, viewports: [] };
for (const file of ['viewer.js', 'main.js', 'style.css', 'index.html', 'serve.mjs', 'proof.mjs']) {
  report.sourceHashes[file] = createHash('sha256').update(await readFile(new URL(file, import.meta.url))).digest('hex');
}
try {
  browser = await chromium.launch({
    executablePath: process.env.READ1_CHROMIUM_EXECUTABLE || '/usr/bin/chromium',
    args: ['--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
  });
  report.browser = browser.version();
  for (const width of [1440, 768, 375, 320]) {
    const deviceScaleFactor = [1440, 320].includes(width) ? 3 : 2;
    const page = await browser.newPage({ viewport: { width, height: 1000 }, deviceScaleFactor, reducedMotion: 'reduce' });
    const errors = [], requests = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('request', (request) => requests.push(request.url()));
    await page.route('**/*', (route) => route.request().url().startsWith(base + '/') ? route.continue() : route.abort());
    await page.addInitScript(() => {
      const resources = new Map();
      let draws = 0, clears = 0, activeObservers = 0;
      for (const prototype of [WebGLRenderingContext.prototype, WebGL2RenderingContext.prototype]) {
        for (const type of ['Buffer', 'Texture', 'Framebuffer', 'Renderbuffer', 'Program', 'Shader']) {
          const create = prototype[`create${type}`], remove = prototype[`delete${type}`];
          prototype[`create${type}`] = function (...args) {
            const resource = create.apply(this, args);
            if (resource) resources.set(resource, { type, context: this });
            return resource;
          };
          prototype[`delete${type}`] = function (resource) {
            resources.delete(resource);
            return remove.call(this, resource);
          };
        }
        for (const name of ['drawArrays', 'drawElements']) {
          const original = prototype[name];
          prototype[name] = function (...args) { draws++; return original.apply(this, args); };
        }
        const clear = prototype.clear;
        prototype.clear = function (...args) { clears++; return clear.apply(this, args); };
      }
      const Observer = window.ResizeObserver;
      window.ResizeObserver = class extends Observer {
        constructor(callback) { super(callback); this.active = false; }
        observe(...args) { if (!this.active) { activeObservers++; this.active = true; } return super.observe(...args); }
        disconnect() { if (this.active) activeObservers--; this.active = false; super.disconnect(); }
      };
      window.proof = () => ({
        resources: [...resources.values()].filter(({ context }) => !context.isContextLost()).map(({ type }) => type),
        // Three r160's four renderer fallback textures are released by context loss.
        undeleted: [...resources.values()].map(({ type }) => type),
        draws, clears, activeObservers,
      });
      window.settleFrames = async () => {
        for (let i = 0; i < 6; i++) await new Promise(requestAnimationFrame);
      };
    });
    await page.goto(base);
    await page.locator('#viewport[data-state=ready]').waitFor();
    await page.waitForFunction(() => window.proof().draws > 0);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    const canvas = page.locator('canvas');
    const dimensions = await canvas.evaluate((element) => ({ width: element.width, height: element.height, clientWidth: element.clientWidth, clientHeight: element.clientHeight }));
    assert.equal(dimensions.width, dimensions.clientWidth * 2);
    assert.equal(dimensions.height, dimensions.clientHeight * 2);
    assert.equal(await page.evaluate(() => devicePixelRatio), deviceScaleFactor);
    const lamp = await canvas.screenshot();
    await page.screenshot({ path: new URL(`lamp-${width}.png`, output).pathname, fullPage: true });
    await page.getByRole('button', { name: 'Lounge chair', exact: true }).focus();
    await page.keyboard.press('Space');
    assert.equal(await page.getByRole('button', { name: 'Lounge chair' }).getAttribute('aria-pressed'), 'true');
    const chair = await canvas.screenshot();
    assert.equal(await canvas.getAttribute('aria-label'), 'Lounge chair 3D preview');
    assert(!lamp.equals(chair), 'Switching fixtures must change rendered pixels');
    await page.screenshot({ path: new URL(`chair-${width}.png`, output).pathname, fullPage: true });
    await page.getByRole('button', { name: 'Rotate object' }).focus();
    await page.keyboard.press('Enter');
    const rotated = await canvas.screenshot();
    assert(!chair.equals(rotated), 'Keyboard rotation must change rendered pixels');
    await page.getByRole('button', { name: 'Reset view' }).click();
    assert(chair.equals(await canvas.screenshot()), 'Reset must reproduce the original view');
    await page.getByRole('button', { name: 'Close preview' }).focus();
    await page.keyboard.press('Tab');
    assert.equal(await canvas.evaluate((element) => element === document.activeElement), true);
    assert.equal(await canvas.getAttribute('aria-describedby'), 'keyboard-help');
    const focused = await canvas.screenshot();
    for (const key of ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', '=', '-']) {
      await page.keyboard.press(key);
      assert(!focused.equals(await canvas.screenshot()), `${key} must change the camera`);
      await page.keyboard.press('Home');
      assert(focused.equals(await canvas.screenshot()), 'Home must reset without animation');
    }
    await page.evaluate(() => {
      document.querySelector('canvas').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', repeat: true, bubbles: true }));
    });
    assert(focused.equals(await canvas.screenshot()), 'Held keys must not animate continuously');
    await page.keyboard.press('Tab');
    assert.equal(await page.getByRole('button', { name: 'Rotate object' }).evaluate((element) => element === document.activeElement), true);
    await page.getByRole('button', { name: 'Zoom in', exact: true }).focus();
    await page.keyboard.press('Space');
    assert(!chair.equals(await canvas.screenshot()), 'Zoom button must work from the keyboard');
    await page.getByRole('button', { name: 'Reset view' }).click();
    for (const reducedMotion of ['reduce', 'no-preference']) {
      await page.emulateMedia({ reducedMotion });
      await page.evaluate(() => window.settleFrames());
      const before = await page.evaluate(() => window.proof());
      await page.evaluate(() => window.settleFrames());
      const after = await page.evaluate(() => window.proof());
      assert.equal(after.draws, before.draws, `${reducedMotion}: idle must not draw`);
      assert.equal(after.clears, before.clears, `${reducedMotion}: idle must not clear`);
    }
    await page.emulateMedia({ reducedMotion: 'reduce' });
    const clearsForOneAction = await page.evaluate(async () => {
      const before = window.proof().clears;
      document.querySelector('#rotate').click();
      await window.settleFrames();
      return window.proof().clears - before;
    });
    const clearsForBurst = await page.evaluate(async () => {
      const before = window.proof().clears;
      for (let i = 0; i < 8; i++) document.querySelector('#rotate').click();
      await window.settleFrames();
      return window.proof().clears - before;
    });
    assert(clearsForOneAction > 0);
    assert.equal(clearsForBurst, clearsForOneAction, 'Rapid input must coalesce into one render');
    await page.getByRole('button', { name: 'Reset view' }).click();
    const bounds = await canvas.boundingBox();
    await page.mouse.move(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
    await page.mouse.down();
    await page.mouse.move(bounds.x + bounds.width / 2 + 70, bounds.y + bounds.height / 2 + 25, { steps: 5 });
    await page.mouse.up();
    assert(!chair.equals(await canvas.screenshot()), 'Orbit drag must change rendered pixels');
    await page.getByRole('button', { name: 'Reset view' }).click();
    for (let cycle = 0; cycle < 3; cycle++) {
      await canvas.evaluate((element) => { window.detachedPreview = element; });
      await page.getByRole('button', { name: 'Close preview' }).click();
      assert.equal(await canvas.count(), 0);
      const closed = await page.evaluate(() => window.proof());
      assert.deepEqual(closed.resources, [], 'All allocated WebGL resources must be released');
      assert(closed.undeleted.every((type) => type === 'Texture'), 'Geometry, framebuffers and programs must be explicitly disposed');
      assert.equal(closed.undeleted.length, 4 * (cycle + 1), 'Only renderer fallback textures may rely on context loss');
      assert.equal(closed.activeObservers, 0);
      assert.equal(await page.evaluate(() => {
        const event = new KeyboardEvent('keydown', { key: 'ArrowLeft', cancelable: true });
        window.detachedPreview.dispatchEvent(event);
        window.detachedPreview = null;
        return event.defaultPrevented;
      }), false, 'Disposal must remove the keyboard listener');
      await page.setViewportSize({ width, height: 950 + cycle * 10 });
      assert.equal((await page.evaluate(() => window.proof())).draws, closed.draws, 'Closed preview must not render on resize');
      await page.getByRole('button', { name: 'Open preview' }).click();
      await page.locator('#viewport[data-state=ready]').waitFor();
    }
    await canvas.focus();
    await page.evaluate(() => document.querySelector('canvas').getContext('webgl2').getExtension('WEBGL_lose_context').loseContext());
    await page.getByText('The graphics context was lost.', { exact: false }).waitFor();
    assert.equal(await canvas.count(), 0);
    assert.equal(await page.getByRole('button', { name: 'Open preview' }).evaluate((element) => element === document.activeElement), true);
    await page.getByRole('button', { name: 'Open preview' }).click();
    await page.locator('#viewport[data-state=ready]').waitFor();
    await page.getByRole('button', { name: 'Close preview' }).click();
    assert.deepEqual((await page.evaluate(() => window.proof())).resources, []);
    assert.deepEqual(errors, []);
    assert(requests.every((url) => ['/', '/main.js', '/style.css'].includes(new URL(url).pathname)));
    report.viewports.push({ width, deviceScaleFactor, dimensions, errors, requests: [...new Set(requests.map((url) => new URL(url).pathname))], cleanupCycles: 3, contextLossRecovery: true, keyboardOrbitZoomReset: true, reducedMotionAndIdle: true, inputBurstCoalesced: true });
    console.log(`PASS: ${width}px, DPR ${deviceScaleFactor}, keyboard, render budget and cleanup`);
    await page.close();
  }
  const fallback = await browser.newPage();
  await fallback.addInitScript(() => {
    const getContext = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (type, ...args) {
      return ['webgl', 'webgl2', 'experimental-webgl'].includes(type) ? null : getContext.call(this, type, ...args);
    };
  });
  await fallback.goto(base);
  await fallback.locator('#viewport[data-state=unavailable]').waitFor();
  assert.equal(await fallback.locator('canvas').count(), 0);
  assert.equal(await fallback.getByRole('button', { name: 'Lounge chair' }).isDisabled(), true);
  await fallback.getByRole('button', { name: 'Open preview' }).click();
  await fallback.locator('#viewport[data-state=unavailable]').waitFor();
  report.webglUnavailable = true;
  report.result = 'PASS';
  await writeFile(new URL('receipt.json', output), JSON.stringify(report, null, 2) + '\n');
  console.log(JSON.stringify(report, null, 2));
} finally {
  await browser?.close();
  await new Promise((resolve) => server.close(resolve));
}
