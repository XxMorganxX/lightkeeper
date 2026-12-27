// A finished result as it is read before anything becomes of it (SPEC, Results and delivery): what the agent
// says it did, what
// it says is left, and every line it changed. It is all an agent's text and shown as text.
import { changeFacts, runsItself } from './accepting.js';
import { diffView } from './diff_view.js';
import { el } from './dom.js';
import { shortSha } from './format.js';
import { markdownView } from './markdown_view.js';

function totals(result) {
  const files = result.files || [];
  const sum = (key) => files.reduce((all, file) => all + (Number(file[key]) || 0), 0);
  return changeFacts({ files: files.length, added: sum('added'), removed: sum('removed'), sensitive: (result.sensitive_paths || []).length });
}

/** @param {object} stored `GET /v1/jobs/{id}/result`. @param {object} limits See diffView. */
export function resultView({ result, current }, limits) {
  const facts = totals(result);
  return el('div', { class: 'result-view' },
    current ? null : el('p', { class: 'notice', dataset: { tone: 'bad' }, text: 'This is an earlier result. The job has a newer commit.' }),
    el('section', {},
      el('h3', { text: 'What the agent says it did' }),
      result.summary ? markdownView(result.summary) : el('p', { class: 'notice', text: 'It left no summary.' }),
      result.remaining?.length ? [el('h4', { text: 'What it left undone' }), el('ul', { class: 'left-undone' }, result.remaining.map((text) => el('li', { text })))] : null),
    el('section', {},
      el('h3', { text: 'What it changed' }),
      el('p', { class: 'result-totals' }, `${facts.files}, ${facts.lines} lines. Commit `, el('code', { title: result.head_sha, text: shortSha(result.head_sha) }),
        result.base_branch ? [' on ', el('code', { text: result.base_branch }), ' at '] : ' on ', el('code', { title: result.base_sha, text: shortSha(result.base_sha) }), '.'),
      result.made_by_job ? el('p', { class: 'quiet' }, 'A session made this commit to put a refused merge right. ', el('a', { href: `#job=${result.made_by_job}`, text: 'Open the session' })) : null,
      el('details', { class: 'fold' }, el('summary', { text: 'Commit message' }), el('pre', { class: 'commit-message', text: result.message || '' })),
      facts.sensitive ? el('p', { class: 'result-warning', text: `${runsItself(facts.sensitive)} once the change is taken: on your machine or on GitHub. Read ${facts.sensitive === 1 ? 'it' : 'them'} first.` }) : null,
      result.diff_truncated ? el('p', { class: 'result-warning', text: 'The change was too long to keep whole, so part of it is not shown here. Accept it as a branch to read all of it in git.' }) : null,
      diffView(result, limits)));
}
