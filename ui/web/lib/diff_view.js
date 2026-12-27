// Shows a result's diff, file by file. Marked files come first and start open. A long file shows its beginning and
// says how much is left: nothing is left out in silence. All of it is an agent's text, so it goes through el().
import { el } from './dom.js';
import { filesToRead } from './diff.js';

const CHANGE_WORDS = { added: 'new', removed: 'deleted', moved: 'moved' };

const notice = (text, tone) => el('p', { class: 'notice', dataset: { tone }, text });

function linesOf(file) {
  return file.hunks.flatMap((hunk) => [{ sign: '@', text: hunk.head }, ...hunk.lines]);
}

function lineNode({ sign, text }) {
  // The sign is part of the text, so a copy of it is a diff again and the colour is never needed.
  return el('span', { class: 'diff-line', dataset: { sign: sign.trim() || null } }, sign === '@' ? text : sign + text, '\n');
}

function linesView(file, atOnce) {
  const lines = linesOf(file);
  if (!lines.length) return file.binary ? null : notice('No line changed. The file was moved, made empty, or only its mode changed.');
  const code = el('code', {}, lines.slice(0, atOnce).map(lineNode));
  const left = lines.length - atOnce;
  const rest = left > 0 ? el('button', { type: 'button', class: 'button small', text: `Show the other ${left} lines`, on: { click: () => {
    code.append(...lines.slice(atOnce).map(lineNode));
    rest.remove();
  } } }) : null;
  return [el('pre', { class: 'diff', tabindex: '0', 'aria-label': `The change to ${file.path}` }, code), rest];
}

// Every ordinary new file has this line, and "new" beside its name says it already.
const PLAIN_NEW_FILE = 'new file mode 100644';

function fileView(file, open, atOnce) {
  const notes = file.notes.filter((note) => note !== PLAIN_NEW_FILE);
  const moved = file.oldPath && file.oldPath !== file.path;
  const change = CHANGE_WORDS[file.change];
  return el('details', { class: 'file', open, dataset: { sensitive: file.sensitive ? 'true' : null } },
    el('summary', {},
      el('code', { text: moved ? `${file.oldPath} to ${file.path}` : file.path || '?' }),
      file.sensitive ? el('strong', { class: 'mark', text: 'Can run by itself' }) : null,
      change ? el('span', { class: 'change-kind', text: change }) : null,
      file.binary || file.added === null ? el('span', { class: 'numbers', text: 'binary' }) : el('span', { class: 'numbers' },
        el('span', { class: 'plus', text: `+${file.added}` }), ' ', el('span', { class: 'minus', text: `−${file.removed}` }))),
    el('div', { class: 'file-body' }, file.change === 'unseen'
      ? notice(file.added === null ? 'A binary file. What is in it is not shown.' : 'It changed, but the diff here does not show it.', 'bad')
      : [notes.length ? el('pre', { class: 'notes', text: notes.join('\n') }) : null,
        file.binary ? notice('A binary file. What is in it is not shown.') : null,
        linesView(file, atOnce)]));
}

/** @param {{atOnce: number, openUpTo: number}} limits Lines of one file shown at once, and the size up to which every file starts open. */
export function diffView(result, { atOnce, openUpTo }) {
  const files = filesToRead(result);
  if (!files.length) return notice('This result has no diff.', 'bad');
  const total = files.reduce((sum, file) => sum + linesOf(file).length, 0);
  return el('div', { class: 'files' }, files.map((file) => fileView(file, file.sensitive || total <= openUpTo, atOnce)));
}
