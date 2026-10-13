// Fails the build if the script-tag bundle carries the sample catalogue.
import { readFileSync } from "node:fs";

const umd = readFileSync(new URL("../dist/tervory-rig.umd.js", import.meta.url), "utf8");
const catalogue = JSON.parse(readFileSync(new URL("../widget/src/mock/catalogue.json", import.meta.url), "utf8"));
const items = Array.isArray(catalogue) ? catalogue : (catalogue.products ?? Object.values(catalogue).flat());
const names = items
  .map((item) => (item && typeof item === "object" ? item.name : null))
  .filter((name) => typeof name === "string" && name.length > 6)
  .slice(0, 25);
if (names.length === 0) {
  console.error("check-bundle: could not read product names from the sample catalogue");
  process.exit(1);
}
const leaked = names.filter((name) => umd.includes(name));
if (leaked.length) {
  console.error(`tervory-rig.umd.js contains sample data: ${leaked.slice(0, 3).join(", ")}`);
  process.exit(1);
}
if (!umd.includes("mock_not_bundled")) {
  console.error("tervory-rig.umd.js is missing the mock stand-in");
  process.exit(1);
}
console.log(`tervory-rig.umd.js: no sample data (${names.length} names checked)`);
