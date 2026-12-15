import assert from 'node:assert/strict';
import { mkdir, writeFile, readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import { execFileSync } from 'node:child_process';
import { serve } from './serve.mjs';
import { instrumentWebGL } from './proof-tools.mjs';

const require = createRequire(new URL('../../scripts/browser-check/package.json', import.meta.url));
const { chromium } = require('playwright');
const output = new URL('../../.tmp/neutral-embed-proof/', import.meta.url);
await mkdir(output, { recursive: true });
const report = { headAtStart: execFileSync('git', ['rev-parse', 'HEAD']).toString().trim(), sourceHashes: {}, viewports: [] };
for (const file of ['viewer.js', 'embed.js', 'embed-example.js', 'embed.html', 'embed.css', 'style.css', 'serve.mjs', 'embed-proof.mjs', 'proof-tools.mjs']) {
  report.sourceHashes[file] = createHash('sha256').update(await readFile(new URL(file, import.meta.url))).digest('hex');
}
const server = await serve();
const base = `http://127.0.0.1:${server.address().port}`;
let browser;
try {
  browser = await chromium.launch({ executablePath: process.env.READ1_CHROMIUM_EXECUTABLE || '/usr/bin/chromium',
    args: ['--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
  report.browser = browser.version();
  for (const width of [1440, 320]) {
    const page = await browser.newPage({ viewport: { width, height: 1000 }, deviceScaleFactor: 2, reducedMotion: 'reduce' });
    const errors = [], requests = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('request', (request) => requests.push(new URL(request.url()).pathname));
    await page.route('**/*', (route) => route.request().url().startsWith(base + '/') ? route.continue() : route.abort());
    await page.addInitScript(instrumentWebGL);
    await page.goto(base + '/embed/');
    await page.locator('#embed-host[data-state=ready]').waitFor();
    await page.evaluate(() => window.settleFrames());
    const canvas = page.locator('canvas');
    await canvas.evaluate((element) => { window.firstCanvas = element; });
    const lamp = await canvas.screenshot();
    await page.getByRole('button', { name: 'Mount preview', exact: true }).click();
    assert.equal(await canvas.count(), 1, 'Repeated mount must not allocate another renderer');
    const samples = {};
    // Warm both fixtures, then compare every allocation class across ten more swaps.
    for (let i = 0; i < 12; i++) {
      const fixture = i % 2 === 0 ? 'chair' : 'lamp';
      await page.getByRole('button', { name: `Swap to ${fixture}`, exact: true }).click();
      await page.evaluate(() => window.settleFrames());
      assert.equal(await canvas.getAttribute('aria-label'), `${fixture === 'chair' ? 'Lounge chair' : 'Table lamp'} 3D preview`);
      assert.equal(await canvas.evaluate((element) => element === window.firstCanvas), true, 'Swaps must reuse the renderer canvas');
      const resources = await page.evaluate(() => window.proof().resources.sort());
      if (i >= 2) {
        if (samples[fixture]) assert.deepEqual(resources, samples[fixture], `${fixture} resources must not grow across swaps`);
        else samples[fixture] = resources;
      }
      if (i === 0) assert(!lamp.equals(await canvas.screenshot()), 'Replacement must change rendered pixels');
    }
    await page.getByRole('button', { name: 'Swap to chair', exact: true }).click();
    await page.getByRole('button', { name: 'Resize container', exact: true }).click();
    await page.evaluate(() => window.settleFrames());
    assert.equal(await canvas.evaluate((element) => element.height), 600);
    assert.equal(await canvas.evaluate((element) => Math.abs(element.width / 2 - element.getBoundingClientRect().width) < 1), true);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await page.screenshot({ path: new URL(`embed-chair-${width}.png`, output).pathname, fullPage: true });
    await canvas.focus();
    await page.evaluate(() => document.querySelector('canvas').getContext('webgl2').getExtension('WEBGL_lose_context').loseContext());
    await page.locator('#embed-host[data-state=lost]').waitFor();
    assert.deepEqual((await page.evaluate(() => window.proof())).resources, []);
    assert.equal((await page.evaluate(() => window.proof())).activeObservers, 0);
    assert.equal(await page.getByRole('button', { name: 'Mount preview', exact: true }).evaluate((element) => element === document.activeElement), true);
    await page.getByRole('button', { name: 'Mount preview', exact: true }).click();
    await page.locator('#embed-host[data-state=ready]').waitFor();
    assert.equal(await canvas.getAttribute('aria-label'), 'Lounge chair 3D preview', 'Retry must preserve the selected fixture');
    await page.getByRole('button', { name: 'Unmount preview' }).click();
    await page.getByRole('button', { name: 'Unmount preview' }).click();
    assert.equal(await page.locator('#embed-host').evaluate((element) => element.childElementCount), 0);
    const closed = await page.evaluate(() => window.proof());
    assert.deepEqual(closed.resources, []);
    assert.equal(closed.activeObservers, 0);
    assert(closed.undeleted.every((type) => type === 'Texture'), 'Only Three fallback textures may rely on context loss');
    await page.getByRole('button', { name: 'Resize container' }).click();
    await page.evaluate(() => window.settleFrames());
    assert.equal((await page.evaluate(() => window.proof())).draws, closed.draws);
    // Exercise the same exported API, separate from the example controls.
    const api = await page.evaluate(async () => {
      const { createNeutralEmbed } = await import('/embed.js');
      const host = document.querySelector('#embed-host');
      const sentinel = document.createElement('span');
      sentinel.hidden = true;
      sentinel.textContent = 'Application-owned content';
      host.append(sentinel);
      const preview = createNeutralEmbed(host);
      preview.replace('chair');
      preview.resize();
      preview.mount();
      await window.settleFrames();
      let invalidRejected = false, duplicateRejected = false;
      try { preview.replace('unsupported'); } catch { invalidRejected = true; }
      try { createNeutralEmbed(host).mount(); } catch { duplicateRejected = true; }
      const selected = preview.fixture;
      const description = document.getElementById(host.querySelector('canvas').getAttribute('aria-describedby'));
      const descriptionOwned = host.contains(description);
      preview.unmount();
      preview.unmount();
      const sentinelPreserved = host.firstChild === sentinel && host.childElementCount === 1;
      sentinel.remove();
      return { invalidRejected, duplicateRejected, selected, descriptionOwned, sentinelPreserved, state: preview.state };
    });
    assert.deepEqual(api, { invalidRejected: true, duplicateRejected: true, selected: 'chair', descriptionOwned: true, sentinelPreserved: true, state: 'unmounted' });
    assert.deepEqual((await page.evaluate(() => window.proof())).resources, []);
    assert.equal((await page.evaluate(() => window.proof())).activeObservers, 0);
    assert.deepEqual(errors, []);
    assert(requests.every((path) => ['/embed/', '/embed-example.js', '/embed.js', '/embed.css', '/style.css'].includes(path)));
    report.viewports.push({ width, swaps: 12, stableResourcesPerFixture: true, sameRenderer: true, resize: true, contextRecovery: true, cleanup: true, api, errors, requests: [...new Set(requests)] });
    await page.close();
    console.log(`PASS: embed ${width}px, swaps, lifecycle, resources and recovery`);
  }
  report.result = 'PASS';
  await writeFile(new URL('receipt.json', output), JSON.stringify(report, null, 2) + '\n');
} finally {
  await browser?.close();
  await new Promise((resolve) => server.close(resolve));
}
