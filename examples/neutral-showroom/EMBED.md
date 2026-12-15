# Neutral asset embed

Run `node examples/neutral-showroom/serve.mjs` from the repository root, then open
http://127.0.0.1:8036/embed/ on the cloud computer. The example uses the same
`viewer.js` renderer as the showroom; it has no model loader or product integration.

Include `embed.css` and give an empty host a nonzero width and height. Bundle
`embed.js` using the existing pinned browser-check dependencies (the local server
already does this). Then:

```js
import { createNeutralEmbed } from './embed.js';

const host = document.querySelector('#preview'); // e.g. width: 100%; height: 420px
const preview = createNeutralEmbed(host, { fixture: 'lamp' });
host.addEventListener('neutral-preview-change', ({ detail }) => {
  console.log(detail.state, detail.fixture); // ready, lost, unavailable, unmounted
});

preview.mount();            // allocate one renderer; repeated calls do nothing
preview.resize();           // measure the host after a layout change
preview.replace('chair');   // dispose old geometry, reuse lighting and renderer
preview.unmount();          // release resources and remove only owned DOM
```

`lamp` and `chair` are the only accepted fixtures. They are generated ordinary
objects; arbitrary URLs, uploaded models and catalogue assets are not accepted.
Invalid replacements throw before altering the current fixture. Replacement while
unmounted selects the fixture for the next mount. Resize and repeated unmount are
safe while unmounted. A second instance cannot mount into an already-owned host.

ResizeObserver also tracks host layout changes automatically, with DPR capped at
2 and rendering only on demand. The explicit resize method is useful immediately
after changing an application's layout. Zero-size hosts can be resized later.

On context loss the renderer releases its resources and emits `lost`. Keep a retry
button outside the embed and call `mount()` to recreate the selected fixture.
Do not loop retries: unavailable WebGL emits `unavailable` and mount throws.
Unmount on route/component teardown or pagehide. Removing the host alone does not
call teardown; the embedding application owns that lifecycle responsibility.

Each instance owns its keyboard-description ID and supports arrows, +/− and Home.
The example returns focus to its retry button after failure. It contains no
automatic rotation or damping, including under reduced-motion preferences.

Run `node examples/neutral-showroom/embed-proof.mjs` for native Chromium desktop
and narrow-viewport proof of the example and API. Receipts/screenshots go to
`.tmp/neutral-embed-proof/`. The existing `proof.mjs` remains the showroom regression.
These are local software-WebGL checks, not production or physical-GPU validation.
