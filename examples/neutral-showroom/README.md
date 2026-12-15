# Neutral showroom lighting preview

A standalone local WebGL study using procedural **table lamp** and **chair**
fixtures. It has no model loader, upload, catalogue, configurator, provider API,
or production route. All changes for this feature live in this directory.

From the repository root:

```sh
npm ci --ignore-scripts --cache /tmp/rig-npm-cache --prefix scripts/browser-check
node examples/neutral-showroom/serve.mjs
```

Open `http://127.0.0.1:8036/` on the selected cloud computer. `PORT` overrides
8036. The server binds loopback and serves only the page, stylesheet and in-memory
bundle. It does not expose the repository. Use the platform's authenticated
preview/forwarding controls for remote access; this is not a deployment.

The existing browser-check lock supplies Three.js 0.160.0, esbuild and Playwright.
No dependency, model, or toolchain pins are changed. Build output remains in memory.

## Lighting and interaction

- A generated `RoomEnvironment` is baked with `PMREMGenerator` for image-based
  material lighting; no HDR image or other asset is downloaded.
- ACES Filmic tone mapping, sRGB output, a warm key, cool fill and neutral rim.
- A low-opacity floor receiver with filtered key-light shadows grounds the object.
- Drag orbit, wheel/pinch zoom, keyboard-accessible object selection, rotation and
  view reset. Rendering is on demand, with no continuous animation.
- ResizeObserver and viewport resize update camera framing, canvas size and device
  pixel ratio (capped at 2). No automatic movement, including reduced-motion mode.
- Close/reopen and context-loss recovery release scene geometry/materials, PMREM
  targets, shadow targets/materials, controls, resize observer/listener, pending
  animation frame and renderer. `forceContextLoss` also releases Three r160's
  internal fallback textures. WebGL startup failure leaves a retry action.

## Reproducible local proof

```sh
node examples/neutral-showroom/proof.mjs
```

The proof starts the same server and visits the same `/` entry point used above,
using installed Chromium (override with `READ1_CHROMIUM_EXECUTABLE`) and local
SwiftShader software WebGL. It writes screenshots and `receipt.json` under
`.tmp/neutral-showroom-proof/` (ignored by Git).

It checks desktop/tablet/mobile widths 1440, 768, 375 and 320 at DPR 2, no horizontal
overflow, rendered pixel changes for fixture/keyboard rotation/orbit, exact reset,
three close/reopen cycles per viewport, explicit WebGL allocation disposal,
observer shutdown, no rendering after close, context loss/retry, unavailable WebGL,
and an allowlist of only three same-origin page resources. Screenshots are local
proof; they are not claims about a production build or physical mobile GPU.

## Baseline and review boundary

Branch `codex/rig-neutral-viewer-lighting` starts at
`68bfe9aecd64cdad66302c99bc124c39755f635e`, fetched from mirror branch
`anti/rig-3d-pbr`. Mirror `main` at
`bbb06e56b51cd3065d9a07e2494836605e7679b6` is an ancestor of that baseline.
Review this feature against **68bfe9a**, not against main: the latter would include
Anti's independent pre-existing work. No existing renderer, regulated asset,
Forge code, workflows, or pins are changed or executed by this preview.

The primary remote `https://git.tervory.com/tervory/tervory-rig` could not be
verified from this cloud instance (proxy CONNECT 403); mirror evidence does not
establish primary parity. The full product suite is not part of this isolated
proof: it provisions Forge tooling, database fixtures and broader product tests.
A draft PR must not be opened until its target and triggers are confirmed safe;
the mirror's unconditional PR `check` workflow invokes that full product suite.
Anti retains independent review, merge and deployment.
