// The bell (SPEC, Trash, bell and what needs you): what needs the owner, what agents are putting right, and
// what happened, in one
// panel on every page. The history is the service's; only a failed press it could not be told of yet lives
// here. Titles, reasons and diagnoses can quote anyone, so all of it goes through el() as text.
import { whyNotRead } from './api.js';
import { el } from './dom.js';
import { morphChildren } from './reconcile.js';
import { ago, nowSeconds, repoName } from './format.js';
import { placeOf } from './attention_page.js';
import { atWork, entryPlace, withNewest } from './bell_words.js';

const NEEDS_SHOWN = 4;
const MESSAGE_MAX = 1000; // `notifications.message_max` of the service
const JOB_IN_PATH = /\bjb_[0-9a-f]{12}\b/;
const MARGIN = 8;

/**
 * @param {object} options
 * @param {HTMLElement} options.button The bell. It names `panel` in `popovertarget`.
 * @param {HTMLElement} options.badge How many entries are new.
 * @param {HTMLElement} options.panel A popover.
 * @param {() => object[]} options.jobs The jobs as the page has them.
 * @param {{items: () => object[], quick: (item: object) => Node|null}} options.attention Needs attention.
 * @param {() => void} options.onSamePlace A row was pressed that leads to the address already open.
 */
export function createBell({ button, badge, panel, api, jobs, attention, onError, onSamePlace }) {
  let held = { items: [], next: null, seen: 0, unread: 0 };
  let error = '';
  let loaded = false;
  let newFrom = 0; // entries after this one were new when the panel was opened
  let reading = null;
  let again = false;
  let loadingOlder = false;
  let notices = []; // failed presses the service has not been told of yet, newest first

  const isOpen = () => panel.matches(':popover-open');
  const newCount = () => held.unread + notices.filter((notice) => !notice.read).length;

  // ---------- reading ----------

  async function readOnce() {
    for (const notice of notices.filter((one) => one.state === 'ready')) await tell(notice);
    try {
      const page = await api.notifications();
      held = { ...withNewest(held, page), seen: page.seen, unread: page.unread };
      // What the service now lists needs no second row. Read here is read there.
      const told = notices.filter((notice) => notice.state === 'told');
      notices = notices.filter((notice) => notice.state !== 'told');
      error = '';
      loaded = true;
      if (isOpen() || (held.unread && held.unread <= told.filter((notice) => notice.read).length)) await markSeen();
    } catch (err) {
      error = whyNotRead(err, (plain) => `The history could not be refreshed. ${plain}`);
      if (err.status !== 404) onError(err);
    }
    draw();
  }

  /** One read at a time. A call during a read is followed by one more, so nothing that just happened is missed. */
  function load() {
    if (reading) { again = true; return reading; }
    reading = (async () => {
      do { again = false; await readOnce(); } while (again);
    })().finally(() => { reading = null; });
    return reading;
  }

  async function older() {
    if (loadingOlder || held.next === null) return;
    loadingOlder = true;
    draw();
    try {
      const page = await api.notifications(held.next);
      const have = new Set(held.items.map((item) => item.seq));
      held = { ...held, items: [...held.items, ...page.items.filter((item) => !have.has(item.seq))], next: page.next };
    } catch (err) {
      onError(err);
      error = `Older ones could not be read. ${err.plain || err.message || err}`;
    }
    loadingOlder = false;
    draw();
  }

  async function markSeen() {
    for (const notice of notices) notice.read = true;
    const newest = held.items[0]?.seq || 0;
    if (newest <= held.seen) return;
    try {
      const answer = await api.notificationsSeen(newest);
      held = { ...held, seen: answer.seen, unread: answer.unread };
    } catch (err) {
      onError(err); // the number stays, and opening it again says it again
    }
  }

  // ---------- a press that failed ----------

  async function tell(notice) {
    notice.state = 'telling';
    const { press, message, explanation, next, job } = notice;
    try {
      await api.reportFailedAction({ press, message, ...(explanation ? { explanation } : {}), ...(next ? { next } : {}), ...(job ? { job_id: job } : {}) });
      notice.state = 'told';
    } catch (err) {
      // No answer: told at the next read, under the same `press`. A refusal would be refused again.
      notice.state = !err.status || err.status >= 500 ? 'ready' : 'kept';
    }
  }

  /**
   * @param {object} failure
   * @param {string} failure.path The call that failed; a job is named by it.
   * @param {string} [failure.code] The service's own code for it.
   * @param {string} failure.message What the page said.
   * @param {Promise<{explanation?: string, next?: string}|null>} [failure.answer] An agent's diagnosis, when one is being made.
   */
  async function raise({ path, code, message, answer }) {
    const notice = { press: crypto.randomUUID(), at: nowSeconds(), message: (String(message || '').trim() || 'It did not go through.').slice(0, MESSAGE_MAX),
      job: JOB_IN_PATH.exec(path)?.[0] || null, state: 'checking', read: false };
    // The service has a refused merge in its trace already.
    if (code === 'merge_failed' && !answer) return;
    notices = [notice, ...notices];
    draw();
    const found = await Promise.resolve(answer).catch(() => null);
    if (code === 'merge_failed' && !found?.explanation) notices = notices.filter((one) => one !== notice);
    else Object.assign(notice, { state: 'ready', explanation: found?.explanation?.slice(0, MESSAGE_MAX), next: found?.next?.slice(0, MESSAGE_MAX) });
    draw();
    await load();
  }

  // ---------- drawing ----------

  function row({ key, tone, title, what, why, next, at, repo, machine, place, fresh, press }) {
    const name = title || what;
    const facts = [repo && repoName(repo), machine, ago(at, nowSeconds())].filter(Boolean).join(' · ');
    return el('li', { class: 'bell-row', dataset: { key, tone, new: fresh ? 'true' : null } },
      el('div', { class: 'bell-words' },
        place ? el('a', { class: 'bell-name', href: place, text: name }) : el('span', { class: 'bell-name', text: name }),
        title ? el('p', { class: 'bell-what', text: what }) : null,
        why ? el('p', { class: 'bell-why', text: why }) : null,
        next ? el('p', { class: 'bell-what', text: next }) : null,
        el('p', { class: 'bell-facts', text: facts })),
      press || null);
  }

  function section(key, title, rows, foot) {
    return rows.length ? el('section', { dataset: { key } }, el('h3', { text: title }), el('ul', {}, rows), foot || null) : null;
  }

  function body() {
    const list = jobs();
    const titleOf = (id) => list.find((job) => job.id === id)?.title || null;
    const needs = attention.items();
    const checking = notices.filter((notice) => notice.state === 'checking');
    const local = notices.filter((notice) => notice.state !== 'checking');
    const noticeRow = (notice, what) => row({ key: `press:${notice.press}`, tone: notice.state === 'checking' ? 'work' : 'bad', title: titleOf(notice.job), what,
      why: notice.explanation, next: notice.next, at: notice.at, place: notice.job && `#job=${notice.job}`, fresh: !notice.read });
    return [
      el('h2', { dataset: { key: 'title' }, text: 'Notifications' }),
      section('needs', 'Needs you', needs.slice(0, NEEDS_SHOWN).map((item) => row({ ...item, key: `need:${item.key}`, tone: 'bad', title: item.title !== item.what ? item.title : null,
        why: null, next: null, place: placeOf(item), press: attention.quick(item) })),
      needs.length > NEEDS_SHOWN ? el('a', { class: 'bell-more', href: '#attention', text: `All ${needs.length}` }) : null),
      section('work', 'Agents at work', [
        ...checking.map((notice) => noticeRow(notice, `${notice.message} An agent is checking what happened.`)),
        ...atWork(list).map((one) => row({ ...one, tone: 'work' }))]),
      section('history', 'History', [
        ...local.map((notice) => noticeRow(notice, notice.message)),
        ...held.items.map((item) => row({ ...item, key: `seq:${item.seq}`, place: entryPlace(item, list), fresh: item.seq > newFrom }))],
      held.next !== null ? el('button', { type: 'button', class: 'button small bell-more', dataset: { key: 'older' }, disabled: loadingOlder, text: loadingOlder ? 'Reading…' : 'Show older', on: { click: () => void older() } }) : null),
      error ? el('p', { class: 'form-error', role: 'alert', dataset: { key: 'error' }, text: error }) : null,
      loaded && !error && !held.items.length && !notices.length ? el('p', { class: 'bell-none', dataset: { key: 'none' }, text: 'Nothing has happened yet.' }) : null,
    ].filter(Boolean);
  }

  function draw() {
    const count = newCount();
    const needs = attention.items().length;
    badge.textContent = count > 99 ? '99+' : count ? String(count) : '';
    button.dataset.needs = String(needs > 0);
    button.setAttribute('aria-label', ['Notifications', count && `${count} new`, needs && `${needs} need you`].filter(Boolean).join(', '));
    // Closed, it costs nothing to draw: it is drawn when it opens.
    if (isOpen()) morphChildren(panel, body());
  }

  function place() {
    const at = button.getBoundingClientRect();
    const size = panel.getBoundingClientRect();
    panel.style.left = `${Math.max(MARGIN, Math.min(at.left, window.innerWidth - size.width - MARGIN))}px`;
    panel.style.top = `${Math.max(MARGIN, Math.min(at.bottom + 6, window.innerHeight - size.height - MARGIN))}px`;
  }

  panel.addEventListener('toggle', (event) => {
    button.setAttribute('aria-expanded', String(event.newState === 'open'));
    if (event.newState !== 'open') return;
    newFrom = held.seen;
    draw();
    panel.scrollTop = 0;
    place();
    void markSeen().then(draw);
    void load().then(() => { if (isOpen()) place(); });
  });
  panel.addEventListener('click', (event) => {
    const link = event.target.closest?.('a[href]');
    if (!link) return;
    panel.hidePopover();
    if (link.getAttribute('href') === location.hash) onSamePlace();
  });

  return { load, draw, raise };
}
