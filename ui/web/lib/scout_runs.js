// What a scout run looked at, what it proposed or was refused, and its transcript.
// The text comes from files and models, so it goes through el() as text.
import { el } from './dom.js';
import { nowSeconds } from './format.js';
import { parseTranscript } from './transcript.js';
import { tags } from './tags.js';
import { costWords, runWords, triggerWords } from './scout_words.js';

const TOOL_WORDS_MAX = 240;

/**
 * @param {object} options
 * @param {(runId: string, n: number) => Promise<string>} options.read One session's transcript.
 * @param {(key: string) => string} options.intentionName
 * @param {() => void} options.redraw
 */
export function createScoutRuns({ read, intentionName, redraw }) {
  const transcripts = new Map();

  async function toggle(run, session) {
    const key = `${run.id}:${session.n}`;
    if (transcripts.has(key)) transcripts.delete(key);
    else {
      transcripts.set(key, { state: 'loading' });
      redraw();
      try {
        transcripts.set(key, { state: 'ok', turns: parseTranscript(await read(run.id, session.n)).turns });
      } catch (err) {
        transcripts.set(key, { state: 'error', message: err.plain || String(err) });
      }
    }
    redraw();
  }

  function blockView(block) {
    if (block.type === 'text') return el('p', { class: 'turn-text', text: block.text });
    // What a tool gave back is mostly whole files; the call above it says which.
    const words = block.type === 'tool_use' ? `${block.name} ${JSON.stringify(block.input)}` : `${block.isError ? 'Refused or failed: ' : 'Got '}${block.content}`;
    return el('p', { class: 'label' }, el('code', { text: words.length > TOOL_WORDS_MAX ? `${words.slice(0, TOOL_WORDS_MAX)}…` : words }));
  }

  function turnView(turn) {
    return el('div', { class: 'turn', dataset: { role: turn.role } }, el('p', { class: 'turn-role', text: turn.role === 'user' ? 'Lightkeeper' : 'Scout' }),
      turn.blocks.map(blockView));
  }

  function sessionView(run, session) {
    const known = transcripts.get(`${run.id}:${session.n}`);
    const scout = session.role === 'scout';
    const found = session.findings || [];
    const came = scout ? ` ${intentionName(session.intention)} look, ${found.length ? `${found.length} found.` : 'nothing found.'} `
      : ` ${session.accepted.length ? `Proposed ${session.accepted.join(', ')}.` : 'Proposed nothing.'} `;
    return el('li', { class: 'scout-session', dataset: { key: `session:${run.id}:${session.n}` } },
      el('p', {}, el('strong', { text: session.project }), came, session.summary || session.note || ''),
      scout && found.length ? el('ul', { class: 'scout-findings' }, found.map((entry) => el('li', { text: entry.finding }))) : null,
      session.refused.map((entry) => el('p', { class: 'label', text: `Refused "${entry.title}": ${entry.reason}.` })),
      session.transcript_bytes ? el('button', { type: 'button', class: 'button small', text: known ? 'Hide transcript' : 'Transcript', on: { click: () => toggle(run, session) } }) : null,
      known ? el('div', { class: 'scout-transcript' }, known.state === 'ok' ? known.turns.map(turnView) : el('p', { class: 'label', text: known.message || 'Reading the transcript…' })) : null);
  }

  /** The body of an opened run. */
  function detail(run) {
    const considered = run.survey || [];
    const worked = considered.filter((project) => !project.chosen && project.commits);
    return el('div', { class: 'scout-task-body scout-run' },
      el('p', { class: 'label' }, [runWords(run, nowSeconds()).text, run.agent_name, run.machine].filter(Boolean).join(' · '),
        tags([triggerWords(run.trigger), { text: costWords(run), kind: 'quiet' }])),
      run.sessions.length ? el('ul', {}, run.sessions.map((session) => sessionView(run, session))) : el('p', { class: 'label', text: run.note || 'No session yet.' }),
      considered.length > 1 ? el('table', { class: 'ledger' },
        el('thead', {}, el('tr', {}, ['Project', 'Days worked', 'Commits', 'Picked'].map((text) => el('th', { scope: 'col', text })))),
        el('tbody', {}, [...considered.filter((project) => project.chosen), ...worked].map((project) => el('tr', {},
          el('td', { text: project.name }), el('td', { text: String(project.active_days) }), el('td', { text: String(project.commits) }), el('td', { text: project.chosen ? 'Yes' : `No: ${project.reason}` }))))) : null);
  }

  return { detail };
}
