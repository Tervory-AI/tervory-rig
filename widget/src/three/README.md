# RIG-5 engine and plain test page

Frames 06–07 are not approved yet. This companion is a plain test page, not
replacement UI for frames 01–05. The base ES/UMD bundles have no 3D imports.
`openThreeD` checks the authenticated shop entitlement and approved assembly
before dynamically importing the viewer. No model or compatibility is invented
in the browser. Build both the normal widget and this companion.

Run `npm ci` at the repository root, then `npm ci --prefix widget/src/three`
and `npm run build --prefix widget/src/three`. Three.js 0.180.0 (MIT) is a
separate generated runtime. The root dependency declarations and other lanes'
widget screens remain unchanged. Generated output is reproducible from the
nested lockfile. The main widget remains under 150 KB gzip.

The companion's tests and deployment instructions are supplied with this lane.
