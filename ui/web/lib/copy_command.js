// A command to run in a terminal, with a button that copies it. The page cannot run it and never does.
import { el } from './dom.js';

// The app's shell refuses every browser permission (electron/main.js), and with them the clipboard. A
// selected text can still be copied the old way there.
async function copy(text, node) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const range = document.createRange();
    range.selectNodeContents(node);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    return document.execCommand('copy');
  }
}

/** @param {string} about What it is for, in a few words. */
export function commandLine(about, command) {
  const code = el('code', { text: command });
  const button = el('button', { type: 'button', class: 'button small', text: 'Copy', 'aria-label': `Copy: ${about}`, 'aria-live': 'polite', on: { click: async () => {
    button.textContent = await copy(command, code) ? 'Copied' : 'Select it';
    setTimeout(() => { button.textContent = 'Copy'; }, 2000);
  } } });
  return el('div', { class: 'command' }, el('span', { class: 'label', text: about }), code, button);
}
