// Keep display labels flat. Source and classifier text are both untrusted.
// These names define presentation order, not the set of available groups.
export const coreCategories = ['Consolidation', 'Coding', 'Software testing', 'Communication', 'Investigation', 'Decisions'];

const aliases = new Map([
  ['development', 'Coding'], ['software development', 'Coding'], ['implementation', 'Coding'],
  ['programming', 'Coding'], ['qa', 'Software testing'], ['quality assurance', 'Software testing'],
  ['email', 'Communication'], ['messaging', 'Communication'], ['outreach', 'Communication'],
  ['communications', 'Communication'], ['research', 'Investigation'], ['decision', 'Decisions'],
  ['standardization', 'Consolidation'], ['standardisation', 'Consolidation'],
  ['docs', 'Documentation'], ['documentation writing', 'Documentation'],
]);

export function workCategory(value, repo = '') {
  if (typeof value !== 'string' || value.length > 40 || !/^[a-zA-Z _-]+$/.test(value)) return null;
  const name = value.toLowerCase().trim().replace(/[ _-]+/g, ' ');
  if (!/^[a-z]{2,}(?: [a-z]{2,}){0,2}$/.test(name)) return null;
  if (/\b(approve|approved|approval|pending|queued|waiting|running|ready|reviewed|rejected|blocked|held|completed|merged|urgent|unassigned|other)\b/.test(name)) return null;
  if (['all categories', 'in progress', 'needs review', 'needs you', 'agent', 'unknown'].includes(name)) return null;
  if (/\btesting$/.test(name)) return 'Software testing';
  for (const label of coreCategories) {
    if (name === label.toLowerCase() || name.endsWith(' ' + label.toLowerCase())) return label;
  }
  if (aliases.has(name)) return aliases.get(name);
  const project = repo?.split('/').at(-1)?.toLowerCase().replace(/[-_]+/g, ' ');
  if (project && (' ' + name + ' ').includes(' ' + project + ' ')) return null;
  return name[0].toUpperCase() + name.slice(1);
}
