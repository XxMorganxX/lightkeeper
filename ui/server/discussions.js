// What a discussion about a project is given (SPEC, Discussions): its open tasks as text. Pure, so the tests
// need no server.

const oneLine = (text) => String(text).replace(/\s+/g, ' ').trim();

/** A project's open tasks, one line each, for a discussion that is about no single one. */
export function projectText(tasks, repo, most) {
  const open = tasks.filter((task) => task.state === 'open' && String(task.repo).toLowerCase() === repo.toLowerCase());
  const lines = open.slice(0, most).map((task) => `- ${task.ref} (${task.can_start ? 'can start' : oneLine(task.why_not || 'cannot start')}): ${oneLine(task.title).slice(0, 200)}`);
  if (open.length > most) lines.push(`- and ${open.length - most} more`);
  return lines.join('\n');
}
