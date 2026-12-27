// Triage (SPEC, Triage): its chip on Today, its setting on the Sources page, and the presses on it.
import { reportFailure } from '../core/connection.js';
import { parts, state } from '../core/state.js';
import { toast } from '../core/toast.js';
import { renderToday } from '../pages/today.js';
import { api } from '../lib/api.js';
import { byId, el } from '../lib/dom.js';
import { nowSeconds } from '../lib/format.js';
import { morphChildren } from '../lib/reconcile.js';
import { triageModes, triageView } from '../lib/triage_words.js';
import { visibleText } from '../lib/visible_text.js';

const TRIAGE_ARMED_SECONDS = 8;

export async function loadTriage() {
  try {
    state.triage = await api.triageMode();
  } catch (err) {
    // An older service has no triage: the line is left out, nothing else changes.
    state.triage = null;
    reportFailure(err);
  }
  drawTriage();
}

/**
 * Sets triage's mode. Letting it start work takes two presses: the first arms, the second asks. Every
 * press is the owner's act, recorded in the trace as the UI's approver.
 */
async function setTriage({ mode, twice }) {
  if (state.settingTriage) return;
  if (twice && !state.triageArmed) {
    state.triageArmed = true;
    window.setTimeout(() => {
      if (state.triageArmed) {
        state.triageArmed = false;
        drawTriage();
      }
    }, TRIAGE_ARMED_SECONDS * 1000);
    drawTriage();
    return;
  }
  state.triageArmed = false;
  state.settingTriage = true;
  drawTriage();
  try {
    state.triage = await api.setTriageMode(mode);
    toast({ off: 'Triage is off.', shadow: 'Triage suggests only.', act: 'Triage now starts work on its own.' }[mode]);
  } catch (err) {
    reportFailure(err);
    toast(err.plain || String(err));
  }
  state.settingTriage = false;
  await loadTriage();
}

function drawTriage() {
  renderToday();
  parts.connections?.draw();
}

function triageNodes(said) {
  return [el('span', { class: 'triage-text', text: visibleText(said.text) }),
    // Keyed by what it does: a button that is reused keeps the press it was made with.
    ...said.buttons.map((button) => el('button', { type: 'button', class: 'button', dataset: { key: `triage:${button.mode}`, armed: button.twice && state.triageArmed ? 'true' : undefined },
      text: button.label, disabled: state.settingTriage, on: { click: () => setTriage(button) } })),
    said.note ? el('span', { class: 'armed-note', role: 'status', text: said.note }) : null].filter(Boolean);
}

const triageSaid = (now) => triageView(state.triage, { armed: state.triageArmed, armedSeconds: TRIAGE_ARMED_SECONDS, now });

/** The chip beside Today's title. There is none while triage is off or its mode is not known. */
export function renderTriageLine(now) {
  const said = triageSaid(now);
  const shown = Boolean(said?.chip);
  byId('triage-chip').hidden = byId('triage-line').hidden = !shown;
  if (!shown) return;
  byId('triage-chip-text').textContent = said.chip;
  byId('triage-chip').dataset.mode = state.triage.mode === 'act' && !state.triage.misses?.paused ? 'act' : 'shadow';
  morphChildren(byId('triage-line'), triageNodes(said));
}

/** The same words and presses on the Sources page, where triage is turned on, with what each mode means. */
export function triageSetting() {
  const said = triageSaid(nowSeconds());
  if (!said) return [el('p', { class: 'label', text: 'Its mode could not be read.' })];
  const mode = state.triage.mode;
  return [el('div', { class: 'triage-setting', dataset: { key: 'setting' } }, triageNodes(said)),
    el('dl', { class: 'triage-modes', dataset: { key: 'modes' } }, triageModes(state.triage).map((one) => el('div', { dataset: { on: String(one.mode === mode) } },
      el('dt', {}, one.name, one.mode === mode ? el('span', { class: 'tag', text: 'Now' }) : null), one.lines.map((line) => el('dd', { text: line })))))];
}

/** The chip closes when something else is pressed, and a press that was armed in it is let go. */
export function setUpTriageChip() {
  const chip = byId('triage-chip');
  document.addEventListener('click', event => { if (!chip.contains(event.target)) chip.open = false; });
  chip.addEventListener('toggle', () => {
    if (!chip.open && state.triageArmed) { state.triageArmed = false; renderToday(true); }
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && chip.open) {
      chip.open = false;
      byId('triage-chip-text').focus();
    }
  });
}
