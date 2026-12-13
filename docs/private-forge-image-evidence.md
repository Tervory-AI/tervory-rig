# Private opt-in Forge image evidence

`scripts/verify_forge_image.py` is a tests-only companion to the existing
`meshroom-image` builder in `.github/workflows/rig-forge.yml`. No workflow calls
it automatically. It does not build, pull, publish, dispatch, reconstruct, change
an engine pin, create approval or authorize execution. It is disabled unless
`--enable` is explicitly supplied. This source change has only static validation;
the genuine image probe has **not** run.

## Inputs for a later authorized verification

- A clean checkout at the full `--git-sha`, containing the reviewed bridge.
- An already-built local image's exact `--image-config-id` (`sha256:…`). A tag
  or registry name is refused. The script only uses the local Unix Docker socket.
- A new `--receipt` JSON path outside the checkout.
- Optionally `--oci-manifest`, existing raw OCI **image manifest** bytes for the
  same config digest. Indexes and mismatched config digests are refused. The
  script does not acquire this file or contact a registry.

These are a machine interface for authorized CI, not a request for the owner to
run commands. Use the existing builder and approved pinned inputs separately;
this script does not provision missing prerequisites or retry failed operations.

## Evidence and fail-closed behavior

The receipt associates the exact clean source SHA and SHA-256 of both dependency
locks with the actual inspected local image config ID. Inside that **same ID**,
it reads and hashes every tracked `gpu/` file copied by the genuine Dockerfile
plus `capture_binding.py`. Missing or mismatched copied inputs fail. This is
source-content binding, not a signed builder/provenance attestation or proof of
bit-for-bit reproducible OS packages.

If supplied, the raw OCI manifest is hashed byte-for-byte and its config digest
must equal the inspected local image ID. `supplied_oci_manifest_digest` is
distinct from `local_config_digest`; `registry_manifest_digest` remains null and
registry publication remains unverified. Merely supplying manifest bytes proves
neither registry availability nor publisher identity nor layer distribution.
No invented digest or mutable tag can become admission evidence.

The image is run with `--pull=never`, runc, no network, no mounts/devices, a
non-root user, read-only root, bounded tmpfs/CPU/memory/PIDs, dropped capabilities
and no-new-privileges. The controller and reconstruction entrypoint are bypassed.
Actual Meshroom and AliceVision camera-init `--help` startup results are recorded
separately, including exit code, timeout and output hash/length. Native logs are
not exported. AliceVision receives the pinned upstream library search paths.
No images, graph execution, GPU or provider job are involved.

**Installed versions remain explicitly unverified.** For pinned Meshroom
2023.3.0 / AliceVision 3.2.0, no accepted native version-readback interface has
been established. The script does not invent `--version`, parse a filename or
infer installed versions from locks, help text, exit success or package labels.
The lock versions appear only under `declared_versions_only`. Pinned upstream
source documents the startup interfaces and library path, not a general version
option:

- `alicevision/Meshroom@v2023.3.0`: `bin/meshroom_batch`, `setupInitScriptUnix.py`
- `alicevision/AliceVision@v3.2.0`: `src/aliceVision/cmdline/cmdline.cpp`

Consequently this initial verifier always exits nonzero after writing its small
receipt and always sets `admitted: false`. Missing image/source, startup failure,
missing/mismatched manifests and absent version evidence cannot produce a green
gate. There is no version override or success bypass. A future reviewed change
must establish a documented trustworthy installed-version readback, exercise it
against the real pinned artifact and define acceptance before this can go green.
Do not treat a useful partial receipt as native engine acceptance.

No current CI triggers, permissions, publishing paths, retention policy, tenant
limits or production pins change. Existing default-off paid execution admission,
exact approved engine digest, capture measurement/hash checks and separate CAD
model approval remain unchanged.
