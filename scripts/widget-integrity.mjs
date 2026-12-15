import {readdir, readFile, writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import assert from 'node:assert/strict';

const root = fileURLToPath(new URL('../agents/rig/rigbox/three_d/widget/', import.meta.url));
const file = path.join(root, 'manifest.json');
const names = [];
async function walk(dir = '') {
  for (const entry of await readdir(path.join(root, dir), {withFileTypes: true})) {
    const name = path.join(dir, entry.name);
    if (entry.isDirectory()) await walk(name);
    else if (name !== 'manifest.json') names.push(name);
  }
}
await walk();
const hashes = {};
for (const name of names.sort()) hashes[name] = createHash('sha256').update(await readFile(path.join(root, name))).digest('hex');
if (process.argv.includes('--write')) await writeFile(file, JSON.stringify(hashes, null, 2) + '\n');
assert.deepEqual(JSON.parse(await readFile(file, 'utf8')), hashes, 'Missing, obsolete or modified widget asset');
for (const name of names.filter(name => name.endsWith('.js'))) {
  const text = await readFile(path.join(root, name), 'utf8');
  // Vite's generated relative ES module references, including lazy imports.
  for (const match of text.matchAll(/["'`]((?:\.\.?\/|\/3d\/)[^"'`]+\.js)["'`]/g)) {
    const target = match[1].startsWith('/3d/') ? match[1].slice(4) : path.normalize(path.join(path.dirname(name), match[1]));
    assert(hashes[target], `${name}: broken local module reference ${match[1]}`);
  }
}
const runtime = (await readFile(path.join(root, 'preview/runtime.sha256'), 'utf8')).split(' ')[0];
assert.equal(runtime, hashes['preview/runtime.js']);
console.log(`PASS: ${names.length} asset checksums and local module references`);
