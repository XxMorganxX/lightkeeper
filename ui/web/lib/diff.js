// Reads a unified git diff into files and hunks. The diff is an agent's work and therefore
// untrusted: a changed line may itself look like a diff's header ("--- a/other"), to make a
// change appear under another file's name. So the counts in each hunk's head decide which lines
// belong to it, and nothing inside them is read as a header. No line is ever dropped: what this
// does not understand is kept in the file's `notes`.

const HUNK = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/;
const ESCAPES = { a: 7, b: 8, t: 9, n: 10, v: 11, f: 12, r: 13, '"': 34, '\\': 92 };

/** Git writes unusual names in quotes, with the bytes of other letters as octal numbers. */
function unquote(name) {
  if (!(name.length > 1 && name.startsWith('"') && name.endsWith('"'))) return name;
  const bytes = [];
  const inner = name.slice(1, -1);
  for (let i = 0; i < inner.length;) {
    const octal = /^\\([0-3][0-7]{2})/.exec(inner.slice(i, i + 4));
    if (octal) {
      bytes.push(parseInt(octal[1], 8));
      i += 4;
    } else if (inner[i] === '\\' && inner[i + 1] in ESCAPES) {
      bytes.push(ESCAPES[inner[i + 1]]);
      i += 2;
    } else {
      const character = String.fromCodePoint(inner.codePointAt(i));
      bytes.push(...new TextEncoder().encode(character));
      i += character.length;
    }
  }
  return new TextDecoder().decode(new Uint8Array(bytes));
}

/** The path in "--- a/x" or "+++ b/x", or null for /dev/null. Git ends names with spaces by a tab. */
function sidePath(rest) {
  const name = unquote(rest.replace(/\t$/, ''));
  return name === '/dev/null' ? null : name.replace(/^[ab]\//, '');
}

/** The path in "diff --git a/x b/x" when both sides are the same, which they are unless it moved. */
function headPath(rest) {
  const half = (rest.length - 1) / 2;
  const [left, right] = [unquote(rest.slice(0, half)), unquote(rest.slice(half + 1))];
  return left.slice(2) === right.slice(2) ? right.slice(2) : rest;
}

const newFile = (path) => ({ path, oldPath: null, change: 'changed', binary: false, added: 0, removed: 0, hunks: [], notes: [] });

function readHeader(file, line) {
  if (line.startsWith('--- ')) {
    const path = sidePath(line.slice(4));
    if (path === null) file.change = 'added';
    else file.oldPath = path;
  } else if (line.startsWith('+++ ')) {
    const path = sidePath(line.slice(4));
    if (path === null) {
      file.change = 'removed';
      file.path = file.oldPath || file.path;
    } else file.path = path;
  } else if (line.startsWith('rename from ')) {
    file.oldPath = unquote(line.slice(12));
    file.change = 'moved';
  } else if (line.startsWith('rename to ')) file.path = unquote(line.slice(10));
  else if (line.startsWith('new file mode ')) {
    file.change = 'added';
    file.notes.push(line);
  } else if (line.startsWith('deleted file mode ')) file.change = 'removed';
  else if (line.startsWith('Binary files ') || line === 'GIT binary patch') file.binary = true;
  else if (!/^(index |similarity index )/.test(line)) file.notes.push(line);
}

/** Whether a line can stand in a hunk at all. Some tools drop the space of an empty line. */
const hasSign = (line) => line === '' || ' +-\\'.includes(line[0]);

function readHunkLine(file, hunk, line) {
  const sign = line[0] || ' ';
  hunk.lines.push({ sign, text: line.slice(1) });
  if (sign === '+' || sign === ' ') hunk.newLeft -= 1;
  if (sign === '-' || sign === ' ') hunk.oldLeft -= 1;
  if (sign === '+') file.added += 1;
  if (sign === '-') file.removed += 1;
}

export function parseDiff(text) {
  const files = [];
  let file = null;
  let hunk = null;
  const lines = String(text || '').split('\n');
  if (lines[lines.length - 1] === '') lines.pop();
  for (const line of lines) {
    const inHunk = hunk && hasSign(line) && (hunk.oldLeft > 0 || hunk.newLeft > 0 || line.startsWith('\\'));
    const head = HUNK.exec(line);
    if (inHunk) readHunkLine(file, hunk, line);
    else if (line.startsWith('diff --git ')) {
      file = newFile(headPath(line.slice(11)));
      hunk = null;
      files.push(file);
    } else {
      if (!file) files.push(file = newFile(''));
      if (head) {
        hunk = { head: line, oldLeft: Number(head[2] ?? 1), newLeft: Number(head[4] ?? 1), lines: [] };
        file.hunks.push(hunk);
      } else readHeader(file, line);
    }
  }
  return files;
}

/**
 * The files of a result in reading order: the ones that can run by themselves first, then as git
 * lists them. Files the result names but the diff does not show are added, so none goes unseen.
 */
export function filesToRead(result) {
  const sensitive = new Set(result.sensitive_paths || []);
  const files = parseDiff(result.diff);
  const seen = new Set(files.flatMap((file) => [file.path, file.oldPath]));
  const named = new Map([...[...sensitive].map((path) => ({ path })), ...(result.files || [])].map((file) => [file.path, file]));
  for (const [path, { added = 0, removed = 0 }] of named) {
    if (!seen.has(path)) files.push({ ...newFile(path), change: 'unseen', added, removed });
  }
  return files
    .map((file) => ({ ...file, sensitive: sensitive.has(file.path) || sensitive.has(file.oldPath) }))
    .sort((a, b) => Number(b.sensitive) - Number(a.sensitive));
}
