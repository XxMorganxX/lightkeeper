// The card that says who a bird is while the pointer is on it. It follows the bird,
// takes no clicks, and stays a moment after the pointer has lost a bird on the move.
import { drawBird } from './birds.js';
import { NAMES } from './names.js';

const LINGER_SECONDS = 1.3;
const EASY_PX = 9; // How far off a bird the pointer may be: they are small and quick.
const GAP_PX = 14;
const EDGE_PX = 12;
const PORTRAIT = 52;

/** `birdsNow()` gives `[{ species, x, y, reach }]` for the birds that can be seen, in window pixels. */
export function createBirdWatch({ birdsNow, look }) {
  const card = document.createElement('div');
  card.className = 'bird-card';
  card.setAttribute('aria-hidden', 'true');
  const portrait = document.createElement('canvas');
  const words = document.createElement('div');
  const line = (tag, name) => {
    const node = document.createElement(tag);
    node.className = name;
    words.append(node);
    return node;
  };
  const parts = { name: line('p', 'bird-name'), title: line('p', 'bird-title'), story: line('p', 'bird-story'), from: line('p', 'bird-from') };
  card.append(portrait, words);

  let pointer = null;
  let watched = null;
  let lost = 0;
  let size = { width: 0, height: 0 };

  document.addEventListener(
    'pointermove',
    (event) => {
      pointer = event.pointerType === 'touch' ? null : { x: event.clientX, y: event.clientY };
    },
    { passive: true },
  );
  document.documentElement.addEventListener('pointerleave', () => {
    pointer = null;
  });

  function paint(species) {
    const ratio = Math.min(3, window.devicePixelRatio || 1);
    portrait.width = portrait.height = PORTRAIT * ratio;
    const c = portrait.getContext('2d');
    c.setTransform(ratio, 0, 0, ratio, 0, 0);
    c.translate(PORTRAIT * 0.47, PORTRAIT * 0.86);
    c.scale(0.43, 0.43);
    drawBird(c, species, { pose: 'perch', time: 1, seed: 0, night: look() === 'night' });
  }
  function introduce(species) {
    watched = species;
    Object.entries(parts).forEach(([key, node]) => {
      node.textContent = NAMES[species][key];
    });
    paint(species);
    document.body.append(card);
    size = { width: card.offsetWidth, height: card.offsetHeight };
  }
  function dismiss() {
    watched = null;
    card.remove();
  }
  function place({ x, y, reach }) {
    const left = Math.max(EDGE_PX, Math.min(window.innerWidth - size.width - EDGE_PX, x - 40));
    const above = y - reach - GAP_PX - size.height;
    card.style.transform = `translate(${Math.round(left)}px, ${Math.round(above > EDGE_PX ? above : y + reach + GAP_PX)}px)`;
  }

  return {
    dismiss,
    step(seconds) {
      const birds = birdsNow();
      const under =
        pointer && !document.querySelector('dialog[open]')
          ? birds
              .map((bird) => ({ bird, off: Math.hypot(bird.x - pointer.x, bird.y - pointer.y) - bird.reach }))
              .filter(({ off }) => off < EASY_PX)
              .sort((a, b) => a.off - b.off)[0]?.bird
          : null;
      if (under) {
        lost = 0;
        if (under.species !== watched) introduce(under.species);
      } else if (watched && (lost += seconds) > LINGER_SECONDS) dismiss();
      const bird = watched && birds.find(({ species }) => species === watched);
      if (bird) place(bird);
      else if (watched) dismiss();
    },
  };
}
