// A task source in words (SPEC, Sources and connectors): how it stands, and what its triage setting lets happen.
import { countWord } from './today_words.js';

const STATES = {
  connected: { dot: 'on', words: 'Working' },
  never: { dot: 'off', words: 'Nothing sent yet' },
  silent: { dot: 'bad', words: 'Silent' },
  trouble: { dot: 'bad', words: 'Has a problem' },
  paused: { dot: 'off', words: 'Paused' },
  removed: { dot: 'off', words: 'Removed' },
};

/** `{dot, words}` for the sidebar and the source's page. A state this page does not know reads as it is named. */
export const sourceState = (source) => STATES[source.state] || { dot: 'off', words: String(source.state) };

/** The sources there are now. One that was removed is kept by the service so that old work can still name it. */
export const liveSources = (sources) => sources.filter((source) => source.state !== 'removed');

/** "Two tasks can start", for the sidebar's hover. */
export function startable(count) {
  if (!count) return 'Nothing can start';
  const words = countWord(count);
  return `${words.charAt(0).toUpperCase()}${words.slice(1)} ${count === 1 ? 'task' : 'tasks'} can start`;
}

/** What the owner may let triage do with one source's tasks, from least to most. */
export const TRIAGE_CHOICES = [
  { value: 'never', label: 'Leave them alone', about: 'Triage does not read this source’s tasks.' },
  { value: 'judge', label: 'Suggest only', about: 'Triage reads them and says what it would start. You start everything.' },
  { value: 'may_start', label: 'May start work', about: 'Triage may start a task that protects something, that was asked for, or that was approved in the source. Leave this off for a source that strangers can write in, such as a public tracker.' },
];
