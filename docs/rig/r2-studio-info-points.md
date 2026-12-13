# R2 studio information points

This change extends the information points already on canonical Rig main
`203e8178dbeaca2ed699d77f243dd3e1c81ee104` (Rig #57), with the companion
Workspace branch `codex/r2-studio-point-editor`, based on
`bd87b8e37464c395eac9558e1ae597e9ceb58c7f` (Workspace #54).
Tank remains read-only at `ff578a2a5d9352294ece1caf0225ad3feb5055dc`.
No database migration or Tank mirror edit is needed.

## Compatible contract and integration order

Use this Rig revision before the Workspace companion. Workspace sends the existing
`set-info-points` operation with `{id, model_sha256, previous_info_points, info_points}`.
The immutable approved job UUID is the model version; `model_sha256` additionally
checks its approved bytes in the same atomic tenant-scoped SQL update. The original
compare-and-swap and idempotent-retry behavior remain intact. Old clients may omit
the checksum because their job UUID still binds the immutable model version.

Each point has `id` (UUID string), `position_mm` (three finite, bounded model-local
coordinates), `title` and `text`. Array order is display order. IDs survive moves,
reordering, saves and delete/undo. Legacy points without IDs remain readable and
writable; the companion assigns IDs on their next save. Duplicate IDs are rejected.
A replacement approved job starts with an empty list, and retains no positions from
the preceding version. Editing an older approved job does not change its replacement.

The renderer adds `Stage.setInfoPoints(points)`, retaining the same model and camera
while replacing the preview overlays. Saved points still use the existing standalone
viewer and existing assembly response. Pin targets are at least 44px and native
buttons support keyboard and touch. No new deep-link contract is introduced.

The companion also fixes the existing model-editor document CSP, which previously
blocked the pinned meshopt WebAssembly decoder. Only the exact model-editor route
permits `wasm-unsafe-eval`; JavaScript `unsafe-eval` remains disabled. Both Next and
Workspace's edge response policy use the same scoped exception.

## Generated files

`docs/rig/widget-info-points.patch` is the handwritten renderer source overlay.
The build uses upstream `f382f8da90944a3176c1bd43cfc77f14e78c6a0f` plus the existing
`widget-source.patch`, then the info-points patch. The rebuild script now fetches the
canonical Tervory-USA URL. Only the expected generated 3D assets were replaced.
The separate handwritten `three_d/widget/index.html` is byte-for-byte unchanged.

## Local verification

- Production Workspace `/rig/admin/three-d`, real server actions/file routes,
  real Tank 3D router, real Rig engine/store and temporary loopback Postgres.
- Actual packaged Rig `widget-entry.js` loads the saved assembly/model bytes.
- Generated geometric `part-a.glb` fixture (represented as a studio LED panel),
  SHA-256 `79f7dffe6daa94adfac218eea4b4a0d59163c33fb6c7583625f8217e7a5fe1b5`.
- Desktop 1440px and touch-enabled 375px: create, save, reload, move, edit, preview,
  viewer activation, reorder, delete, save, undo, save, viewer cleanup, no overflow.
- Other-tenant signed-in editor list is empty and the private model route denies
  access. API regressions also deny cross-tenant writes, stale checksum and stale
  point lists; reject duplicate IDs; and verify replacement-model isolation.
- 63 focused 3D engine/static checks pass (one unrelated full-Tank proxy-import
  test deselected). Runtime gate: 28 checks plus 2 real Postgres schema-lock checks.
- Widget TypeScript/build and 36 Vitest checks pass. Diff-gate unit tests,
  one-Tank checks, whitespace checks and changed-file Gitleaks scans pass.

### Reproduce the browser receipt

Install the repos' locked Node packages, build the Workspace production app, and
provide a Python environment with the Tank/Rig test dependencies, `uvicorn` and
`pgserver`. Use Chromium at `/usr/bin/chromium`. From the Rig checkout:

```sh
R2_WORKSPACE=/absolute/path/to/companion-workspace \
R2_RECEIPT_DIR=/absolute/path/to/local-receipt \
PYTHONPATH="$PWD/agents/rig:$TANK_SOURCE_DIR/agents/_chassis:$TANK_SOURCE_DIR/tank:$PWD/tests" \
python scripts/with_postgres.py tests/fixtures/rig_three_d/info_points_server.py
```

The fixture uses only loopback ports 8035 and 3100. It supplies ephemeral encrypted
NextAuth sessions, verifies fixture-signed user assertions and adapts Tank's
infrastructure dependencies. It never contacts a real identity provider, live
model provider, supplier, R2 bucket or deployment. The temporary database and
credential file are removed when the process finishes. Screenshots, a JSON browser
receipt and HTTP metadata remain in the requested local receipt directory.

## Remaining acceptance

This is a tested source change, not a live release. Real Trigger sign-in, deployed
Worker/R2 behavior, real iPhone/Android/AR, and the full product/container CI remain
separate checks. The fixture is a neutral geometric stand-in, not a trained or
photoreal model. No merge, deployment, image publication, payment, live-data write,
server change or external setting change was performed.
