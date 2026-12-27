// The handle on the sidebar's right edge.
import { SIDE_MOST, readSize, sizeAfterKey, sizeCookie, toSize } from './side_size.js';

const MOVED_PX = 3;
const PAST_PX = 40; // How far beyond the sidebar's widest the pull goes on to the scene.

/** `onPulledPast()` is called once in a drag that goes on well past the sidebar's widest. */
export function setUpSidePanel({ sidebar, handle, onPulledPast }) {
  const root = document.documentElement;
  let size = 1;
  let drag = null;

  function set(next) {
    size = toSize(next);
    root.style.setProperty('--side-stretch', size);
    handle.setAttribute('aria-valuenow', Math.round(size * 100));
    handle.setAttribute('aria-valuetext', `${Math.round(size * 100)}%`);
  }
  const keep = () => {
    document.cookie = sizeCookie(size);
  };

  handle.setAttribute('aria-valuemin', 100);
  handle.setAttribute('aria-valuemax', Math.round(SIDE_MOST * 100));
  handle.addEventListener('pointerdown', (event) => {
    if (event.button !== 0) return;
    event.preventDefault();
    handle.setPointerCapture(event.pointerId);
    drag = { x: event.clientX, moved: false, past: false };
  });
  handle.addEventListener('pointermove', (event) => {
    if (!drag || (!drag.moved && Math.abs(event.clientX - drag.x) < MOVED_PX)) return;
    drag.moved = true;
    root.classList.add('sizing-side');
    const usual = parseFloat(getComputedStyle(root).getPropertyValue('--side-width'));
    const wide = event.clientX - sidebar.getBoundingClientRect().left;
    set(wide / usual);
    if (drag.past || wide < usual * SIDE_MOST + PAST_PX) return;
    drag.past = true;
    onPulledPast();
  });
  handle.addEventListener('lostpointercapture', () => {
    if (drag?.moved) keep();
    drag = null;
    root.classList.remove('sizing-side');
  });
  handle.addEventListener('dblclick', () => {
    set(1);
    keep();
  });
  handle.addEventListener('keydown', (event) => {
    const next = sizeAfterKey(size, event.key);
    if (next === null) return;
    event.preventDefault();
    set(next);
    keep();
  });
  set(readSize(document.cookie));
}
