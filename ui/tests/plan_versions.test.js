import { test } from 'node:test';
import assert from 'node:assert/strict';
import { displayTitle } from '../web/lib/dashboard.js';
import { planView } from '../web/lib/plan_view.js';
import { impactFacts } from '../web/lib/impact_sections.js';
import { planBrief, manualCI } from '../web/lib/plan_versions.js';

const brief = (explanation) => { const { change, impact } = impactFacts(explanation); return { change, impact }; };

test('the two descriptions keep rationale, expected impact and failure impact distinct', () => {
  const order = '1. Edit renderer.js\n\n2. Run npm test\n';
  const view = planView({ summary: 'See when the connection drops.\n\nWhy together: Both use the same monitor.\n\nEvidence.',
    blocks: [{ explanation: 'The lamp changes colour.\n\nImpact: Operators notice outages sooner.',
      work_order: order, blast_radius: { level: 'narrow', why: 'A stale lamp may mislead.' },
      tickets: ['dev:ITEM-7'] }] });
  assert.deepEqual(planBrief(view), { lead: 'See when the connection drops.', why: 'Both use the same monitor.' });
  const block = view.blocks[0];
  assert.deepEqual(brief(block.explanation), { change: 'The lamp changes colour.', impact: 'Operators notice outages sooner.' });
  assert.equal(block.workOrder, order);
  assert.equal(block.tickets[0].handle, 'ITEM-7');
  assert.equal(block.blast.why, 'A stale lamp may mislead.');
});

test('existing reports keep unstructured explanations and do not invent a rationale', () => {
  const explanation = 'A service has no checks.\n\nThe next publish needs confirmation.';
  assert.deepEqual(brief(explanation), { change: explanation, impact: '' });
  assert.equal(planBrief({ summary: 'One change.\n\nOther notes.' }).why, '');
  assert.equal(planBrief({ summary: 'Ship the library.\n\nBoth runs prepare the SDK for release.\n\nChecks.' }).why,
    'Both runs prepare the SDK for release.');
  assert.equal(planBrief({ summary: 'Two changes.\r\n\r\n**Why together:** Same interface.' }).why, 'Same interface.');
  assert.equal(impactFacts('Change.\nImpact: New behavior.\nRequires confirmation.').impact, 'New behavior.\nRequires confirmation.');
});

test('a declared workflow path shows a manual CI warning in either view', () => {
  assert.equal(manualCI({ touches: ['.github/workflows/test.yml'] }), true);
  assert.equal(manualCI({ touches: ['src/check.js'] }), false);
});

test('a long research prompt uses the complete first sentence in the map', () => {
  const title = 'Review the library export and release checks';
  const job = { kind: 'research', repo: 'org/library', title: 'Research org/library: ' + title + '. Check related groups and keep unrelated changes separate. Flag manual steps.' };
  assert.equal(displayTitle(job), title);
});
