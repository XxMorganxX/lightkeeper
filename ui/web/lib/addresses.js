// What the addresses that carry more than a page's name ask for. Pure.
const FORMER = { '#work': {}, '#overview': {}, '#log': {}, '#jobs': { days: 'all' } };

const parameter = (query, name) => new URLSearchParams(query || '').get(name);

/** What an address asks Activity for: the list, or one project and perhaps one scout run of it. */
export function activityRoute(hash) {
  if (Object.hasOwn(FORMER, hash)) return FORMER[hash];
  const runs = /^#scouts=runs(?:\?(.*))?$/.exec(hash);
  if (runs) return { only: 'scouts', project: parameter(runs[1], 'project') };
  const match = /^#activity(?:=([^?]{1,300}))?(?:\?(.*))?$/.exec(hash);
  if (!match) return {};
  const run = parameter(match[2], 'run');
  let project = null;
  try { project = match[1] ? decodeURIComponent(match[1]) : null; } catch { /* A mangled link opens the list. */ }
  return { project, run: /^sr_[0-9a-f]{12}$/.test(run || '') ? run : null };
}
