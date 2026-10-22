import { build } from "vite";
import { fileURLToPath } from "node:url";
import { readFile, writeFile, copyFile, mkdir } from "node:fs/promises";
import { createHash } from "node:crypto";
import { Buffer } from "node:buffer";
const root = fileURLToPath(new globalThis.URL(".", import.meta.url));
const output = fileURLToPath(new globalThis.URL("../../../dist/three/", import.meta.url));
if (!globalThis.process.argv.includes("--site-only")) {
await build({ configFile: false, root, build: {
  lib: { entry: root + "runtime-source.mjs", formats: ["es"], fileName: () => "runtime.js" },
  outDir: root, emptyOutDir: false, minify: true,
  rollupOptions: { output: { banner: "/* eslint-disable */\n// Generated from runtime-source.mjs; three.js 0.160.0, MIT. See THREE-LICENSE.txt." } },
}});
await copyFile(root + "node_modules/three/LICENSE", root + "THREE-LICENSE.txt");
const bytes = Buffer.from("/* eslint-disable */\n// Generated, pinned three.js runtime. See THREE-LICENSE.txt.\n" + await readFile(root + "runtime.js", "utf8"));
await writeFile(root + "runtime.js", bytes);
await writeFile(root + "runtime.sha256", createHash("sha256").update(bytes).digest("hex") + "  runtime.js\n");
}
await build({ configFile: false, root, base: "/3d/", build: {
  outDir: output, emptyOutDir: true, rollupOptions: { input: root + "index.html" },
}});
await mkdir(output + "/assets/basis", { recursive: true });
for (const name of ["basis_transcoder.js", "basis_transcoder.wasm"]) {
  await copyFile(root + "node_modules/three/examples/jsm/libs/basis/" + name, output + "/assets/basis/" + name);
}
await copyFile(root + "THREE-LICENSE.txt", output + "/THREE-LICENSE.txt");
await copyFile(root + "node_modules/meshoptimizer/LICENSE.md", output + "/MESHOPT-LICENSE.txt");
await copyFile(root + "node_modules/three/examples/jsm/libs/basis/README.md", output + "/BASIS-NOTICE.md");
await copyFile(root + "node_modules/gltf-validator/LICENSE", output + "/APACHE-2.0-LICENSE.txt");

// The private Workspace review page uses the same pinned renderer.
await mkdir(output + "/preview/basis", { recursive: true });
await copyFile(root + "runtime.js", output + "/preview/runtime.js");
for (const name of ["basis_transcoder.js", "basis_transcoder.wasm"]) {
  await copyFile(output + "/assets/basis/" + name, output + "/preview/basis/" + name);
}
