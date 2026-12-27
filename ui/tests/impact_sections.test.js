import { test } from 'node:test';
import assert from 'node:assert/strict';
import { planView } from '../web/lib/plan_view.js';
import { impactFacts, impactSections, impactTexts, MAX_SECTIONS, MIN_SECTIONS } from '../web/lib/impact_sections.js';

const blockOf = (fields) => planView({ blocks: [{ explanation: '', tickets: ['dev:ITEM-7'], ...fields }] }).blocks[0];
const labelled = 'The lamp changes colour.\nToday: The lamp stays lit\nAfter: The lamp goes dark\n**Who notices:** Operators\n\nImpact: Outages are seen sooner.';

test('labelled lines are read out of the explanation and leave the change sentence clean', () => {
  assert.deepEqual(impactFacts(labelled), { change: 'The lamp changes colour.', impact: 'Outages are seen sooner.',
    today: 'The lamp stays lit', after: 'The lamp goes dark', audience: 'Operators' });
});

test('an explanation without labels keeps its text whole', () => {
  const explanation = 'A service has no checks.\n\nThe next publish needs confirmation.';
  assert.deepEqual(impactFacts(explanation), { change: explanation, impact: '', today: '', after: '', audience: '' });
});

test('a full report gets five sections, the diagram first', () => {
  const sections = impactSections(blockOf({ explanation: labelled, tickets: ['dev:ITEM-7', 'dev:ITEM-8'],
    done_when: ['The lamp is dark when the endpoint is down'], blast_radius: { level: 'narrow', why: 'Only the panel.' } }));
  assert.deepEqual(sections.map((section) => section.kind), ['shift', 'audience', 'reach', 'tasks', 'checks']);
  assert.equal(sections[0].today, 'The lamp stays lit');
  assert.equal(sections[2].level, 'narrow');
  assert.equal(sections[2].text, 'Only the panel.');
  assert.equal(sections[3].count, 2);
  assert.equal(sections[3].label, 'Two tasks, one change');
  assert.equal(sections[4].label, 'One check before it is done');
});

test('an old report still gets three sections and says what it does not know', () => {
  const sections = impactSections(blockOf({ explanation: 'One change.' }));
  assert.deepEqual(sections.map((section) => section.kind), ['reach', 'tasks', 'checks']);
  assert.equal(sections[0].level, 'unknown');
  assert.equal(sections[0].label, 'Reach not stated');
  assert.equal(sections[2].count, 0);
  assert.equal(sections[2].label, 'No checks stated');
});

test('half a diagram is not drawn', () => {
  const sections = impactSections(blockOf({ explanation: 'Change.\nToday: Slow' }));
  assert.equal(sections.some((section) => section.kind === 'shift'), false);
});

test('every run has between three and five sections', () => {
  for (const explanation of ['', 'x', labelled]) {
    const count = impactSections(blockOf({ explanation })).length;
    assert.ok(count >= MIN_SECTIONS && count <= MAX_SECTIONS, String(count));
  }
});

test('at most three texts follow, and an empty one is left out', () => {
  const full = impactTexts(blockOf({ explanation: labelled, risk: 'A stale lamp may mislead.' }));
  assert.deepEqual(full, [{ name: 'What changes', text: 'The lamp changes colour.' },
    { name: 'Impact', text: 'Outages are seen sooner.' }, { name: 'What could go wrong', text: 'A stale lamp may mislead.' }]);
  assert.deepEqual(impactTexts(blockOf({ explanation: 'One change.' })), [{ name: 'What changes', text: 'One change.' }]);
});
