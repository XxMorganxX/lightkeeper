// The words of the API keys page (SPEC, API keys). No DOM in here. What a role may do is said by the service, in the
// list it answers with; this says it of one key, in a line.
import { ago, nowSeconds } from './format.js';

const DAY = 86400;
const LIVE = new Set(['active', 'expiring']);

/** A name no key has or had: folder, or folder-2 when folder was taken away. */
export function freeName(wanted, keys) {
  const taken = new Set(keys.map((key) => key.name));
  let name = wanted;
  for (let n = 2; taken.has(name); n += 1) name = `${wanted}-${n}`;
  return name;
}

export const isLive = (key) => LIVE.has(key.state);

/** What a source key may be given, as the form offers it. */
export const CAN_WORDS = {
  tasks: 'Send tasks, change them and take them back',
  results: 'Read what became of its own tasks',
  dumps: 'Send brain dumps to Task Lake',
  signals: 'Tell scouts that something happened in a repository',
};
/** What a reader key may be held to. Without it, it reads everything. */
export const READS = [['', 'Everything, transcripts too'], ['results', 'Only what runs came to: jobs, outcomes, machines and sign-ins']];
const ROLES_DO = { sender: 'Adds jobs, which wait for you, and reads everything.', reader: 'Reads everything, transcripts too. Changes nothing.' };
const DOES = { tasks: 'sends tasks', results: 'reads what became of them', dumps: 'sends brain dumps', signals: 'tells scouts what happened' };
export const CAN_BY_DEFAULT = ['tasks', 'results'];

export const ENDS = [['30', 'In 30 days'], ['90', 'In 90 days'], ['365', 'In a year'], ['', 'Never']];
export const ENDS_BY_DEFAULT = '90';
export const OVERLAPS = [['600', 'After 10 minutes'], ['3600', 'After an hour'], ['86400', 'After a day'], ['0', 'At once']];

const sentence = (words) => `${words.charAt(0).toUpperCase()}${words.slice(1)}.`;
const listed = (words) => (words.length < 2 ? words.join('') : `${words.slice(0, -1).join(', ')} and ${words.at(-1)}`);

const dateOf = (seconds, now) => new Date(seconds * 1000).toLocaleDateString('en-GB', {
  day: 'numeric', month: 'short', ...(new Date(seconds * 1000).getFullYear() === new Date(now * 1000).getFullYear() ? {} : { year: 'numeric' }) });

/** "Sends tasks and reads what became of them, as home-tasks." or what one of its role does. */
export function doesWords(key, roles) {
  if (key.role === 'source') return sentence(`${listed(key.can.map((one) => DOES[one] || one))}, as ${key.source}`);
  if (key.role === 'reader' && key.can?.length) return 'Reads jobs, what runs came to, machines and sign-ins. No transcripts. Changes nothing.';
  return ROLES_DO[key.role] || roles.find((one) => one.role === key.role)?.for || key.role;
}

/** The short facts of a key: its limits, its end and its last use. */
export function keyFacts(key, now = nowSeconds()) {
  const used = key.last_used_at ? `Last used ${ago(key.last_used_at, now)}` : 'Never used';
  if (key.state === 'revoked') return [`Taken away ${ago(key.revoked_at, now)}`, used];
  if (key.state === 'expired') return [`Ended ${ago(key.expires_at, now)}`, used];
  return [
    used,
    key.expires_at ? `Ends ${dateOf(key.expires_at, now)}` : 'No end',
    key.old_ends_at > now ? `The key before it works until ${new Date(key.old_ends_at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })}` : null,
    key.repos ? `Only for ${listed(key.repos)}` : null,
    key.tasks_per_day ? `At most ${key.tasks_per_day} new a day` : null,
  ].filter(Boolean);
}

/**
 * The lists of the page. Lightkeeper's own keys are those that setup and the command line made on the host: a
 * new secret for one belongs in that part's own file, so the page offers neither to replace nor to end one.
 */
export function keyGroups(keys, roles) {
  const page = new Set(roles.filter((one) => one.page).map((one) => one.role));
  const isOwn = (key) => !page.has(key.role) || (key.role === 'sender' && key.created_by === 'host');
  const byName = (a, b) => a.name.localeCompare(b.name);
  const live = keys.filter(isLive).sort(byName);
  return {
    yours: live.filter((key) => !isOwn(key)),
    own: live.filter(isOwn),
    over: keys.filter((key) => !isLive(key)).sort((a, b) => (b.revoked_at || b.expires_at) - (a.revoked_at || a.expires_at)),
  };
}

/** What a filled form asks for: `{spec}`, or `{problem}` in words. The service has the last word on each field. */
export function specFrom({ role, name, source, can, reads, repos, tasksPerDay, ends }, now = nowSeconds()) {
  const spec = { name: name.trim(), role };
  if (!spec.name) return { problem: 'Give the key a name.' };
  if (role === 'source') {
    spec.source = source || spec.name;
    if (!/^[a-z][a-z0-9-]{1,39}$/.test(spec.source)) return { problem: 'Name it with small letters, digits and -, starting with a letter: the name is also in each task it sends.' };
    if (!can.length) return { problem: 'Choose at least one thing it may do.' };
    spec.can = can;
    if (String(tasksPerDay).trim()) {
      const most = Number(tasksPerDay);
      if (!Number.isInteger(most) || most < 1) return { problem: 'New tasks a day must be a whole number, 1 or more.' };
      spec.tasks_per_day = most;
    }
  }
  if (role === 'reader' && reads) spec.can = [reads];
  const only = role === 'reader' ? [] : [...new Set(repos.split(/[\s,]+/).filter(Boolean))];
  if (only.length) spec.repos = only;
  if (ends) spec.expires_at = Math.floor(now) + Number(ends) * DAY;
  return { spec };
}
