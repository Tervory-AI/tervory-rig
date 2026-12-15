import { createNeutralEmbed } from './embed.js';

const host = document.querySelector('#embed-host');
const preview = createNeutralEmbed(host);
const mount = document.querySelector('#mount');
const replace = document.querySelector('#replace');
host.addEventListener('neutral-preview-change', ({ detail }) => {
  document.querySelector('#embed-status').textContent = `${detail.state} · ${detail.fixture}`;
  host.dataset.state = detail.state;
  replace.textContent = `Swap to ${detail.fixture === 'lamp' ? 'chair' : 'lamp'}`;
  if (detail.state === 'lost' || detail.state === 'unavailable') mount.focus();
});
function start() {
  try { preview.mount(); } catch {
    document.querySelector('#embed-status').textContent = 'Preview unavailable. Mount preview to retry.';
  }
}
mount.addEventListener('click', start);
replace.addEventListener('click', () => preview.replace(preview.fixture === 'lamp' ? 'chair' : 'lamp'));
document.querySelector('#resize').addEventListener('click', () => {
  host.classList.toggle('compact');
  preview.resize();
});
document.querySelector('#unmount').addEventListener('click', () => preview.unmount());
window.addEventListener('pagehide', () => preview.unmount());
window.addEventListener('pageshow', (event) => { if (event.persisted) start(); });
start();
