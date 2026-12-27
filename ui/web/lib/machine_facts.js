// What the Machines page says about a machine and its Claude logins, as words.
// No page code here, so the tests read the same words the page shows.
import { ago, whenLabel, duration, shortCommit, nowSeconds } from './format.js';

// A sign-in this close to its end is worth a warning: it stops working once it is over.
const EXPIRES_SOON_SECONDS = 3 * 86400;
// A plan window this full is worth a warning.
const NEARLY_USED = 0.8;

const METHODS = { 'claude.ai': 'Claude subscription', console: 'Anthropic Console', api_key: 'API key', chatgpt: 'ChatGPT subscription', apiKey: 'API key' };
const WINDOWS = { five_hour: '5 hours', seven_day: 'Week' };

const STATES = {
  ready: { words: 'Working', dot: 'on', note: null },
  limited: { words: 'Limit reached', dot: 'bad', note: 'It works again when the limit resets.' },
  expired: { words: 'Sign-in ended', dot: 'bad', note: 'It has to be signed in again on this machine.' },
  signed_out: { words: 'Signed out', dot: 'off', note: 'No account is signed in here.' },
  error: { words: 'Not working', dot: 'bad', note: 'A test call failed for a reason other than sign-in or limits.' },
  unknown: { words: 'Could not check', dot: 'wait', note: 'Claude Code did not answer when the worker asked.' },
};

// Codex's own states, and its words where a Claude login's would mislead.
const CODEX_STATES = {
  ready: { words: 'Working', dot: 'on', note: 'Used for films that explain a proposal.' },
  signed_out: { words: 'Signed out', dot: 'off', note: 'To sign in, run codex login on this machine. Films are skipped until then.' },
  expired: { words: 'Sign-in ended', dot: 'bad', note: 'To sign in again, run codex login on this machine. Films are skipped until then.' },
  no_subscription: { words: 'Not a subscription', dot: 'bad', note: 'It is signed in with an API key. Run codex login on this machine and choose ChatGPT.' },
  no_model: { words: 'Too old', dot: 'bad', note: 'This version does not have the model films use. Run codex update on this machine. Films are skipped until then.' },
  not_installed: { words: 'Not installed', dot: 'off', note: 'Films are skipped on this machine.' },
  not_confined: { words: 'No sandbox', dot: 'bad', note: 'Codex cannot be held in here, so it is not used. Films need a Mac.' },
  error: { words: 'Not working', dot: 'bad', note: 'Codex could not check its sign-in.' },
  unknown: { words: 'Could not check', dot: 'wait', note: 'Codex did not answer when the worker asked.' },
};

/** "max_20x" is "Max 20x plan". "other" is Claude Code's word for a plan it does not name. */
export function planWords(plan) {
  if (typeof plan !== 'string' || !plan || plan === 'other') return null;
  const words = plan.replaceAll('_', ' ');
  return `${words.charAt(0).toUpperCase()}${words.slice(1)} plan`;
}

/** One plan window: how full, in words and as a share from 0 to 1 for the bar. */
export function windowWords(window, now = nowSeconds()) {
  const reset = Number.isFinite(window.resets_at) ? window.resets_at - now : null;
  // Past its reset the figure is about a window that is over.
  const over = reset !== null && reset <= 0;
  const used = over ? 0 : Math.max(0, window.used);
  return {
    name: WINDOWS[window.name] || window.name.replaceAll('_', ' '),
    share: Math.min(1, used),
    used: over ? 'reset since the last check' : `${Math.round(used * 100)}% used`,
    resets: reset === null || over ? null : `resets in ${duration(reset)}`,
    tone: used >= 1 || window.status === 'rejected' ? 'bad' : used >= NEARLY_USED ? 'wait' : null,
  };
}

/** The machine's Codex login, in the shape of a Claude one. */
export function codexWords(codex, stale, now = nowSeconds()) {
  const title = codex.email || (['signed_out', 'not_installed'].includes(codex.state) ? 'No account' : 'Unknown account');
  return { ...loginWords({ ...codex, id: 'codex' }, stale, now, { ...STATES, ...CODEX_STATES }), name: 'Codex', title };
}

/** One login of a card. `stale` means the machine's last report is too old to call live. */
export function loginWords(login, stale, now = nowSeconds(), states = STATES) {
  const state = states[login.state] || states.unknown;
  const method = METHODS[login.method] || login.method;
  // A personal organization only repeats the email.
  const organization = login.organization && !(login.email && login.organization.startsWith(login.email)) ? login.organization : null;
  const left = Number.isFinite(login.expires_at) && login.state !== 'expired' ? login.expires_at - now : null;
  return {
    name: login.id === 'default' ? 'Main login' : `${login.id.charAt(0).toUpperCase()}${login.id.slice(1)} login`,
    runs: login.runs === true,
    title: login.email || (login.state === 'signed_out' ? 'No account' : method || 'Unknown account'),
    detail: [organization, planWords(login.plan) || method].filter(Boolean).join(' · ') || null,
    state: stale ? `${state.words} when last checked` : state.words,
    dot: stale ? 'off' : state.dot,
    note: state.note,
    ends: left !== null && left > 0 && left < EXPIRES_SOON_SECONDS ? `Sign-in ends in ${duration(left)}` : null,
    windows: (login.windows || []).map((window) => windowWords(window, now)),
  };
}

/** The small facts under the logins: [label, value] pairs, only those that are known. */
// The service's own ceiling: a machine with this many places has no working limit.
const NO_LIMIT = 1000;

function atOnce(worker) {
  const places = worker.sessions_at_once;
  if (!(places > 1)) return null;
  const words = places >= NO_LIMIT ? 'as many as it has room for' : `up to ${places} sessions`;
  return worker.has_room === false ? `${words}, no room now` : words;
}

/**
 * The repos more than one machine holds, each with those machines and the one that is preferred.
 * GitHub slugs ignore case, and two machines may write one differently.
 */
export function sharedRepos(workers, preferred) {
  const held = new Map();
  for (const worker of workers) {
    for (const repo of Array.isArray(worker.repos) ? worker.repos : []) {
      const key = repo.toLowerCase();
      if (!held.has(key)) held.set(key, { repo, machines: [] });
      held.get(key).machines.push(worker.machine);
    }
  }
  const chosen = new Map(Object.entries(preferred).map(([repo, machine]) => [repo.toLowerCase(), machine]));
  return [...held.entries()].filter(([, one]) => one.machines.length > 1)
    .map(([key, one]) => ({ ...one, preferred: one.machines.includes(chosen.get(key)) ? chosen.get(key) : '' }))
    .sort((a, b) => a.repo.localeCompare(b.repo));
}

/**
 * The repositories of a machine, each with what is known of it. A machine tells where each is, what a result in it
 * can become, and why no job can run in one; until it has, there are only the names. One without a GitHub remote is named local.<machine>/<folder>.
 */
export function repoFacts(worker) {
  const told = new Map((worker.about?.repo_facts || []).map((one) => [one.repo, one]));
  const names = [...new Set([...(Array.isArray(worker.repos) ? worker.repos : []), ...told.keys()])].sort((a, b) => a.localeCompare(b));
  return names.map((name) => {
    const { path = null, problem = null, ways } = told.get(name) || {};
    const isLocal = name.startsWith('local.');
    return { name: isLocal ? name.slice(name.indexOf('/') + 1) : name, path, problem, onlyBranch: !problem && (ways?.length ? ways.every((way) => way === 'branch') : isLocal) };
  });
}

export function machineFacts(worker, now = nowSeconds()) {
  const about = worker.about || {};
  const commit = shortCommit(about.commit);
  return [
    ['Last seen', worker.last_seen > 0 ? ago(worker.last_seen, now) : 'never'],
    ['At once', atOnce(worker)],
    ['Logins checked', Number.isFinite(worker.about_at) ? ago(worker.about_at, now) : null],
    ['Claude Code', about.claude_version],
    ['Codex', about.codex && about.codex.version],
    ['System', about.os_version],
    ['Lightkeeper', commit && (about.dirty ? `${commit}, with local changes` : commit)],
    ['Worker started', Number.isFinite(about.started_at) ? whenLabel(about.started_at, now) : null],
    // It hears of new ones with its next heartbeat, and takes nothing new until it runs under them.
    ['Settings', worker.online && worker.settings_current === false ? 'From before. It starts again with yours when its work is done' : null],
  ].filter(([, value]) => value);
}
