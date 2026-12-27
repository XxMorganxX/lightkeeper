// What a job's sessions said, one transcript for each attempt and round.
import { api } from '../api.js';
import { append, clear, el } from '../dom.js';
import { roundWords } from '../job_words.js';
import { markdownView } from '../markdown_view.js';
import { parseTranscript } from '../transcript.js';
import { prettyJson } from './trace.js';

function toolPreview(block, limit) {
  const input = block.input && typeof block.input === 'object' ? block.input : {};
  const hint = input.command || input.file_path || input.path || input.pattern || input.description || '';
  const text = String(hint).replace(/\s+/g, ' ').trim();
  return text.length > limit ? `${text.slice(0, limit)}…` : text;
}

function firstLine(text, limit) {
  const line = String(text).split('\n').find((l) => l.trim() !== '') || '';
  return line.length > limit ? `${line.slice(0, limit)}…` : line;
}

/** @param {object} room The job page (lib/lantern.js). */
export function createTranscripts(room) {
  async function load() {
    const current = room.view;
    try {
      const list = await api.transcripts(current.jobId);
      if (room.view !== current) return;
      current.transcripts = list.slice().sort((a, b) => a.attempt - b.attempt || a.round - b.round);
      current.transcriptError = null;
    } catch (err) {
      if (room.view !== current) return;
      current.transcriptError = room.handleError(err);
    }
    if (current.tab === 'transcript') room.renderPanel();
  }

  async function loadTranscriptText(key, attempt, round) {
    const current = room.view;
    try {
      const text = await api.transcript(current.jobId, attempt, round);
      if (room.view !== current) return;
      current.transcriptText.set(key, { text });
    } catch (err) {
      if (room.view !== current) return;
      current.transcriptText.set(key, { error: room.handleError(err) });
    }
    if (current.tab === 'transcript') room.renderPanel();
  }

  function transcriptKey(t) {
    return `${t.attempt}-${t.round}`;
  }

  function renderBlock(block) {
    if (block.type === 'text') return el('div', { class: 'turn-text' }, markdownView(block.text));
    if (block.type === 'tool_use') {
      return el('details', { class: 'tool' },
        el('summary', {}, el('strong', { text: block.name || 'tool' }), toolPreview(block, room.previewChars)),
        el('pre', { text: prettyJson(block.input) }));
    }
    return el('details', { class: 'tool tool-answer', dataset: { error: String(block.isError) } },
      el('summary', {}, el('strong', { text: block.isError ? 'Tool error' : 'Result' }), firstLine(block.content, room.previewChars)),
      el('pre', { text: block.content }));
  }

  function render() {
    const { panel } = room.view.parts;
    clear(panel);
    if (room.view.transcriptError) {
      append(panel, el('p', { class: 'notice', dataset: { tone: 'bad' }, text: room.view.transcriptError }));
      return;
    }
    if (room.view.transcripts === null) {
      append(panel, el('p', { class: 'notice', text: 'Reading the transcripts…' }));
      return;
    }
    if (!room.view.transcripts.length) {
      append(panel, el('p', { class: 'notice', text: 'No transcript yet. One arrives when a round ends.' }));
      return;
    }
    const latest = room.view.transcripts[room.view.transcripts.length - 1];
    const manyAttempts = new Set(room.view.transcripts.map((t) => t.attempt)).size > 1;
    const chosen = room.view.transcripts.find((t) => transcriptKey(t) === room.view.chosenTranscript) || latest;
    const key = transcriptKey(chosen);
    // One transcript needs no choosing: it is named, not offered as a lone button.
    if (room.view.transcripts.length === 1) append(panel, el('p', { class: 'transcript-picker label', text: roundWords(latest.round, latest.attempt, { withAttempt: latest.attempt > 1 }) }));
    else append(panel, el('div', { class: 'transcript-picker', role: 'group', 'aria-label': 'Attempt and round' },
      room.view.transcripts.map((t) => el('button', {
        type: 'button',
        class: 'button small',
        'aria-pressed': String(transcriptKey(t) === key),
        text: roundWords(t.round, t.attempt, { withAttempt: manyAttempts }),
        on: { click: () => { room.view.chosenTranscript = transcriptKey(t); room.renderPanel(); } },
      }))));
    const loaded = room.view.transcriptText.get(key);
    if (!loaded) {
      append(panel, el('p', { class: 'notice', text: 'Reading the transcript…' }));
      loadTranscriptText(key, chosen.attempt, chosen.round);
      return;
    }
    if (loaded.error) {
      append(panel, el('p', { class: 'notice', dataset: { tone: 'bad' }, text: loaded.error }));
      return;
    }
    const { turns, skippedLines } = parseTranscript(loaded.text);
    if (skippedLines) append(panel, el('p', { class: 'notice', text: skippedLines === 1 ? 'One line could not be read and is not shown.' : `${skippedLines} lines could not be read and are not shown.` }));
    if (!turns.length) append(panel, el('p', { class: 'notice', text: 'This transcript has no conversation to show.' }));
    append(panel, el('div', { class: 'conversation' }, turns.map((turn) => el('section', { class: 'turn', dataset: { role: turn.role } },
      el('span', { class: 'turn-role', text: turn.role === 'assistant' ? 'Claude' : 'User' }),
      turn.blocks.map(renderBlock)))));
  }

  return { load, render };
}
