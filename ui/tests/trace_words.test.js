import { test } from 'node:test';
import assert from 'node:assert/strict';
import { describeEvent, storyEvents, foldRepeats } from '../web/lib/trace_words.js';

function event(kind, fields = {}) {
  return { seq: 1, ts: 1800000000, job_id: 'jb_0123456789ab', kind, actor: 'worker-buildbox', actor_role: 'worker', machine: 'buildbox', attempt: 1, round: 0, summary: '', detail: {}, ...fields };
}

test('a job being added names who added it', () => {
  const words = describeEvent(event('job.enqueued', { actor: 'cli-sender', machine: null }));
  assert.equal(words.label, 'Added');
  assert.equal(words.detail, 'by cli-sender');
  assert.equal(words.story, true);
});

test('a claim names the machine', () => {
  assert.deepEqual(
    { label: describeEvent(event('job.claimed')).label, detail: describeEvent(event('job.claimed')).detail },
    { label: 'Claimed', detail: 'by buildbox' },
  );
});

test('a worktree says the base branch and a short commit', () => {
  const words = describeEvent(event('worker.worktree_created', { detail: { base_branch: 'main', base_sha: 'a1b2c3d4a1b2c3d4a1b2c3d4a1b2c3d4a1b2c3d4' } }));
  assert.equal(words.label, 'Worktree ready');
  assert.equal(words.detail, 'main at a1b2c3d');
});

test('a refused shell command shows the command as code and is marked bad', () => {
  const words = describeEvent(event('tool.denied', { detail: { tool_name: 'Bash', input: 'git push origin HEAD', source: 'hook' } }));
  assert.equal(words.label, 'Refused');
  assert.equal(words.code, 'git push origin HEAD');
  assert.equal(words.detail, 'by the hook');
  assert.equal(words.tone, 'bad');
});

test('a refused file tool shows the tool and the path with the home folder shortened', () => {
  const words = describeEvent(event('tool.denied', { detail: { tool_name: 'Read', input: '/Users/someone/.zshrc', source: 'result' } }));
  assert.equal(words.code, 'Read ~/.zshrc');
  assert.equal(words.detail, 'by a permission rule');
});

test('a very long refused command is cut', () => {
  const words = describeEvent(event('tool.denied', { detail: { tool_name: 'Bash', input: 'x'.repeat(500), source: 'hook' } }));
  assert.ok(words.code.length <= 81, String(words.code.length));
  assert.ok(words.code.endsWith('…'));
});

test('a result that is ready says how much it changed and waits on a person', () => {
  const words = describeEvent(event('run.ready', { detail: { head_sha: 'abcdef0123456789', change: { files: 2, added: 5, removed: 1 } } }));
  assert.deepEqual([words.label, words.detail, words.tone], ['Result ready', '2 files, +5 −1', 'wait']);
});

test('what became of a result is told step by step, with the commit and the machine it waits for', () => {
  const line = (kind, detail, fields) => { const words = describeEvent(event(kind, { detail, ...fields })); return [words.label, words.detail, words.tone]; };
  const head_sha = 'abcdef0123456789';
  assert.deepEqual(line('job.accepted', { head_sha, how: 'branch', machine: 'buildbox', machine_online: false }, { actor: 'you' }),
    ['Accepted as a branch', 'by you at abcdef0 waits for buildbox, which is off', 'good']);
  assert.deepEqual(line('job.delivered', { head_sha, how: 'branch', branch: 'lightkeeper/x-1' }), ['Branch made', 'lightkeeper/x-1', 'good']);
  assert.deepEqual(line('job.delivered', { head_sha, how: 'pull_request', pr_url: 'https://github.com/o/r/pull/12' }), ['On GitHub', '#12 at abcdef0', 'good']);
  assert.deepEqual(line('job.delivery_failed', { reason: 'gh: not signed in' }), ['Not delivered', 'gh: not signed in', 'bad']);
});

test('a send-back carries the note as a quote', () => {
  const words = describeEvent(event('job.sent_back', { actor: 'ui-approver', detail: { note: 'Find the race.' } }));
  assert.equal(words.label, 'Sent back');
  assert.equal(words.quote, 'Find the race.');
});

test('the end of a turn shows the first line of what the agent said', () => {
  const words = describeEvent(event('session.Stop', { summary: 'Added the line.\n\nMore detail here.' }));
  assert.equal(words.label, 'Turn ended');
  assert.equal(words.detail, 'Added the line.');
});

test('a merge is marked good and a failed run bad, with its note', () => {
  assert.equal(describeEvent(event('job.merged', { detail: { head_sha: '603fdbb24d46e7a0' } })).tone, 'good');
  const failed = describeEvent(event('run.failed', { detail: { note: 'the clone holds info/attributes' } }));
  assert.equal(failed.tone, 'bad');
  assert.equal(failed.detail, 'the clone holds info/attributes');
});

test('bookkeeping events are not part of the story', () => {
  for (const kind of ['run.started', 'session.SessionEnd', 'worker.pr_created', 'worker.transcript_uploaded', 'transcript.stored', 'worker.cleaned_up', 'job.pr_closed', 'worker.pr_commented']) {
    assert.equal(describeEvent(event(kind)).story, false, kind);
  }
});

test('a session start that is only the resume of a session is not repeated in the story', () => {
  assert.equal(describeEvent(event('session.SessionStart', { detail: { source: 'startup' } })).story, true);
  assert.equal(describeEvent(event('session.SessionStart', { detail: { source: 'resume' } })).story, false);
});

test('a refused access attempt is part of the story and marked bad', () => {
  const words = describeEvent(event('access.refused', { detail: { reason: 'workers may not append job.merged events' } }));
  assert.equal(words.story, true);
  assert.equal(words.tone, 'bad');
  assert.equal(words.detail, 'workers may not append job.merged events');
});

test('an event kind the page does not know is shown under its own name, never folded away', () => {
  const words = describeEvent(event('worker.something_new', { summary: 'Did a new thing' }));
  assert.equal(words.label, 'worker.something_new');
  assert.equal(words.detail, 'Did a new thing');
  assert.equal(words.story, true);
});

test('events with missing or odd fields never throw', () => {
  for (const kind of ['job.enqueued', 'tool.denied', 'run.ready', 'worker.worktree_created', 'job.sent_back', 'session.Stop']) {
    assert.doesNotThrow(() => describeEvent({ kind, detail: null }));
    assert.doesNotThrow(() => describeEvent({ kind, detail: 'text', summary: 5 }));
  }
  assert.doesNotThrow(() => describeEvent(null));
});

test('storyEvents keeps only story events, in the order given', () => {
  const events = [event('job.claimed', { seq: 1 }), event('run.started', { seq: 2 }), event('session.SessionStart', { seq: 3, detail: { source: 'startup' } })];
  assert.deepEqual(storyEvents(events).map((e) => e.seq), [1, 3]);
});

function seqsOf(entry) {
  return entry.run ? entry.run.map((e) => e.seq) : entry.event.seq;
}

test('foldRepeats folds three or more identical bookkeeping events in a row', () => {
  const notice = (seq) => event('session.Notification', { seq, summary: 'Still working' });
  const events = [event('job.claimed', { seq: 9 }), notice(8), notice(7), notice(6), notice(5), event('job.enqueued', { seq: 1 })];
  assert.deepEqual(foldRepeats(events).map(seqsOf), [9, [8, 7, 6, 5], 1]);
});

test('foldRepeats leaves two in a row as they are', () => {
  const notice = (seq) => event('session.Notification', { seq, summary: 'Still working' });
  assert.deepEqual(foldRepeats([notice(2), notice(1)]).map(seqsOf), [2, 1]);
});

test('foldRepeats never folds story events, even identical ones', () => {
  const refused = (seq) => event('tool.denied', { seq, detail: { tool_name: 'Bash', input: 'curl example.com', source: 'hook' } });
  assert.deepEqual(foldRepeats([refused(3), refused(2), refused(1)]).map(seqsOf), [3, 2, 1]);
});

test('foldRepeats keeps bookkeeping that reads differently apart', () => {
  const notice = (seq, summary) => event('session.Notification', { seq, summary });
  const events = [notice(4, 'Still working'), notice(3, 'Still working'), notice(2, 'Waiting for input'), notice(1, 'Still working')];
  assert.deepEqual(foldRepeats(events).map(seqsOf), [4, 3, 2, 1]);
});

test('foldRepeats drops nothing and keeps the order', () => {
  const notice = (seq) => event('session.Notification', { seq, summary: 'Still working' });
  const events = [notice(7), notice(6), notice(5), event('job.claimed', { seq: 4 }), notice(3), notice(2), notice(1)];
  const seqs = foldRepeats(events).flatMap((entry) => (entry.run ? entry.run : [entry.event])).map((e) => e.seq);
  assert.deepEqual(seqs, [7, 6, 5, 4, 3, 2, 1]);
});

test('an_approval_names_the_task_and_whose_key_it_was', () => {
  const words = describeEvent(event('task_sources.approved', { actor: 'ui-approver', detail: { task_ref: 'task-tracker:ITEM-8' } }));
  assert.equal(words.label, 'Task approved');
  assert.equal(words.detail, 'task-tracker:ITEM-8 by ui-approver');
});

test('a_triage_decision_says_what_it_decided_and_quotes_why', () => {
  const decided = (decision, extra = {}) => describeEvent(event('triage.decided', { actor: 'buildbox-triage', actor_role: 'triager', machine: null, detail: { decision, reason: 'A small fix the owner asked for.', confidence: 0.9, size: 'small', ...extra } }));
  assert.deepEqual([decided('run').label, decided('would_run').label, decided('capped').label, decided('ask').label],
    ['Triage: run it', 'Triage: would run it', 'Triage: at its limit', 'Triage: left for you']);
  assert.equal(decided('ask').quote, 'A small fix the owner asked for.');
  assert.equal(decided('ask').tone, 'wait');
  assert.equal(decided('run').detail, 'small, 0.9 sure');
  assert.equal(decided('ask', { note: 'Held for you: the classifier sized it large.' }).detail, 'Held for you: the classifier sized it large.');
  assert.equal(decided('run').story, true);
});

test('a_declined_run_says_research_kept_the_tasks_separate_with_the_reason', () => {
  const words = describeEvent(event('run.declined', { detail: { reason: 'They touch different parts.' } }));
  assert.equal(words.label, 'Kept separate');
  assert.equal(words.detail, 'They touch different parts.');
  assert.equal(words.story, true);
});

test('a_proposal_says_what_the_proposer_suggested_and_what_happened', () => {
  const added = describeEvent(event('research.proposed', { job_id: null, detail: { repo: 'acme/web', ticket_refs: ['task-tracker:ITEM-1', 'task-tracker:ITEM-2'], reason: 'Both fix login.', outcome: 'added', job_id: 'jb_000000000001' } }));
  assert.equal(added.label, 'Set proposed');
  assert.match(added.detail, /2 tasks/);
  assert.match(added.detail, /researching/);
  const skipped = describeEvent(event('research.proposed', { job_id: null, detail: { repo: 'acme/web', ticket_refs: ['a', 'b', 'c'], reason: 'x', outcome: 'skipped', skip_reason: 'already_evaluated' } }));
  assert.match(skipped.detail, /3 tasks/);
  assert.match(skipped.detail, /already looked at/);
});

test('other_settings_are_told_by_the_names_of_the_keys', () => {
  const loaded = describeEvent(event('settings.loaded', { job_id: null, detail: { digest: 'a', keys: ['models.coding', 'isolation.deny_read'] } }));
  assert.equal(loaded.detail, 'models.coding, isolation.deny_read');
  const applied = describeEvent(event('worker.settings_applied', { job_id: null, detail: { keys: ['models.coding'], own_keys: ['isolation.deny_read'] } }));
  assert.equal(applied.detail, 'models.coding, isolation.deny_read');
  assert.equal(describeEvent(event('settings.loaded', { job_id: null, detail: { keys: [] } })).detail, 'none is set');
  assert.equal(describeEvent(event('settings.refused', { job_id: null, detail: { problems: 2 } })).tone, 'bad');
});

test('a retry that happens by itself, a stopped graph run and a task check are said in words', () => {
  const say = (kind, detail = {}) => describeEvent({ kind, detail, summary: kind });
  assert.equal(say('run.failed', { retry_scheduled: true, note: 'The network dropped' }).label, 'Attempt failed · Retry scheduled');
  assert.equal(say('job.requeued', { automatic: true }).label, 'Automatic retry');
  assert.equal(say('graph.settled', { outcome: 'partial' }).label, 'Partial work');
  assert.equal(say('graph.settled', { outcome: 'parked' }).label, 'Run blocked');
  assert.equal(say('task.checked').label, 'Checked against the code');
  assert.equal(say('task.check_failed').label, 'Check against the code failed');
  assert.equal(say('task.closed_already_done', { task_ref: 'tracker:ITEM-1' }).label, 'Closed as already done');
});

test('a look back over a failed run says how many learnings it proposed, or why it did not look', () => {
  assert.equal(describeEvent(event('worker.looked_back', { detail: { proposed: 2 } })).detail, '2 learnings proposed');
  assert.equal(describeEvent(event('worker.looked_back', { detail: { proposed: 0, skipped: 'It ran out of time.' } })).detail, 'It ran out of time.');
});
