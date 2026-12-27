// What the pages about setting up share: machines, sources, API keys and the first run.
import { el } from './dom.js';

/** Shown where a program is told to call the service, when the settings open no port for one. */
export const closedNote = () => el('p', { class: 'setup-note', text: 'No port is open for programs now: service.port is null in your settings. Give it a number, and run lightkeeper restart.' });

/** A numbered list of steps, each a sentence and what goes with it. */
export const steps = (items) => el('ol', { class: 'setup-steps' }, items.filter(Boolean).map(([text, ...more]) => el('li', {}, el('p', { text }), more)));
