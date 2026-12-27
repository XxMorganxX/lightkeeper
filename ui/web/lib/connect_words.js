// The words of the Sources page: what became of each source's tasks, and how one is connected from nothing.
// How a source stands is in source_words.js. No DOM in here.
import { ago } from './format.js';

const plural = (count, one, many) => `${count} ${count === 1 ? one : many}`;

/** "2 wait on you", "1 at work", "3 done", then when it was last heard from. */
export function sourceFacts(source, now) {
  const { waiting, working, done } = source.counts;
  return [
    waiting ? plural(waiting, 'waits on you', 'wait on you') : 'Nothing waits',
    working ? `${working} at work` : null,
    done ? `${done} done` : null,
    source.refused.length ? plural(source.refused.length, 'task was refused', 'tasks were refused') : null,
    source.last_seen_at ? `Heard from ${ago(source.last_seen_at, now)}` : null,
  ].filter(Boolean);
}

/**
 * Three ways to connect one from nothing. The first two are programs in examples/, which work as they are.
 * `source` is the id, and so the name, of the key that each is given.
 */
export const WAYS = [
  { source: 'folder', name: 'A folder of files', about: 'One file is one task. When its work is accepted, the file moves to done/.', command: 'folder_connector',
    then: 'Put a file in ~/tasks, such as say-why.md. examples/README.md shows one.' },
  { source: 'github', name: 'GitHub issues', about: 'Open issues with the label lightkeeper are tasks. When the work is accepted, the issue is closed. It needs gh, signed in.', command: 'github_connector',
    then: 'It asks once and ends, so run it on a schedule. Anyone can write a public issue: read what you approve, and leave triage off for it.' },
  { source: 'home-tasks', name: 'A program of your own', about: 'Any language that can make an HTTP call. It sends its whole list each time; what it leaves out is taken back.', command: 'own_connector', triesKey: true,
    then: 'The answer names what was accepted, and what was refused and why. Every field, and the news to follow: docs/connections.md.' },
];
