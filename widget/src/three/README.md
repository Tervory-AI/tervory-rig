# RIG-5 engine and plain test page

Frames 06–07 are not approved yet. This companion is a plain test page, not
replacement UI for frames 01–05. The base ES/UMD bundles have no 3D imports.
`openThreeD` checks the authenticated shop entitlement and approved assembly
before dynamically importing the viewer. No model or compatibility is invented
in the browser. Build both the normal widget and this companion.

Run `npm ci` at the repository root, then `npm ci --prefix widget/src/three`
and `npm run build --prefix widget/src/three`. Three.js 0.160.0 (MIT) is a
separate generated runtime. The root dependency declarations and other lanes'
widget screens remain unchanged. Generated output is reproducible from the
nested lockfile. The main widget remains under 150 KB gzip.

For routine setup, `node widget/src/three/build.mjs --site-only` builds
`dist/three/` from the committed runtime without rewriting tracked files.
`package-widget.mjs /absolute/path/to/tervory-tank/agents/rig/rigbox/three_d/widget`
copies the companion to the Tank image's existing `rigbox/` path. It removes
obsolete hashed builds and copies only the current assets. Decoder files are
self-hosted.

From this repository root, run:

```sh
npm run lint
npm run build
node widget/src/three/build.mjs --site-only
RIG_3D_FIXTURE_DIR=/workspace/tervory-tank/agents/rig/rigbox/three_d/fixtures npm test --prefix widget/src/three
RIG_CHROMIUM_EXECUTABLE=/usr/bin/chromium npx playwright test --config widget/src/three/playwright.config.ts
```

The final command expects the companion Tank stand-in app on port 8035. Its
README documents the local database and launch command. Browser checks cover
no-byte entitlement gating, approval fallback, snapped/exploded transforms,
server-authorized swap/pricing, stored quote acknowledgement, remote reset,
reduced motion, offline failure and no contact caching. Screenshots are in
`evidence/` at 375, 390, 1440 and 1920×1080. No AR or approved Figma UI is claimed.

The plain page displays the add-on billing summary. The companion Tank PR
supplies the approved standalone billing/admin additions.
Widget frame integration still awaits approved frames. The viewer already uses
the widget's `--rig-*` theme tokens; the renderer uses the `--rig-card` surface
background token, verified by reading a rendered background pixel.
Quotes accept phone or email and clear both fields on completion/reset.
RIG-5F remains unmerged. The companion engine matches its inspected `ab2400e`
photo-only job contract and uses an explicit stand-in in tests.
