// Neutral GLBs produced only for the RIG-5F stand-in. Never a photo conversion service.
import { mkdir, writeFile } from "node:fs/promises";
import { MeshoptEncoder } from "meshoptimizer";
import validator from "gltf-validator";

await MeshoptEncoder.ready;
// Explicit CLI destination must be inside the checked-out RIG-5 fixture folder.
const destination = globalThis.process.argv[2];
if (!destination?.endsWith("agents/rig/rigbox/three_d/fixtures")) throw new Error("Name the RIG-5 fixture directory");
await mkdir(destination, { recursive: true });
const shapes = [
  { id: "centre", size: [160, 70, 110], colour: [0.10, 0.18, 0.30, 1],
    anchors: { left: [-80, 0, 0], right: [80, 0, 0] } },
  { id: "part-a", size: [40, 40, 40], colour: [0.65, 0.22, 0.15, 1], anchors: { attach: [20, 0, 0] } },
  { id: "part-b", size: [40, 60, 40], colour: [0.25, 0.45, 0.40, 1], anchors: { attach: [-20, 0, 0] } },
  { id: "part-tall", size: [40, 70, 40], colour: [0.55, 0.38, 0.15, 1], anchors: { attach: [20, 0, 0] } },
];
// Closed, counter-clockwise box faces. Normals are explicit for smooth lighting.
const faces = [
  [[1,0,0], [[1,-1,-1],[1,1,-1],[1,1,1],[1,-1,1]]],
  [[-1,0,0], [[-1,-1,1],[-1,1,1],[-1,1,-1],[-1,-1,-1]]],
  [[0,1,0], [[-1,1,-1],[-1,1,1],[1,1,1],[1,1,-1]]],
  [[0,-1,0], [[-1,-1,1],[-1,-1,-1],[1,-1,-1],[1,-1,1]]],
  [[0,0,1], [[-1,-1,1],[1,-1,1],[1,1,1],[-1,1,1]]],
  [[0,0,-1], [[1,-1,-1],[-1,-1,-1],[-1,1,-1],[1,1,-1]]],
];
for (const shape of shapes) {
  const values = [];
  for (const [normal, points] of faces) {
    for (const index of [0,1,2,0,2,3]) values.push(...points[index].map((n, axis) => n * shape.size[axis] / 2000), ...normal);
  }
  const vertices = new Float32Array(values);
  const compressed = MeshoptEncoder.encodeGltfBuffer(new Uint8Array(vertices.buffer), 36, 24, "ATTRIBUTES");
  const anchors = Object.fromEntries(Object.entries(shape.anchors).map(([name, position_mm]) =>
    [name, { position_mm, quaternion: [0,0,0,1] }]));
  const nodes = [{ mesh: 0, name: shape.id }, ...Object.entries(anchors).map(([name, a]) =>
    ({ name, translation: a.position_mm.map((n) => n / 1000), rotation: a.quaternion }))];
  const document = {
    asset: { version: "2.0", generator: "RIG-5F stand-in fixture builder" }, scene: 0,
    scenes: [{ nodes: nodes.map((_, i) => i) }], nodes,
    extensionsUsed: ["EXT_meshopt_compression"], extensionsRequired: ["EXT_meshopt_compression"],
    buffers: [{ byteLength: compressed.length }, { byteLength: vertices.byteLength,
      extensions: { EXT_meshopt_compression: { fallback: true } } }],
    bufferViews: [{ buffer: 1, byteOffset: 0, byteLength: vertices.byteLength, byteStride: 24, target: 34962,
      extensions: { EXT_meshopt_compression: { buffer: 0, byteOffset: 0, byteLength: compressed.length,
        byteStride: 24, count: 36, mode: "ATTRIBUTES", filter: "NONE" } } }],
    accessors: [
      { bufferView: 0, byteOffset: 0, componentType: 5126, count: 36, type: "VEC3",
        min: shape.size.map((n) => -n / 2000), max: shape.size.map((n) => n / 2000) },
      { bufferView: 0, byteOffset: 12, componentType: 5126, count: 36, type: "VEC3" },
    ],
    materials: [{ pbrMetallicRoughness: { baseColorFactor: shape.colour, metallicFactor: 0.1, roughnessFactor: 0.65 } }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0, NORMAL: 1 }, material: 0, mode: 4 }] }],
  };
  let json = new globalThis.TextEncoder().encode(JSON.stringify(document));
  const padded = new Uint8Array(Math.ceil(json.length / 4) * 4).fill(32); padded.set(json); json = padded;
  const binary = new Uint8Array(Math.ceil(compressed.length / 4) * 4); binary.set(compressed);
  const bytes = new Uint8Array(28 + json.length + binary.length);
  const header = new DataView(bytes.buffer);
  header.setUint32(0, 0x46546c67, true); header.setUint32(4, 2, true); header.setUint32(8, bytes.length, true);
  header.setUint32(12, json.length, true); header.setUint32(16, 0x4e4f534a, true); bytes.set(json, 20);
  header.setUint32(20 + json.length, binary.length, true); header.setUint32(24 + json.length, 0x004e4942, true);
  bytes.set(binary, 28 + json.length);
  const report = await validator.validateBytes(bytes, { maxIssues: 100 });
  // Khronos validates the GLB container/accessors. meshopt decoding is exercised
  // by the viewer test; this validator release does not validate that extension.
  if (report.issues.numErrors) throw new Error(JSON.stringify(report.issues));
  await writeFile(`${destination}/${shape.id}.glb`, bytes);
  await writeFile(`${destination}/${shape.id}.json`, JSON.stringify({ outward_faces: true, watertight: true,
    real_size: true, gltf_valid: true, triangles: 12, dimensions_mm: shape.size,
    compression: "meshopt", anchors }, null, 2) + "\n");
  globalThis.console.log(`${shape.id}: ${bytes.length} bytes; Khronos validator: 0 errors`);
}
