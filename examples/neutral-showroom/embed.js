import { createShowroom } from './viewer.js';

const owners = new WeakMap();
let nextId = 0;
const validate = (fixture) => {
  if (!['lamp', 'chair'].includes(fixture)) throw new TypeError('Choose the lamp or chair fixture');
};

// Owns only the subtree it appends. No model URLs, loaders or product integration.
export function createNeutralEmbed(host, { fixture = 'lamp' } = {}) {
  if (!(host instanceof HTMLElement)) throw new TypeError('A host element is required');
  validate(fixture);
  let viewer, surface, description, state = 'unmounted';
  const token = {};
  function announce(next) {
    state = next;
    host.dispatchEvent(new CustomEvent('neutral-preview-change', { detail: { state, fixture } }));
  }
  function remove() {
    viewer?.dispose();
    viewer = undefined;
    surface?.remove();
    description?.remove();
    surface = description = undefined;
    if (owners.get(host) === token) owners.delete(host);
  }
  return {
    get state() { return state; },
    get fixture() { return fixture; },
    mount() {
      if (viewer) return;
      if (owners.has(host) && owners.get(host) !== token) throw new Error('Host already has a neutral preview');
      remove();
      owners.set(host, token);
      surface = document.createElement('div');
      surface.className = 'neutral-embed';
      description = document.createElement('p');
      description.id = `neutral-embed-help-${++nextId}`;
      description.hidden = true;
      description.textContent = 'Arrow keys orbit. Plus and minus zoom. Home resets. Drag to orbit or pinch to zoom.';
      host.append(surface, description);
      try {
        viewer = createShowroom(surface, () => {
          // createShowroom has already disposed the lost renderer. Retry is explicit.
          viewer = undefined;
          announce('lost');
        }, { describedBy: description.id });
        viewer.select(fixture);
      } catch (error) {
        remove();
        announce('unavailable');
        throw error;
      }
      announce('ready');
    },
    resize() { viewer?.resize(); },
    replace(nextFixture) {
      validate(nextFixture); // A rejected replacement leaves the current preview intact.
      if (fixture === nextFixture) return;
      viewer?.select(nextFixture);
      fixture = nextFixture;
      announce(state);
    },
    unmount() {
      remove();
      if (state !== 'unmounted') announce('unmounted');
    },
  };
}
