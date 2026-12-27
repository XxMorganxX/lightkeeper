// How a fix and the jobs it holds show (SPEC, Results and delivery): which pull requests a session has, which
// session has a job's pull request, and what a finished one left for the owner.
import { el } from './dom.js';
import { visibleText } from './visible_text.js';
import { pullRequestNumber } from './format.js';

export const isFix = (job) => Boolean(job) && job.kind === 'fix';

/** @returns {{heading: string, text?: string, jobId?: string, items?: object[]} | null} */
export function fixFacts(job, jobs) {
  if (isFix(job)) {
    return { heading: 'Pull requests in this session', items: (job.targets || []).map((target) => {
      const now = jobs.find((one) => one.id === target.job);
      const after = job.status === 'handled' && ['in_review', 'pr_open'].includes(now?.status) && now.note ? now.note : '';
      return { jobId: target.job, title: target.title, number: pullRequestNumber(target.pr_url), repo: target.repo, reason: target.reason, after };
    }) };
  }
  if (job?.fix_job) return { heading: 'Being fixed', text: 'It could not merge, so a session is working on it. What it makes comes back here for you to read.', jobId: job.fix_job };
  if (['in_review', 'pr_open'].includes(job?.status) && job.note) return { heading: 'What happened last', text: job.note };
  return null;
}

export function fixSays(job, jobs) {
  const facts = fixFacts(job, jobs);
  if (!facts) return null;
  return el('section', { class: 'says', dataset: { key: 'fix' } },
    el('h3', {}, facts.heading),
    facts.text ? el('p', { text: visibleText(facts.text) }) : null,
    facts.jobId ? el('p', {}, el('a', { href: `#job=${facts.jobId}`, text: 'Open the session' })) : null,
    facts.items ? el('ul', { class: 'latest' }, facts.items.map((item) => el('li', {},
      el('span', { class: 'ev-what' }, el('a', { href: `#job=${item.jobId}` }, el('b', { text: visibleText(item.title) })),
        ` ${item.repo} ${item.number}`,
        el('p', { class: 'quiet', text: visibleText(item.after || item.reason) }))))) : null);
}
