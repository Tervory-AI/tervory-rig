# Neutral showroom lighting preview

A standalone local WebGL study using procedural **table lamp** and **chair**
fixtures. It has no model loader, upload, catalogue, configurator, provider API,
or production route. All changes for this feature live in this directory.

For integration, see the [neutral asset embed usage guide](EMBED.md) and the local
`/embed/` example with explicit mount, resize, replace and unmount lifecycle.

From the repository root:

```sh
npm ci --ignore-scripts --cache /tmp/rig-npm-cache --prefix scripts/browser-check
node examples/neutral-showroom/serve.mjs
```

Open `http://127.0.0.1:8036/` on the selected cloud computer. `PORT` overrides
8036. The server binds loopback and serves only allowlisted showroom/embed pages,
stylesheets, in-memory bundles and the embed usage guide. It does not expose the repository. Use the platform's authenticated
preview/forwarding controls for remote access; this is not a deployment.

The existing browser-check lock supplies Three.js 0.160.0, esbuild and Playwright.
No dependency, model, or toolchain pins are changed. Build output remains in memory.

## Lighting and interaction

- A generated `RoomEnvironment` is baked with `PMREMGenerator` for image-based
  material lighting; no HDR image or other asset is downloaded.
- ACES Filmic tone mapping, sRGB output, a warm key, cool fill and neutral rim.
- A low-opacity floor receiver with filtered key-light shadows grounds the object.
- Drag orbit and wheel/pinch zoom, plus keyboard-accessible selection, rotation,
  zoom and reset buttons. Tab to the preview for arrow-key orbit, `+`/`-` zoom and
  Home reset. A visible focus ring and instructions identify this focus target;
  the accessible name follows the selected fixture. Context loss focuses retry.
- Rendering is on demand, with no continuous animation or inertia under either
  motion preference. Keyboard actions take one immediate step; held-key repeats
  are ignored. Rapid actions coalesce into one pending animation frame.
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

It checks desktop/tablet/mobile widths 1440, 768, 375 and 320 at DPR 2 or 3, enforcing
the existing render DPR cap of 2. It verifies no horizontal overflow, keyboard
focus order, fixture names, orbit/zoom/reset pixel changes, ignored held-key repeats,
no idle WebGL draws or clears under both motion preferences, coalesced input bursts,
three close/reopen cycles per viewport, explicit WebGL allocation disposal,
observer/keyboard-listener shutdown, no rendering after close, context loss/retry
focus, unavailable WebGL, and an allowlist of only three same-origin page resources.
The receipt includes hashes of tested source files. Screenshots are local proof;
they are not claims about a production build or physical mobile GPU.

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

## Hosted trigger audit for the follow-up

Read-only GitHub API inspection of exact pushed SHA
`020e31e1c909bd35d05de6ed3c9b451985e266e1` returned zero workflow runs (all events),
zero check runs and no commit statuses. There was no open PR from this branch.
The following workflows were confirmed active; no job was dispatched or rerun:

- `.github/workflows/check.yml`: `pull_request` events `opened`, `synchronize`,
  `reopened`, `ready_for_review`, without path or draft exclusions. Job `check`
  executes `scripts/check.sh`; its `scripts/prepare_check.sh` provisions Forge
  dependencies/tools. The separate `runtime` job also checks Forge isolation.
- `.github/workflows/rig-forge.yml`: path-filtered `pull_request` (default opened,
  synchronize, reopened) builds `forge-image` and `meshroom-image`. This example's
  diff does not match, but a PR against main also includes Anti's earlier baseline
  Forge changes and would match. Draft status does not disable these checks.
- `.github/workflows/image.yml` and `rig-meshroom-image.yml`: their push triggers
  are restricted to `main`; manual/dispatch triggers are not invoked by this
  feature-branch push. No other checked-in workflow has a push trigger.

Keep the review as a compare link while PR creation would launch broader jobs.
Recheck the branch's open PRs before pushing: an existing PR would turn the push
into a `synchronize` event. No Forgejo access retry or environment change is needed.
