import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const require = createRequire(new URL('../../scripts/browser-check/package.json', import.meta.url));
const { build } = require('esbuild');
const directory = fileURLToPath(new URL('.', import.meta.url));

// Bundle from the existing lockfile, into memory; serve only these preview files.
export async function serve(port = 0) {
  const bundleEntry = (name, external = []) => build({
    entryPoints: [`${directory}${name}`], bundle: true, write: false, format: 'esm', external,
    nodePaths: [fileURLToPath(new URL('../../scripts/browser-check/node_modules', import.meta.url))],
  });
  const [bundle, embed, example] = await Promise.all([
    bundleEntry('main.js'), bundleEntry('embed.js'), bundleEntry('embed-example.js', ['./embed.js']),
  ]);
  const files = new Map([
    ['/', ['text/html', await readFile(`${directory}index.html`)]],
    ['/style.css', ['text/css', await readFile(`${directory}style.css`)]],
    ['/main.js', ['text/javascript', bundle.outputFiles[0].contents]],
    ['/embed/', ['text/html', await readFile(`${directory}embed.html`)]],
    ['/embed.js', ['text/javascript', embed.outputFiles[0].contents]],
    ['/embed-example.js', ['text/javascript', example.outputFiles[0].contents]],
    ['/embed.css', ['text/css', await readFile(`${directory}embed.css`)]],
    ['/embed-guide', ['text/plain; charset=utf-8', await readFile(`${directory}EMBED.md`)]],
  ]);
  const server = createServer((request, response) => {
    const file = files.get(new URL(request.url, 'http://localhost').pathname);
    if (!file || !['GET', 'HEAD'].includes(request.method)) {
      response.writeHead(404).end();
      return;
    }
    response.writeHead(200, {
      'Content-Type': file[0], 'Cache-Control': 'no-store',
      'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; img-src data:; connect-src 'none'; base-uri 'none'; frame-ancestors 'none'",
      'X-Content-Type-Options': 'nosniff',
    });
    response.end(request.method === 'HEAD' ? undefined : file[1]);
  });
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(port, '127.0.0.1', resolve);
  });
  return server;
}
if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const server = await serve(Number(process.env.PORT || 8036));
  console.log(`Neutral showroom: http://127.0.0.1:${server.address().port}/`);
}
