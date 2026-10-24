# Tervory Rig — widget

The embeddable "find it and complete the setup" widget. Rig's brain lives in `Tervory-AI/tervory-tank` (`agents/rig/`). Start with `AGENTS.md`; tasks are in `docs/cursor/`.

This repo is the shopper UI only. It holds no secrets. With no `api-base`, the widget calls the live API on the page origin. Set `api-base="mock"` to use the sample catalogue in `widget/src/mock/catalogue.json` — only in the ES module build (the demo), where it is a separate chunk loaded only in that case. The script-tag bundle (`tervory-rig.umd.js`) never contains sample data and refuses `api-base="mock"`. A failed live call does not fall back to the mock.

The default theme is neutral. Set `theme="custom-nation"` for the Custom Nation skin. `fonts="off"` skips loading the theme's font stylesheet. A stylesheet URL in
`fonts` overrides the theme URL; Rig’s `/widget/test` uses locally served licensed
Barlow Condensed and Inter fonts. Option counts, receipt messages, photo labels and graph expansion copy are
retailer theme copy. Shopper receipts confirm the saved request; retailer portal
links and internal delivery wording are not rendered.

```html
<script src="https://example.com/tervory-rig.umd.js"></script>
<tervory-rig api-base="https://rig.example.com" rig-key="PUBLISHABLE_EMBED_KEY" theme="custom-nation"></tervory-rig>
```

`theme` is `neutral`, `custom-nation`, or a JSON theme object. A script can also set the `themeData` property to a theme object.

## Scripts

- `npm run dev` — demo page at `/demo/index.html`
- `npm run build` — typecheck, then the ES module (`vite.config.ts`) and the script-tag UMD bundle without sample data (`vite.umd.config.ts`) in `dist/`; `scripts/check-bundle.mjs` fails the build if sample data leaks into the UMD file; each file stays under 150 KB gzipped
- `npm test` — API contract tests and a Playwright smoke test at 390 px and 1440 px
- `npm run lint`

## RIG-4 hosting and live API proof

After `npm ci && npm run build`, run
`node scripts/package-widget.mjs ../tervory-tank/agents/rig/rigbox/quotes/widget`.
This writes a content-hashed UMD file and `manifest.json`; review and commit both
in the Tank PR. Rig's existing Dockerfile includes that directory. It serves the
file at `/widget/assets/<manifest.file>` with one-year immutable caching, and
`/widget/manifest.json` without caching. Keep only the manifest-referenced bundle in this prelaunch package, as requested
in the Tank review; remove the superseded artifact when updating. The build fails above 150 KB gzipped.

Rig's `/widget/test` uses the built UMD, the Custom Nation theme and the real
public API. Its publishable key is configured server-side. See
`tervory-tank/agents/rig/rigbox/quotes/README.md` for tenant routing, origins,
Odoo configuration and the neutral sample server. Real shopper data stays out
of Boston; live ZA data is enabled on the ZA host last.

`RIG_CHROMIUM_EXECUTABLE` optionally selects an installed Chromium for Playwright;
CI uses the Playwright-installed browser by default. RIG-4b screenshots in
`docs/screenshots/rig4b-*` exercise the built bundle against that real API at
390px and 1440px. The sample server records handoffs without contacting Odoo;
the Tank tests exercise the Odoo JSON-RPC adapter using a stub.
