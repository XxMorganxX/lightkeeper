// Browser notifications. In the app the Electron process shows native ones, by the same rules.
import { openJob } from './router.js';
import { parts, shell, state } from './state.js';
import { api } from '../lib/api.js';
import { attentionNote } from '../lib/attention_rule.js';
import { byId } from '../lib/dom.js';
import { needsJobLookup, notificationFor } from '../lib/notification_rule.js';

export async function maybeNotify(event) {
  if (!('Notification' in window) || Notification.permission !== 'granted' || !needsJobLookup(event)) return;
  let job = null;
  try {
    job = await api.job(event.job_id);
  } catch {
    job = null;
  }
  const note = notificationFor(event, job, state.config.notifications);
  if (!note) return;
  const shown = new Notification(note.title, { body: note.body, tag: `${note.kind}-${note.jobId}` });
  shown.addEventListener('click', () => {
    window.focus();
    openJob(note.jobId);
    shown.close();
  });
}

// In the app the Electron process notifies; in a plain browser the page does, by the same rule.
let attentionSeen = null;

export async function loadAttention() {
  const items = await parts.attention.load();
  if (shell || !('Notification' in window) || Notification.permission !== 'granted') return;
  const { seen, note } = attentionNote(items, attentionSeen);
  attentionSeen = seen;
  if (!note) return;
  const shown = new Notification(note.title, { body: note.body, tag: `attention-${note.jobId || ''}` });
  shown.addEventListener('click', () => { window.focus(); location.hash = note.jobId ? `#job=${note.jobId}` : '#attention'; shown.close(); });
}

export function setUpNotificationToggle() {
  const button = byId('notify-toggle');
  if (shell || !('Notification' in window)) return;
  const render = () => {
    button.hidden = Notification.permission === 'granted';
    button.disabled = Notification.permission === 'denied';
    button.textContent = 'Notify me'; // the bell itself is the notification list (SPEC, Trash, bell and what needs you)
    button.title = Notification.permission === 'denied' ? 'Notifications blocked' : 'Notify me';
    button.setAttribute('aria-label', button.title);
  };
  button.addEventListener('click', async () => {
    await Notification.requestPermission();
    render();
  });
  render();
}
