// R5 emulated room view: the shipped phone viewer on emulated iPhone and Android profiles.
// iPhone: "See it in your room" must hand Quick Look a USDZ at real size (metres, 240 x 160 x 90 mm).
// Android: it must ask WebXR for an immersive-ar session with hit-test, local-floor and a DOM overlay.
// No real AR hardware runs here; this proves the shipped code path, the file and the request.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import crypto from 'node:crypto';
import {createRequire} from 'node:module';
const require = createRequire(import.meta.url);
const {chromium, devices} = require(process.env.RIG_PLAYWRIGHT_PATH || '../scripts/browser-check/node_modules/playwright');
const root = process.cwd(), bundle = path.join(root, 'agents/rig/rigbox/three_d/widget');
const model = fs.readFileSync(path.join(root, 'tests/fixtures/rig_ar/box-240x160x90.glb'));
const sha256 = crypto.createHash('sha256').update(model).digest('hex');
const id = '00000000-0000-0000-0000-0000000000a1', key = 'rk_pub_offline_ar';
const loader = fs.readdirSync(path.join(bundle, 'assets')).find(name => /^loader-.*\.js$/.test(name));
const assembly = () => ({available: true, valid_until: Date.now() / 1000 + 3600, photo: null,
  models: [{role: 'centre', id, product_id: 'box', url: `/v1/rig/3d/assets/${id}`, sha256, size_bytes: model.length}],
  total: {amount: 100, currency: 'USD'}, options: {}, finishes: []});
// The page is a constant; the server maps current-loader.js to the hashed loader file.
const page = `<!doctype html><meta name="viewport" content="width=device-width"><div id="v" style="width:100vw;height:80vh"></div>
<script type="module">import {n as Client, t as mount} from '/3d/assets/current-loader.js';
mount(document.getElementById('v'), new Client(location.origin, '${key}'), {product: 'box'}).then(() => { window.mounted = true; });</script>`;
const server = http.createServer((req, res) => {
  const json = body => { res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify(body)); };
  if (req.url === '/ar.html') { res.setHeader('Content-Type', 'text/html'); res.end(page); return; }
  if (req.url.startsWith('/v1/')) {
    if (req.headers['x-rig-key'] !== key) { res.writeHead(403); res.end(); return; }
    if (req.url === '/v1/rig/3d/capabilities') return json({rig_3d: true});
    if (req.url === '/v1/rig/3d/assembly') return json(assembly());
    if (req.url === '/v1/rig/privacy-notice') return json({notice: null});
    if (req.url === `/v1/rig/3d/assets/${id}`) { res.writeHead(200, {'Content-Type': 'model/gltf-binary'}); res.end(model); return; }
    res.writeHead(404); res.end(); return;
  }
  const asked = req.url.replace(/^\/3d\//, '').split('?')[0];
  const filename = path.resolve(bundle, asked === 'assets/current-loader.js' ? path.join('assets', loader) : asked);
  if (!filename.startsWith(bundle + path.sep) || !fs.existsSync(filename)) { res.writeHead(404); res.end(); return; }
  const types = {'.js': 'text/javascript', '.wasm': 'application/wasm', '.css': 'text/css'};
  res.writeHead(200, {'Content-Type': types[path.extname(filename)] || 'application/octet-stream'}); res.end(fs.readFileSync(filename));
});

// Minimal stored-zip reader: USDZ is an uncompressed zip (fflate level 0).
function unzip(buffer) {
  const files = {};
  for (let at = 0; buffer.readUInt32LE(at) === 0x04034b50;) {
    const method = buffer.readUInt16LE(at + 8), size = buffer.readUInt32LE(at + 18);
    const nameLength = buffer.readUInt16LE(at + 26), extra = buffer.readUInt16LE(at + 28);
    const name = buffer.subarray(at + 30, at + 30 + nameLength).toString();
    const start = at + 30 + nameLength + extra;
    assert.equal(method, 0, `${name} must be stored, as Quick Look requires`);
    assert.equal(start % 64, 0, `${name} must be 64-byte aligned, as Quick Look requires`);
    files[name] = buffer.subarray(start, start + size); at = start + size;
  }
  return files;
}

await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
const url = `http://127.0.0.1:${server.address().port}`;
const browser = await chromium.launch({headless: true, executablePath: process.env.READ1_CHROMIUM_EXECUTABLE || '/usr/bin/chromium',
  args: ['--no-sandbox', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
const results = {};
try {
  for (const [name, profile, platform] of [['iphone', 'iPhone 15', 'ios'], ['android', 'Pixel 7', 'android']]) {
    const {defaultBrowserType, ...device} = devices[profile];
    const context = await browser.newContext({...device, deviceScaleFactor: .5});
    await context.route('**/*', route => route.request().url().startsWith(url) ? route.continue() : route.abort());
    const tab = await context.newPage(), errors = [];
    tab.on('pageerror', error => errors.push(error.message));
    await tab.addInitScript(platform => {
      window.arRequests = [];
      if (platform === 'ios') {
        // Safari on iOS reports rel="ar" support; capture the Quick Look hand-off instead of leaving the page.
        const supports = DOMTokenList.prototype.supports;
        DOMTokenList.prototype.supports = function (token) { return token === 'ar' || supports.call(this, token); };
        HTMLAnchorElement.prototype.click = function () {
          window.quickLook = {rel: this.rel, href: this.href, hasImage: !!this.querySelector('img')};
        };
      } else {
        Object.defineProperty(navigator, 'xr', {configurable: true, value: {
          isSessionSupported: async mode => mode === 'immersive-ar',
          requestSession: async (mode, options) => {
            window.arRequests.push({mode, required: options.requiredFeatures, optional: options.optionalFeatures,
                                    overlay: !!options.domOverlay?.root});
            throw new DOMException('No AR hardware in the emulator', 'NotSupportedError');
          }}});
      }
    }, platform);
    await tab.goto(url + '/ar.html');
    await tab.waitForFunction(() => window.mounted === true, null, {timeout: 60000});
    const button = tab.getByRole('button', {name: 'See it in your room'});
    await button.waitFor({state: 'visible', timeout: 30000});
    await button.click();
    if (platform === 'ios') {
      await tab.waitForFunction(() => window.quickLook, null, {timeout: 30000});
      const handoff = await tab.evaluate(async () => {
        const blobUrl = window.quickLook.href.split('#')[0];
        const blob = await (await fetch(blobUrl)).blob();
        const bytes = new Uint8Array(await blob.arrayBuffer());
        let text = ''; for (const b of bytes) text += String.fromCharCode(b);
        return {...window.quickLook, type: blob.type, base64: btoa(text)};
      });
      assert.equal(handoff.rel, 'ar'); assert.ok(handoff.hasImage, 'Quick Look needs an <img> child');
      assert.ok(handoff.href.endsWith('#allowsContentScaling=0'), 'real size must be locked');
      assert.equal(handoff.type, 'model/vnd.usdz+zip');
      const files = unzip(Buffer.from(handoff.base64, 'base64'));
      const usda = Object.entries(files).find(([file]) => file.endsWith('.usda'));
      assert.ok(usda, 'USDZ must contain a .usda layer');
      const layer = usda[1].toString();
      assert.match(layer, /metersPerUnit = 1/); assert.match(layer, /upAxis = "Y"/);
      // Geometry lives in referenced layers; the root layer places it with an identity transform.
      assert.match(layer, /xformOp:transform = \( \(1, 0, 0, 0\), \(0, 1, 0, 0\), \(0, 0, 1, 0\), \(0, 0, 0, 1\) \)/);
      const geometry = Object.entries(files).filter(([file]) => file.endsWith('.usda')).map(([, b]) => b.toString()).join('\n');
      const points = [...geometry.matchAll(/point3f\[\] points = \[([^\]]+)\]/g)].flatMap(m =>
        [...m[1].matchAll(/\(([-\d.e]+), ([-\d.e]+), ([-\d.e]+)\)/g)].map(p => p.slice(1, 4).map(Number)));
      assert.ok(points.length >= 8, 'mesh points must be exported');
      const size = [0, 1, 2].map(axis => Math.max(...points.map(p => p[axis])) - Math.min(...points.map(p => p[axis])));
      const mm = size.map(value => Math.round(value * 1000 * 10) / 10);
      assert.deepEqual(mm, [240, 90, 160], 'Quick Look model must be real size in metres');
      results[name] = {usdz_bytes: Buffer.from(handoff.base64, 'base64').length, files: Object.keys(files), size_mm: mm};
    } else {
      await tab.waitForFunction(() => window.arRequests.length === 1, null, {timeout: 30000});
      const [request] = await tab.evaluate(() => window.arRequests);
      assert.deepEqual(request, {mode: 'immersive-ar', required: ['hit-test', 'local-floor'], optional: ['dom-overlay'], overlay: true});
      await tab.getByText('The room view could not start on this device.').waitFor({timeout: 10000});
      results[name] = {request, fallback_message: true};
    }
    assert.deepEqual(errors, []);
    await context.close();
  }
  console.log('AR_EMULATED ' + JSON.stringify(results));
} finally {
  await browser.close(); server.close();
}
