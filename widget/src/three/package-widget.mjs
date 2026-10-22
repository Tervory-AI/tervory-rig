import { cp, mkdir, stat, rm } from "node:fs/promises";
import { fileURLToPath } from "node:url";
const destination = globalThis.process.argv[2];
if (!destination?.endsWith("agents/rig/rigbox/three_d/widget")) throw new Error("Name the RIG-5 widget destination");
const source = fileURLToPath(new globalThis.URL("../../../dist/three/", import.meta.url));
await stat(source + "index.html");
await mkdir(destination, { recursive: true });
// Package only this build; obsolete hashed runtimes must not ship.
await rm(destination + "/assets", { recursive: true, force: true });
await cp(source, destination, { recursive: true });
