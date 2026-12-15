import { createShowroom } from './viewer.js';

const host = document.querySelector('#viewport');
const toggle = document.querySelector('#toggle');
const status = document.querySelector('#status');
const controls = [...document.querySelectorAll('[data-fixture], #rotate, #reset, #zoom-in, #zoom-out')];
let viewer;
function close(message = 'Preview closed. Open it again when you are ready.') {
  viewer?.dispose();
  viewer = undefined;
  controls.forEach((button) => { button.disabled = true; });
  toggle.textContent = 'Open preview';
  status.textContent = message;
  host.dataset.state = 'closed';
}
function open() {
  try {
    viewer = createShowroom(host, () => {
      close('The graphics context was lost. Open the preview to retry.');
      toggle.focus();
    });
    controls.forEach((button) => { button.disabled = false; });
    document.querySelectorAll('[data-fixture]').forEach((button) => {
      button.setAttribute('aria-pressed', String(button.dataset.fixture === 'lamp'));
    });
    toggle.textContent = 'Close preview';
    status.textContent = 'Drag to orbit · Scroll or pinch to zoom';
    host.dataset.state = 'ready';
  } catch {
    close('WebGL is unavailable. Try a browser with hardware acceleration enabled.');
    host.dataset.state = 'unavailable';
  }
}
toggle.addEventListener('click', () => viewer ? close() : open());
document.querySelectorAll('[data-fixture]').forEach((button) => {
  button.addEventListener('click', () => {
    viewer?.select(button.dataset.fixture);
    document.querySelectorAll('[data-fixture]').forEach((item) => {
      item.setAttribute('aria-pressed', String(item === button));
    });
  });
});
document.querySelector('#rotate').addEventListener('click', () => viewer?.rotate());
document.querySelector('#reset').addEventListener('click', () => viewer?.reset());
document.querySelector('#zoom-in').addEventListener('click', () => viewer?.zoom(0.9));
document.querySelector('#zoom-out').addEventListener('click', () => viewer?.zoom(1 / 0.9));
window.addEventListener('pagehide', () => close());
window.addEventListener('pageshow', (event) => { if (event.persisted) open(); });
open();
