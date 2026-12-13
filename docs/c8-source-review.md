# C8 capture source review candidate

This branch rebases only the private capture intake/consumer/admission prerequisites,
reviewed measurements and tests-only image verifier. It is not native reconstruction
acceptance. No runtime binding or execution workflow is enabled.

Rig base: f045ed2bc5ca1783deaaa217d54c4bd83db5a323.
Rig source: d59fd91400e6af90a336f5e589a525861a444c12 (capture consumer),
a216ae9b872a66b988b753bdad35614e344dee9b (Brain bridge),
2fde513da930433702d58e4b25dba99bf16e9f40 (normal package imports),
00e5e8c356e2695509920c5ea9fe804c329e0cd6 (measurements),
5ea7ebbd97c769609917de691ae05fe581c1be1f (opt-in verifier).

The capture-only provenance/checksum changes were reconciled against canonical
Engine and Store, without local CAD import, annotation history, shopper grants,
private sharing or R4. The existing Workspace approval corridor gains the optional
model_sha256 field, required for capture results. Existing ordinary approval stays
unchanged. The local CAD import lane is not bundled. Generated root Dockerfiles
were regenerated only through scripts/product_dockerfiles.py --write from their
maintained sources. No workflow file is changed. Capture tests are registered in
MOVED-PATHS.txt for the existing composed test runner; no fixture files are added.

The immutable handoff binds 64 photo versions/hashes, dimensions, measurement
units/frame/anchors and explicit review. BrainCaptureConsumer and Brain capture
admission remain off by default. Execution requires the existing approved tenant,
principal, exact image digest, job, budget and approval; no UI creates authority.
Meshroom 2023.3.0 / AliceVision 3.2.0 and their existing source hashes are unchanged.

Order: Rig, then Tank, then Workspace. Roll back Workspace, then Tank, then Rig;
leave capture bindings disabled throughout source review. Do not roll back schema
by deleting capture tables or discard saved handoffs. Native image/version readback,
real Forge acceptance, runtime binding, storage and authorized execution remain
separate gates. This rebase received diff/syntax/secret checks only, no builds,
application runtimes, GPU/provider jobs or external training.
