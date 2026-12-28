// What the fake service of dev_preview.js answers about Task Lake (SPEC, Task Lake) and discussions (SPEC, Discussions):
// an idea in every state there is, and a discussion about a project, a task and a held job. Each press does what the
// service would, so the pages can be tried. No model is asked anything: an answer here is a sentence that says so.
import crypto from 'node:crypto';

const now = () => Math.floor(Date.now() / 1000);
const HOUR = 3600;
const refuse = (status, code, message) => [status, { error: { code, message } }];
const NOT_FOUND = refuse(404, 'not_found', 'There is no such thing.');

const REASONS = [['misheard', 'Not what I meant', 'sort'], ['wrong_kind', 'Wrong size: a change was a proposal, or the other way', 'sort'], ['already_done', 'Already done or already planned', 'look'],
  ['wrong_approach', 'Right idea, wrong approach', 'look'], ['weak_case', 'The case for it is weak', 'look'], ['not_worth_it', 'Not worth doing', 'idea'], ['not_now', 'Good, but not now', 'idea'],
  ['other', 'Something else', 'idea']].map(([key, label, about]) => ({ key, label, about }));

const AFTER_THE_MEETING = `So the shop, when the cart is empty it just looks broken, it should say something and give me a way back.

And the admin page should show how old each number is. I could not tell whether it was from today.

Bigger thing: should the shop and the admin page share one sign-in? People type a password four times a day.

Oh, and the supplier call went well, remember that for the notes.`;

const EVIDENCE = [{ path: 'src/admin/row.js', line: 18, quote: 'row.append(el("strong", { text: value }));', shows: 'A row shows the number and nothing about when it was read.' }];
const CHANGE = { verdict: 'ready', reason: 'Nothing shows an age today.', sha: 'a'.repeat(40), size: 'small', outcome: 'Each number says how long ago it was read, and turns grey after an hour.',
  why: 'An old number looks exactly like a fresh one, so a stopped sync goes unseen.', approach: 'The answer already holds the time. Show it beside the value with the helper the footer uses.',
  risk: 'Rows get crowded on a phone.', done_when: ['Every row shows its age', 'A row older than an hour is grey', 'A test covers both'], evidence: EVIDENCE };
const PROPOSAL = { summary: 'The shop, the admin page and the API each keep their own list of people. One small sign-in service could stand in front of all of them.', recommendation: 'later', choice: 'Start with the two web apps, and leave the command line as it is.',
  today: 'The shop, the admin page and the API each have a table of users and a login page of their own.', risks: ['One service that is down locks you out of everything.'], questions: ['May the admin page be opened from outside your network?'],
  options: [{ name: 'One sign-in in front', what: 'A small program that every project asks who is there.', gains: 'One password, and one place to end a session.', costs: 'It has to be up before anything else is.' },
    { name: 'Copy the list', what: 'The same users in each project, kept equal by a job at night.', gains: 'Nothing new has to run.', costs: 'Still three passwords to type.' }],
  steps: [{ title: 'Move the shop\'s login behind an interface', repo: 'acme/web', ask: 'Put the login of the shop behind one function, without changing what it does.' }], evidence: [] };

export function previewTaskLake({ jobs, job, addEvent, repos }) {
  const dump = (n, title, hours, fields = {}) => ({ n, ref: `BD-${n}`, title, text: title, channel: 'typed', saved_by: 'page-add', saved_at: now() - hours * HOUR, state: 'sorted', note: null, summary: null, ...fields });
  const idea = (n, from, title, fields = {}) => ({ n, ref: `VI-${n}`, dump_n: from, dump: `BD-${from}`, parent_n: null, parent: null, title, ask: title, said: [], related: [], kind: 'change', repo: 'acme/web', state: 'waiting', tries: 1, note: null,
    result: null, result_run: null, machines: ['buildbox'], channel: from === 3 ? 'voice' : 'typed', moves: [], created_at: now() - 5 * HOUR, changed_at: now() - HOUR, decided_by: null, decided_at: null, reason: null, decision_note: null,
    job_id: null, job_status: null, pr_url: null, head_sha: null, ...fields });
  let dumps = [
    dump(4, 'Look at the logs of the media service, they are huge', 0.1, { state: 'saved' }),
    dump(3, 'After the meeting', 5, { channel: 'voice', saved_by: 'source:meeting-notes', text: AFTER_THE_MEETING, summary: 'Two changes, one larger idea and one thing to remember.' }),
    dump(2, 'Before lunch', 26, { state: 'failed', note: 'The session ended before it had read all of it.' }),
    dump(1, 'Small things in the command line', 50, { summary: 'Three small changes.' }),
  ];
  let ideas = [
    idea(8, 3, 'Say something when the cart is empty', { state: 'looking', said: ['when the cart is empty it just looks broken'] }),
    idea(7, 3, 'Show how old each number on the admin page is', { state: 'ready', repo: 'acme/admin', result: CHANGE, said: ['the admin page should show how old each number is'] }),
    idea(6, 3, 'One sign-in for the shop and admin page', { state: 'ready', kind: 'proposal', result: PROPOSAL, said: ['should the shop and the admin page share one sign-in', 'People type a password four times a day'] }),
    idea(5, 3, 'The supplier call went well', { state: 'kept', kind: 'note', repo: null, machines: [], said: ['the supplier call went well, remember that for the notes'] }),
    idea(4, 1, 'Print dates the way the system does', { state: 'needs_repo', repo: null, machines: [], said: ['dates should look like everywhere else'] }),
    idea(3, 1, 'Name the file in every error', { state: 'set_aside', repo: 'acme/cli', note: 'Every error names its file since last month.', result: { ...CHANGE, verdict: 'no' }, said: ['errors never say which file'] }),
    idea(2, 1, 'Complete commands with the tab key', { state: 'approved', repo: 'acme/cli', result: CHANGE, said: ['tab should complete'], decided_by: 'page', decided_at: now() - 40 * HOUR, job_id: 'jb_90909090901a' }),
    idea(1, 1, 'Colour everything', { state: 'rejected', repo: 'acme/cli', result: CHANGE, said: ['more colour'], decided_by: 'page', decided_at: now() - 41 * HOUR, reason: 'not_worth_it', decision_note: 'It is fine as it is.' }),
  ];
  let deleted = [];
  const runs = [{ id: 'br_0123456789ab', stage: 'sort', machine: 'buildbox', state: 'done', started_at: now() - 5 * HOUR, ended_at: now() - 5 * HOUR + 90, note: null, dump: 'BD-3', idea: null,
    refused: [{ title: 'Buy milk', reason: 'It is not about any of your projects.' }] }];
  const event = (kind, ref, detail = {}) => addEvent({ job_id: null, kind, actor: 'ui-approver', actor_role: 'approver', attempt: null, round: null, subject: `task-lake:${ref}`, summary: `${kind} ${ref}`, detail });
  const shown = (one) => ({ ...one, job_status: jobs.find((each) => each.id === one.job_id)?.status || null });
  const change = (one, fields) => {
    const next = { ...one, changed_at: now(), ...fields };
    ideas = ideas.map((each) => (each === one ? next : each));
    return next;
  };

  function decide(one, verb, body) {
    if (verb === 'retry') change(one, { state: 'waiting', note: null });
    else if (verb === 'redirect') change(one, { kind: body.kind, repo: body.repo || null, result: null, state: body.kind === 'note' ? 'kept' : body.repo ? 'waiting' : 'needs_repo' });
    else if (verb === 'reject') change(one, { state: 'rejected', reason: body.reason, decision_note: body.note || null, decided_by: 'page', decided_at: now() });
    else if (one.state !== 'ready') return refuse(409, 'wrong_state', 'This idea is not ready to be decided on.');
    else if (one.kind === 'proposal') change(one, { state: 'approved', decided_by: 'page', decided_at: now() });
    else {
      const made = job(`jb_${crypto.randomBytes(6).toString('hex')}`, { title: one.title, repo: one.repo, prompt: `# ${one.title}\n\n${one.result.outcome}`, status: 'queued', source: 'ui-approver', created_at: now(), updated_at: now(),
        released_at: now(), origin: { channel: one.channel, dump: one.dump, idea: one.ref } });
      jobs.unshift(made);
      const next = change(one, { state: 'approved', job_id: made.id, decided_by: 'page', decided_at: now() });
      event('task_lake.approved', one.ref, { job: made.id });
      return [200, { idea: shown(next), job: made }];
    }
    event(`task_lake.${{ retry: 'retried', redirect: 'redirected', reject: 'rejected', approve: 'approved' }[verb]}`, one.ref);
    return [200, { idea: ideas.find((each) => each.n === one.n) }];
  }

  return (method, path, body) => {
    if (!path.startsWith('/v1/task_lake')) return null;
    if (path === '/v1/task_lake' && method === 'GET') return [200, { dumps, deleted, ideas: ideas.filter((one) => dumps.some((from) => from.ref === one.dump) || ['approved', 'rejected'].includes(one.state)).map(shown), runs, reasons: REASONS, repos }];
    if (path === '/v1/task_lake') {
      const again = dumps.find((one) => one.text === body.text);
      const saved = again || dump(dumps[0].n + 1, body.title, 0, { text: body.text, state: 'saved' });
      if (!again) dumps = [saved, ...dumps];
      return [again ? 200 : 201, { dump: { ref: saved.ref, title: saved.title, state: saved.state, saved_at: saved.saved_at, ideas: [] }, duplicate: Boolean(again) }];
    }
    if (path === '/v1/task_lake/decisions') {
      const how = (state) => ideas.filter((one) => one.state === state).length;
      return [200, { decisions: [], counts: { approved: how('approved'), rejected: how('rejected'), merged: ideas.map(shown).filter((one) => one.job_status === 'merged').length, delivered: 0, moved: 0 } }];
    }
    const [, n, verb] = /^\/v1\/task_lake\/ideas\/(\d+)\/(\w+)$/.exec(path) || [];
    if (verb) {
      const one = ideas.find((each) => each.n === Number(n));
      return one ? decide(one, verb, body) : NOT_FOUND;
    }
    const gone = dumps.find((one) => `/v1/task_lake/${one.n}/delete` === path);
    if (gone) {
      dumps = dumps.filter((one) => one !== gone);
      deleted = [{ ...gone, deleted_at: now(), deleted_by: 'ui-approver' }, ...deleted];
      event('task_lake.deleted', gone.ref);
      return [200, { deleted: { ref: gone.ref, title: gone.title } }];
    }
    const back = deleted.find((one) => `/v1/task_lake/${one.n}/restore` === path);
    if (back) {
      deleted = deleted.filter((one) => one !== back);
      dumps = [back, ...dumps].sort((a, b) => b.n - a.n);
      event('task_lake.restored', back.ref);
      return [200, { dump: { ref: back.ref, title: back.title, state: back.state, ideas: [] } }];
    }
    const again = dumps.find((one) => `/v1/task_lake/${one.n}/retry` === path);
    if (!again) return NOT_FOUND;
    dumps = dumps.map((one) => (one === again ? { ...one, state: 'saved', note: null } : one));
    return [200, { dump: { ref: again.ref, state: 'saved' } }];
  };
}

const ANSWER = `The page asks for the price list **twice**: once for the header and once for the list.

- \`src/prices/list.js\` line 41 asks for all of it.
- The header needs only two prices from it.

A cache of ten seconds would cover both. It would not help the first call after a pause.`;

export function previewDiscussions({ tasks, jobs, repos }) {
  const talk = (n, kind, title, fields) => ({ n, ref: `DS-${n}`, kind, about_ref: null, repo: null, title, state: 'open', opened_at: now() - 3 * HOUR, changed_at: now() - HOUR, last_turn: null, about: '', machine: 'buildbox',
    read_sha: 'b'.repeat(40), reads_code: true, listening: true, ...fields });
  const turn = (seq, question, fields) => ({ id: `dt_${crypto.randomBytes(6).toString('hex')}`, seq, question, answer: null, state: 'answered', doing: null, note: null, asked_at: now() - HOUR, ended_at: now() - HOUR + 40, ...fields });
  const detail = (n, author, text, state, replaces = null) => ({ n, author, text, state, replaces, turn: null });
  let next = 20;
  const talks = [
    { discussion: talk(3, 'task', 'Cache the price list behind the product page', { about_ref: 'task-tracker:ITEM-58', repo: 'acme/api', about: '# Cache the price list\n\nThe shop answers a repeat price request from a short cache.' }),
      turns: [turn(1, 'Where does the second call come from?', { answer: ANSWER }), turn(2, 'And if the cache is empty?', { state: 'failed', note: 'The machine stopped answering.' })],
      details: [detail(1, 'claude', 'Keep the cache on the server, not in the page.', 'kept'), detail(2, 'claude', 'Ten seconds is enough.', 'suggested'), detail(3, 'owner', 'Do not add a package for this.', 'kept')] },
    { discussion: talk(2, 'project', 'web', { repo: 'acme/web' }), turns: [turn(1, 'What would you put right first?', { answer: 'The checkout page. It has **no test** for an empty cart, and it throws there.' })],
      details: [detail(4, 'claude', 'Begin with a test that fails for an empty cart.', 'suggested')] },
    { discussion: talk(1, 'project', 'portal', { repo: 'client/portal', state: 'closed', reads_code: false, machine: null, read_sha: null }), turns: [], details: [] },
  ];
  const listed = ({ discussion, turns, details }) => ({ ...discussion, last_turn: turns.at(-1)?.state || null, kept: details.filter((one) => one.state === 'kept').map((one) => one.n) });
  const whole = (one) => [200, { discussion: listed(one), turns: one.turns, details: one.details }];
  const touch = (one) => { one.discussion.changed_at = now(); return whole(one); };

  function open(body) {
    const ref = body.job_id || body.task_ref || null;
    const there = talks.find(({ discussion }) => discussion.state === 'open' && (ref ? discussion.about_ref === ref : discussion.kind === 'project' && discussion.repo === body.repo));
    if (there) return whole(there);
    const about = body.job_id ? jobs.find((one) => one.id === body.job_id) : tasks().find((one) => one.task_ref === ref);
    const repo = body.repo || about?.repo || null;
    const made = { discussion: talk(Math.max(...talks.map((one) => one.discussion.n)) + 1, !ref ? 'project' : about?.kind === 'research' ? 'plan' : body.job_id ? 'job' : 'task', body.title || about?.title || repo.split('/').pop(),
      { about_ref: ref, repo, about: body.text || about?.prompt || about?.outcome || '', opened_at: now(), changed_at: now(), read_sha: null, reads_code: repos.includes(repo) }), turns: [], details: [] };
    talks.unshift(made);
    return [201, whole(made)[1]];
  }

  function act(one, verb, body) {
    const live = one.turns.find((each) => ['waiting', 'running'].includes(each.state));
    if (verb === 'ask') {
      if (live) return refuse(409, 'turn_under_way', 'It is still answering. Wait for it, or stop it.');
      const asked = turn(one.turns.length + 1, body.text, { state: 'running', doing: 'Reading', asked_at: now(), ended_at: null });
      one.turns.push(asked);
      setTimeout(() => {
        if (asked.state !== 'running') return;
        Object.assign(asked, { state: 'answered', ended_at: now(), answer: 'This is the preview, so nobody read the code. Here is where the answer would be, with what Claude would suggest beside it.' });
        one.details.push(detail(next += 1, 'claude', `Think of this: ${body.text.slice(0, 80)}`, 'suggested'));
      }, 5000).unref();
    } else if (verb === 'stop') {
      if (live) live.state = 'stopped';
    } else if (verb === 'close') {
      one.discussion.state = 'closed';
    } else {
      const old = one.details.find((each) => each.n === body.replaces);
      if (old) old.state = 'dropped';
      one.details.push(detail(next += 1, 'owner', body.text, 'kept', body.replaces || null));
    }
    return touch(one);
  }

  return (method, path, body) => {
    if (!path.startsWith('/v1/discussions')) return null;
    if (path === '/v1/discussions') return method === 'GET' ? [200, { discussions: talks.map(listed) }] : open(body);
    const [, number, pick] = /^\/v1\/discussions\/details\/(\d+)\/(keep|drop)$/.exec(path) || [];
    if (pick) {
      const one = talks.find((each) => each.details.some((entry) => entry.n === Number(number)));
      if (!one) return NOT_FOUND;
      one.details.find((entry) => entry.n === Number(number)).state = pick === 'keep' ? 'kept' : 'dropped';
      return touch(one);
    }
    const [, n, verb] = /^\/v1\/discussions\/(\d+)(?:\/(ask|stop|close|details))?$/.exec(path) || [];
    const one = talks.find((each) => each.discussion.n === Number(n));
    if (!one) return NOT_FOUND;
    return verb ? act(one, verb, body) : whole(one);
  };
}
