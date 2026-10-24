import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { gzipSync } from "node:zlib";
import { MeshoptDecoder } from "meshoptimizer";

test("base ES and UMD widget bundles contain no 3D runtime and stay below 150 KB gzip", async () => {
  for (const file of ["tervory-rig.js", "tervory-rig.umd.js"]) {
    const bytes = await readFile(new globalThis.URL("../../../dist/" + file, import.meta.url));
    assert.ok(gzipSync(bytes).length < 150 * 1024);
    assert.doesNotMatch(bytes.toString(), /WebGLRenderer|GLTFLoader|MeshoptDecoder|rig_3d/);
  }
});

test("the pinned runtime matches its committed checksum", async () => {
  const bytes = await readFile(new globalThis.URL("runtime.js", import.meta.url));
  const checksum = await readFile(new globalThis.URL("runtime.sha256", import.meta.url), "utf8");
  assert.equal(createHash("sha256").update(bytes).digest("hex"), checksum.split(" ")[0]);
});

test("neutral stand-ins decode to closed, outward meshes at real millimetre dimensions", async () => {
  const root = globalThis.process.env.RIG_3D_FIXTURE_DIR;
  assert.ok(root, "Set RIG_3D_FIXTURE_DIR to the companion Tank fixture directory");
  await MeshoptDecoder.ready;
  for (const name of ["centre", "part-a", "part-b", "part-tall"]) {
    const bytes = await readFile(`${root}/${name}.glb`);
    const report = JSON.parse(await readFile(`${root}/${name}.json`, "utf8"));
    const length = bytes.readUInt32LE(12);
    const doc = JSON.parse(bytes.subarray(20, 20 + length).toString());
    const ext = doc.bufferViews[0].extensions.EXT_meshopt_compression;
    const vertices = new Uint8Array(ext.count * ext.byteStride);
    MeshoptDecoder.decodeGltfBuffer(vertices, ext.count, ext.byteStride,
      bytes.subarray(28 + length, 28 + length + ext.byteLength), ext.mode, ext.filter);
    const values = new Float32Array(vertices.buffer);
    const points = Array.from({ length: ext.count }, (_, i) => Array.from(values.slice(i * 6, i * 6 + 3)));
    const edges = new Map();
    for (let i = 0; i < points.length; i += 3) {
      const [a,b,c] = points.slice(i,i+3);
      const u=b.map((n,j)=>n-a[j]), v=c.map((n,j)=>n-a[j]);
      const cross=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]];
      assert.ok(cross.reduce((sum,n,j)=>sum+n*(a[j]+b[j]+c[j])/3,0)>0, "Every face points outward");
      for (const [start,end] of [[a,b],[b,c],[c,a]]) {
        const key=[JSON.stringify(start),JSON.stringify(end)].sort().join(":"); edges.set(key,(edges.get(key)||0)+1);
      }
    }
    assert.ok([...edges.values()].every((count)=>count===2), "Every edge is closed");
    for(let axis=0;axis<3;axis++) {
      const extent=(Math.max(...points.map((p)=>p[axis]))-Math.min(...points.map((p)=>p[axis])))*1000;
      assert.ok(Math.abs(extent-report.dimensions_mm[axis])<0.001);
    }
    assert.ok(bytes.length<5_000_000);
  }
});

test("disabled Open controls explain themselves in plain English", () => {
  const html = readFileSync(new globalThis.URL("./index.html", import.meta.url), "utf8");
  assert.match(html, /id="open"[\s\S]*?aria-describedby="message"/);
  assert.match(html, /id="kiosk"[\s\S]*?aria-describedby="message"/);
  assert.match(html, /id="open"[\s\S]*?\bdisabled\b/);
  assert.match(html, /id="kiosk"[\s\S]*?\bdisabled\b/);
  const page = readFileSync(new globalThis.URL("./test-page.ts", import.meta.url), "utf8");
  assert.match(page, /Not available yet/);
  assert.match(page, /not included for this shop/);
  assert.match(page, /aria-disabled/);
  assert.doesNotMatch(page, /Price has not been set/);
  assert.doesNotMatch(page, /TRELLIS|Blender|CAD|\.step|\.stl/i);
});
