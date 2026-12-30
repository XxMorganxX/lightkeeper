// Beside a job's record: what each source says about its task, the work order, and the facts of the job.
import { api } from '../api.js';
import { el } from '../dom.js';
import { ago, clockTime, fullTime, nowSeconds, pullRequestNumber, shortCommit } from '../format.js';
import { safePullRequestUrl } from '../job_states.js';
import { markdownView } from '../markdown_view.js';
import { checkFound, premisePlaces, premiseState } from '../premise_words.js';
import { morphChildren, placeChildren } from '../reconcile.js';

/** @param {object} room The job page (lib/lantern.js). */
export function createOrder(room) {
  function more(label, ...value) {
    return [el('dt', { text: label }), el('dd', {}, ...value)];
  }

  function preflightHistory(job) {
    const current = room.view;
    const key = [job.preflight.digest, job.preflight.decision, job.preflight.acknowledged].join('-');
    if (current.historyKey !== key) {
      current.historyKey = key;
      current.history = null;
    }
    const load = async event => {
      if (!event.currentTarget.open || current.history || current.historyKey !== key) return;
      current.history = () => [el('p', { text: 'Loading checks…' })];
      render();
      try {
        const { records } = await api.preflight(job.id);
        if (room.view !== current || current.historyKey !== key) return;
        current.history = () => records.slice().reverse().map(({ actor, recorded_at, summary, evidence }) =>
          el('section', {},
            el('strong', { text: [checkFound(summary.decision).text, actor, fullTime(recorded_at)].join(' · ') }),
            el('p', { text: summary.reason }),
            evidence && el('details', {}, el('summary', { text: 'What the check answered' }),
              el('pre', { text: JSON.stringify(evidence, null, 2) }))));
      } catch (err) {
        if (room.view !== current || current.historyKey !== key) return;
        current.history = () => [el('p', { text: room.handleError(err) })];
      }
      render();
    };
    return el('details', { class: 'more', dataset: { key }, on: { toggle: load } },
      el('summary', { text: 'Every check' }), current.history?.() || []);
  }

  /** The context, the work order, the pull request once there is one, and the quieter facts folded away. */
  function render() {
    const { order } = room.view.parts;
    const job = room.view.job;
    if (!job) {
      placeChildren(order, []);
      return;
    }
    const now = nowSeconds();
    // What each source says about the job's task comes first; the page that owns this pane
    // knows the sources, so it supplies those blocks.
    const nodes = [...room.contextFor(job), el('h3', { text: 'Work order' }), markdownView(job.prompt || '', { exact: true })];
    const review = job.preflight;
    if (review?.decision) {
      const { text, bad } = checkFound(review.decision);
      nodes.unshift(el('h3', { text: 'The check before the run' }),
        el('p', { class: bad || review.held ? 'note' : null }, el('strong', { text }), review.checked_sha ? ` at ${shortCommit(review.checked_sha)}` : ''),
        el('p', { text: review.reason }),
        preflightHistory(job));
    }
    const places = premisePlaces(job);
    if (places.length) {
      const state = premiseState(job);
      nodes.push(el('h3', { text: 'Where the problem was seen' }),
        ...(state ? [el('p', { class: 'note', text: state })] : []),
        el('ul', {}, ...places.map(({ where, shows }) => el('li', {}, el('code', { text: where }), ` ${shows}`))));
    }
    const pr = safePullRequestUrl(job.pr_url);
    if (pr) {
      nodes.push(el('h3', { text: 'Pull request' }), el('p', { class: 'order-line' },
        el('a', { href: pr, target: '_blank', rel: 'noopener noreferrer', text: pullRequestNumber(pr) }),
        job.head_sha ? el('code', { title: job.head_sha, text: shortCommit(job.head_sha) }) : null));
    } else if (job.pr_url) {
      nodes.push(el('h3', { text: 'Pull request' }), el('p', { text: `${job.pr_url} (not a github.com link, so not linked)` }));
    }
    if (job.feedback) nodes.push(el('h3', { text: 'Feedback' }), markdownView(job.feedback));
    if (job.note) nodes.push(el('h3', { text: 'Note' }), el('p', { class: 'note', text: job.note }));
    const rows = [
      more('Job', el('code', { text: job.id })),
      more('Repo', el('code', { text: job.repo })),
      more('Base', job.base_branch ? el('code', { text: job.base_branch }) : 'the repo default'),
      more('Attempt', String(job.attempt)),
    ];
    if (job.branch) rows.push(more('Branch', el('code', { text: job.branch })));
    if (job.head_sha) rows.push(more('Commit', el('code', { text: job.head_sha })));
    const learned = /^learnings:(LN-[0-9]+)$/.exec(job.task_ref || '');
    if (learned) rows.push(more('Made from', el('a', { href: '#learnings', text: `learning ${learned[1]}` })));
    else if (job.task_ref) rows.push(more('Task', job.task_ref));
    rows.push(more('Added', el('time', { title: fullTime(job.created_at), text: `${ago(job.created_at, now)}${job.source ? ` by ${job.source}` : ''}` })));
    if (job.released_at) rows.push(more('Released', el('time', { title: fullTime(job.released_at), text: ago(job.released_at, now) })));
    rows.push(more('Updated', el('time', { title: fullTime(job.updated_at), text: ago(job.updated_at, now) })));
    if (job.lease_until && (job.status === 'claimed' || job.status === 'running')) {
      rows.push(more('Lease', job.lease_until > now ? `until ${clockTime(job.lease_until)}` : `ran out ${ago(job.lease_until, now)}`));
    }
    nodes.push(el('details', { class: 'more' }, el('summary', { text: 'More' }), el('dl', {}, rows.flat())));
    // Patched in place: an opened "More", a selection and a reader's place survive a tick.
    morphChildren(order, nodes);
  }

  return { render };
}
