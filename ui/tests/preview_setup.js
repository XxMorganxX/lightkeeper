// What the fake service of dev_preview.js answers about API keys, and as a Lightkeeper that is new. Its
// sources are in preview_sources.js. Invented names only.
//
//   LIGHTKEEPER_UI_PREVIEW_STATE=first-run    one machine that has not proved itself yet, and nothing else
//   LIGHTKEEPER_UI_PREVIEW_STATE=no-code      one machine, ready, that found no repository
//   LIGHTKEEPER_UI_PREVIEW_STATE=one-machine  one machine with code, and nothing to do yet
//   anything else                             the busy one
import crypto from 'node:crypto';

const T = Math.floor(Date.now() / 1000);
const DAY = 86400;
const STATE = process.env.LIGHTKEEPER_UI_PREVIEW_STATE || 'busy';
export const isNew = ['first-run', 'no-code', 'one-machine'].includes(STATE);

const key = (name, role, fields = {}) => ({ name, role, machine: null, source: null, can: [], repos: null, tasks_per_day: null, expires_at: null, note: '', state: 'active',
  created_at: T - 20 * DAY, created_by: 'host', last_used_at: T - 40, rotated_at: null, old_ends_at: null, revoked_at: null, revoked_by: null, ...fields });
const page = { created_by: 'desk-page' };
let keys = [
  key('desk-worker', 'worker', { machine: 'desk' }), key('desk-page', 'approver', { machine: 'desk' }), key('desk-page-add', 'sender', { machine: 'desk' }), key('desk-cli', 'sender', { machine: 'desk', last_used_at: null }),
  ...(isNew ? [] : [
    key('buildbox-worker', 'worker', { machine: 'buildbox' }),
    key('home-tasks', 'source', { source: 'home-tasks', can: ['tasks', 'results'], expires_at: T + 70 * DAY, repos: ['acme/web', 'acme/shop'], ...page }),
    key('meeting-notes', 'source', { source: 'meeting-notes', can: ['dumps'], tasks_per_day: 10, expires_at: T + 3 * DAY, state: 'expiring', note: 'The recorder on my phone', last_used_at: T - 3 * DAY, ...page }),
    key('wall-screen', 'reader', { last_used_at: null, ...page }),
    key('old-tracker', 'source', { source: 'old-tracker', can: ['tasks'], state: 'revoked', revoked_at: T - 5 * DAY, revoked_by: 'desk-page', ...page }),
  ]),
];
const never = 'It can never approve or accept anything.';
const roles = [
  { role: 'approver', label: 'You (decides)', for: 'The page, which acts for you.', can_do: ['Everything you can press'], cannot: ['Make or replace a key that decides'], page: false },
  { role: 'sender', label: 'Your command line', for: 'You, at a terminal. Never for other software: that gets a key of its own source.', can_do: ['Add jobs, which wait for your press'], cannot: ['Start a job', 'Accept work', 'Make keys'], page: true },
  { role: 'reader', label: 'Only reads', for: 'Your own dashboards and backups.', can_do: ['Read everything, transcripts and account emails too'], cannot: ['Change anything'], page: true },
  { role: 'source', label: 'Connected software', for: 'One program outside Lightkeeper that sends tasks, brain dumps or news.', can_do: ['Only what you choose for it, and only with its own things'], cannot: ['Approve or accept anything', 'Read transcripts', 'See what another source sent'], page: true },
  { role: 'worker', label: 'A machine that runs work', for: 'The worker of one machine.', can_do: ['Report on the work it took'], cannot: ['Add, start or accept work'], page: false },
];
const CAN = { tasks: 'It can add, change and withdraw its own tasks. None starts until you approve it.', results: 'It can read what became of its own tasks.', dumps: 'It can save brain dumps, and list and delete its own.', signals: 'It can tell scouts that something happened.' };

const login = { id: 'default', runs: true, state: 'ready', email: 'you@example.com', organization: null, plan: 'max_5x', method: 'claude.ai', expires_at: null, checked_at: T - 100, windows: [{ name: 'five_hour', used: 0.12, resets_at: T + 9000, status: null }] };
const about = { logins: [login], claude_version: '2.1.358', os_version: 'macOS 15.5', commit: null, dirty: false, started_at: T - 300, codex: null };
const repos = STATE === 'one-machine' ? ['octo/demo', 'octo/tools', 'local.desk/scratch'] : [];
export const newWorkers = [{ machine: 'desk', last_seen: T, repos, sessions_at_once: 2, has_room: true, waiting_for: null, online: true, about, about_at: T - 100, about_stale: false,
  state: STATE === 'first-run' ? 'blocked' : 'ready', reason: STATE === 'first-run' ? 'The isolation check has not run yet' : null,
  repo_facts: repos.map((repo) => ({ repo, path: `~/code/${repo.split('/')[1]}`, problem: null })) }];

const wrong = (message) => ({ status: 400, payload: { error: { code: 'invalid_field', message } } });

/** What the service answers to this call, or null when it is not about setting up. */
export function setupAnswer(method, path, body) {
  const given = () => JSON.parse(body || '{}');
  if (path === '/v1/keys' && method === 'GET') return { status: 200, payload: { keys, roles, expiring_days: 7 } };
  if (path === '/v1/keys/confirmations') {
    const { do: what, key: wanted, name, overlap_seconds: seconds } = given();
    if (wanted && keys.some((one) => one.name === wanted.name)) return wrong(`There is a key named ${wanted.name} already, or was one. Names are never used twice.`);
    const says = what === 'rotate' ? [`${name} gets a new key. What it may do stays the same.`, seconds ? `The old key works for ${seconds} more seconds.` : 'The old key stops at once.']
      : [...(wanted.role === 'reader' ? [wanted.can ? 'It cannot read transcripts, changes or the trace, and it changes nothing.' : 'Read everything, transcripts and account emails too.'] : (wanted.can || []).map((one) => CAN[one])), never, wanted.repos ? `Only for ${wanted.repos.join(', ')}.` : 'For any repository.', wanted.expires_at ? `It ends on ${new Date(wanted.expires_at * 1000).toISOString().slice(0, 10)}.` : 'It works until you take it away.'];
    return { status: 201, payload: { confirmation: `kc_${crypto.randomBytes(32).toString('hex')}`, expires_at: T + 120, says } };
  }
  const secret = `lk_${crypto.randomBytes(32).toString('hex')}`;
  if (path === '/v1/keys') {
    const made = key(given().key.name, given().key.role, { ...given().key, last_used_at: null, ...page });
    keys = [...keys, made];
    return { status: 201, payload: { key: made, secret } };
  }
  const one = /^\/v1\/keys\/([^/]+)\/(rotate|revoke)$/.exec(path);
  if (one) {
    const found = keys.find((item) => item.name === one[1]);
    if (one[2] === 'revoke') Object.assign(found, { state: 'revoked', revoked_at: Math.floor(Date.now() / 1000) });
    else Object.assign(found, { old_ends_at: Math.floor(Date.now() / 1000) + given().overlap_seconds });
    return { status: 200, payload: one[2] === 'revoke' ? { key: found } : { key: found, secret, old_ends_at: found.old_ends_at } };
  }
  if (!isNew) return null;
  const empty = { '/v1/jobs': { jobs: [] }, '/v1/scout_tasks': { tasks: [] }, '/v1/scout_runs': { runs: [] }, '/v1/attention': { items: [], count: 0 }, '/v1/trash': { items: [], count: 0 },
    '/v1/notifications': { items: [], next: null, seen: 0, unread: 0 }, '/v1/events': { events: [], last_seq: 0 }, '/v1/research/watches': { watches: [], auto_daily_max: 3 }, '/v1/discussions': { discussions: [] } };
  if (method === 'GET' && empty[path]) return { status: 200, payload: empty[path] };
  if (method === 'GET' && path === '/v1/task_lake') return { status: 200, payload: { dumps: [], ideas: [], runs: [], reasons: [], repos } };
  if (method === 'GET' && path === '/v1/task_lake/decisions') return { status: 200, payload: { decisions: [], counts: null } };
  if (method === 'GET' && path === '/v1/projects') {
    const levels = [{ key: 'weekly', name: 'Weekly', every_hours: 168, events: ['commit', 'failed_run', 'signal'] }, { key: 'monthly', name: 'Monthly', every_hours: 720, events: ['failed_run'] }, { key: 'off', name: 'Off', every_hours: null, events: [] }];
    return { status: 200, payload: { projects: repos.map((repo) => ({ key: repo, name: repo.split('/')[1], repo, folder: repo.split('/')[1], about: null, kind: 'software', listed: true, level: null, intentions: ['fault_tolerance'], machines: ['desk'], last_look: null, next_look_at: null, waiting: 0, held_back: false,
      start: { level: 'weekly', why: 'You worked on it this week' } })), reports: [], levels, kinds: [{ key: 'software', name: 'Software' }], scout: null } };
  }
  if (method === 'GET' && path === '/v1/scouts') return { status: 200, payload: { agents: [], limits: { models: ['sonnet', 'opus'], events: ['commit', 'failed_run', 'signal'], intentions: [{ key: 'fault_tolerance', name: 'Fault tolerance', looks_for: 'Lost work.' }] } } };
  return null;
}
