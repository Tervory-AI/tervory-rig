# Shared viewer studio lighting

Base: `cb6184c3f8eaa7cd5a23c39f3c77d2fec70bcec0`.
Branch: `codex/rig-live-studio-lighting`.

The packaged public `widget-entry.js` mount, private preview runtime and touch
terminal now share `agents/rig/rigbox/three_d/studio-lighting.mjs`. It ports the
neutral showroom's ACES exposure (1.05), PMREM RoomEnvironment and warm key,
cool fill and white rim lights. The floor receives a subtle contact shadow.
Lighting scales to the loaded bounds; approved model bytes, material parameters,
assembly transforms, configuration rules and public mount signatures are unchanged.

The widget renders on demand after its existing arrival/attract animation stops.
Reduced motion stops automatic rotation, hidden documents stop scheduling frames,
and device pixel ratios remain capped at 2 (widget) and 1.5 (terminal). Continuous
rotation is limited to 30 rendered frames per second. Manual terminal interaction
stops automatic rotation until the next model or motion preference change. Camera-only
movement reuses the contact-shadow map. Keyboard actions ignore modifier chords
and repeated key events; the terminal also supports Home to reset its camera.

Context restoration rebuilds the PMREM environment and resumes rendering on the
same canvas. Disposal removes listeners, observers, environment, shadow targets,
materials and geometry. The pinned r160 renderer's internal fallback textures are
explicitly released through its texture-binding API before context reuse; this
small version-specific cleanup is covered by allocation tracking across swaps.
The ground and lighting group are excluded from the existing USDZ export.

## Rebuild and verify

```sh
scripts/build-three-widget.sh
node scripts/widget-integrity.mjs
node tests/fixtures/rig_three_d/studio-lighting-browser.mjs
node tests/rig_r3d_browser.mjs
node tests/rig_ar_emulated_browser.mjs
node examples/neutral-showroom/proof.mjs
node examples/neutral-showroom/embed-proof.mjs
```

The rebuild fetches the existing source pin
`f382f8da90944a3176c1bd43cfc77f14e78c6a0f`, applies `widget-source.patch`,
`widget-info-points.patch`, then `widget-lighting.patch`, and copies in the shared
lighting helper. It installs existing locked packages, builds only viewer assets,
preserves the terminal HTML and replaces obsolete hashed chunks. The original
quote-widget rebuild also applies the new overlay. No model/toolchain pins change.
`manifest.json` covers every shipped widget file, including the preview runtime
checksum. All runtime dependencies remain bundled or served locally.

The new proof uses the actual public mount with a box fixture and an in-memory
second surface variant. It checks 1440px and 320px layouts, keyboard rotation,
DPR limits, zero idle draws, model replacement, real WebGL context loss/restore,
zero allocations after replacement/disposal, local module requests and browser
errors. Screenshots and the exact tested asset manifest are written to
`.tmp/live-studio-proof/`. The existing terminal fixture now permits same-origin
blob decoder workers and sends the service's SSE keepalive, while continuing to
block external requests.

The focused Python run passes 124 checks, covering the 3D engine, library,
uploads, deployment contract, Workspace, batch and terminal API/page behavior.
Two existing `test_r3d_recorded_photos_hf_real_cpu_approval_receipt_and_resume`
cases cannot pass in this environment: the pinned Forge CPU conversion stack is
unavailable (preflight requires `manifold3d`; `gltfpack`/KTX tools are also absent).
They failed in the initial full 127-test run and were explicitly excluded from
the focused rerun. No substitute conversion or provider job was used. The three
standalone browser commands above are separate receipts for the browser checks.
The pinned source's 36 Vitest tests, four GLB checks and TypeScript check pass.
Clean rebuilds produce identical asset manifests. The diff gate, its five unit
tests, whitespace check and changed-file Gitleaks scan also pass.

These are local Chromium/SwiftShader proofs, not a production release or physical
phone/AR acceptance. Broad product CI and its Forge/provider jobs are outside this
change's authorized validation scope. Independent review, merge and deployment
remain with Anti.
