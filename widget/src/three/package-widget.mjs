import { cp, mkdir, stat } from "node:fs/promises";
import { fileURLToPath } from "node:url";
const destination = globalThis.process.argv[2];
if (!destination?.endsWith("agents/rig/rigbox/three_d/widget")) throw new Error("Name the RIG-5 widget destination");
const source = fileURLToPath(new globalThis.URL("../../../dist/three/", import.meta.url));
await stat(source + "index.html");
await mkdir(destination, { recursive: true });
// Retain old hashed assets so an already-open page continues to work.
await cp(source, destination, { recursive: true });
