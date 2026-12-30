// The one button that opens a discussion (SPEC, Discussions). Tinted, so it is seen beside what starts the
// work without looking like it.
import { el } from './dom.js';
import { icon } from './icons.js';

/** `ongoing`: there is an open discussion to go back to. `compact`: a row of a list, where one word has to do. */
export function discussControl({ title, key, onClick, ongoing = false, compact = false, small = false }) {
  const words = ongoing ? 'Continue discussion' : compact ? 'Discuss' : 'Discuss with an agent';
  return el('button', { type: 'button', class: small ? 'button discuss small' : 'button discuss', dataset: { key }, 'aria-label': `${words}: ${title}`, on: { click: onClick } },
    icon('talk', 15), words);
}
