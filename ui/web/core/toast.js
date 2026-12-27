// One line at the foot of the page that says what just happened, and goes away by itself.
import { byId, el } from '../lib/dom.js';
import { visibleText } from '../lib/visible_text.js';

let toastTimer = null;

const JOB_ID_PATTERN = /^jb_[0-9a-f]{12}$/;

export function toast(text, jobId) {
  let node = byId('toast');
  if (!node) {
    node = el('div', { id: 'toast', class: 'toast', role: 'status', 'aria-live': 'polite' });
    document.body.append(node);
  }
  node.textContent = visibleText(text);
  if (JOB_ID_PATTERN.test(jobId)) node.append(el('a', { href: '#job=' + jobId, text: 'View job',
    on: { click: () => { node.hidden = true; } } }));
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { node.hidden = true; }, 5000);
}
