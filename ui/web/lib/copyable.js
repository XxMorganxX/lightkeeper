// A command or a path to copy. The desktop app gives no page the clipboard, so there is a second way.
import { el } from './dom.js';

const SAID_MS = 2000;

/** Copies by selecting, as an old browser would. Whether it worked. */
function copyBySelecting(text) {
  const box = el('textarea', { class: 'visually-hidden', 'aria-hidden': 'true', readonly: true });
  box.value = text;
  const back = document.activeElement;
  // Inside an open dialog only what is in it can be selected.
  (back?.closest?.('dialog') || document.body).append(box);
  box.select();
  let worked = false;
  try {
    worked = document.execCommand('copy');
  } catch { /* said below */ }
  box.remove();
  back?.focus?.();
  return worked;
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return copyBySelecting(text);
  }
}

/** The text in a box, with a button that copies it. Keyed by the text, so a redraw never copies another one's. */
export function copyable(text, label = 'the command') {
  const button = el('button', { type: 'button', class: 'button small', 'aria-label': `Copy ${label}`, text: 'Copy', on: { click: async () => {
    button.textContent = await copyText(text) ? 'Copied' : 'Select it to copy';
    setTimeout(() => { button.textContent = 'Copy'; }, SAID_MS);
  } } });
  return el('div', { class: 'copyable', dataset: { key: `copy:${text}` } }, el('pre', { tabindex: '0', 'aria-label': label }, el('code', { text })), button);
}
