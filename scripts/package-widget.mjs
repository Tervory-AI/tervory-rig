// Build output is packaged under a content hash for Rig's public asset route.
// Usage after npm run build: node scripts/package-widget.mjs <output-directory>
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { gzipSync } from "node:zlib";

const target = process.argv[2];
if (!target) throw new Error("Provide an output directory");
const body = readFileSync(new URL("../dist/tervory-rig.umd.js", import.meta.url));
const gzipBytes = gzipSync(body).length;
if (gzipBytes > 150 * 1024) throw new Error("Widget exceeds 150 KB gzipped");
const hash = createHash("sha256").update(body).digest("hex");
const file = `tervory-rig.${hash}.umd.js`;
const integrity = `sha384-${createHash("sha384").update(body).digest("base64")}`;
mkdirSync(target, { recursive: true });
writeFileSync(resolve(target, file), body);
writeFileSync(resolve(target, "manifest.json"), JSON.stringify({ file, integrity, gzip_bytes: gzipBytes }, null, 2) + "\n");
console.log(`${file}: ${gzipBytes} bytes gzipped`);
