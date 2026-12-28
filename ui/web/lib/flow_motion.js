// Movement on Flow that tells of a change: work glides from the queue to its agent, and from there to you. Each says
// once what happened and then stops. With reduced motion, or while nobody can be looking, things are simply where
// they belong.

export const mayMove = () => !document.hidden && document.documentElement?.dataset.resting === undefined
  && typeof matchMedia === 'function' && !matchMedia('(prefers-reduced-motion: reduce)').matches;

/** Where everything with a key is now, to glide from there after it is drawn again. */
export function positions(root) {
  const found = new Map();
  for (const node of root.querySelectorAll('li[data-key]')) if (node.dataset.key !== 'rest') found.set(node.dataset.key, node.getBoundingClientRect());
  return found;
}

/** Glides each row and card from where it was; one that is new fades in. */
export function glide(root, before) {
  for (const node of root.querySelectorAll('li[data-key]')) {
    if (node.dataset.key === 'rest') continue;
    const was = before.get(node.dataset.key);
    const is = node.getBoundingClientRect();
    if (!was) { node.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 500 }); continue; }
    const x = was.left - is.left, y = was.top - is.top;
    if (Math.abs(x) + Math.abs(y) < 2) continue;
    // One that goes on to another column takes its time; the others only close up.
    const far = Math.abs(x) > 40;
    if (far) node.dataset.gliding = '';
    node.animate([{ transform: `translate(${x}px, ${y}px)` }, { transform: 'none' }], { duration: far ? 1500 : 450, easing: 'cubic-bezier(.45, 0, .2, 1)' })
      .finished.then(() => { delete node.dataset.gliding; }, () => {});
  }
}
