// Keep the last unresolved action visible after the transient toast goes away. The bell keeps them all. The notice
// never steals focus and never makes a decision on the user's behalf.
import { setActionDiagnosticHandler } from './api.js';
import { el } from './dom.js';

export function installActionDiagnostics() {
  let current;
  function dismiss() {
    current?.notice.remove();
    current = null;
  }
  setActionDiagnosticHandler((path, failure) => {
    if (!failure) {
      if (current?.path === path) dismiss();
      return;
    }
    dismiss();
    const title = el('strong');
    const detail = el('p');
    const message = el('p', { class: 'diagnostic-original' }, failure.message);
    const notice = el('aside', { class: 'action-diagnostic', 'aria-label': 'Action guidance' },
      el('button', { type: 'button', class: 'button small', on: { click: dismiss } }, 'Dismiss'),
      el('div', { role: 'status', 'aria-live': 'polite', 'aria-atomic': 'true' }, title, message, detail));
    current = { path, notice };
    const dialog = document.querySelector('dialog[open]');
    (dialog || document.body).append(notice);
    // A dialog can close while the agent is checking. Keep the outcome available.
    dialog?.addEventListener('close', () => {
      if (current?.notice === notice) document.body.append(notice);
    }, { once: true });
    title.textContent = 'Checking what happened…';
    Promise.resolve(failure.answer).then(answer => {
      if (current?.notice !== notice) return;
      title.textContent = answer?.explanation ? 'Agent diagnosis' : 'What to check';
      const next = answer?.next || 'Check the current status before repeating the action.';
      detail.replaceChildren(el('span', {}, [answer?.explanation, next].filter(Boolean).join(' ')));
    });
  });
}
