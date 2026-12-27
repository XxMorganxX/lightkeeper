import { test } from 'node:test';
import assert from 'node:assert/strict';
import { filesToRead, parseDiff } from '../web/lib/diff.js';

const change = (path, hunk) => `diff --git a/${path} b/${path}\nindex 1111111..2222222 100644\n--- a/${path}\n+++ b/${path}\n${hunk}`;
const linesOf = (file) => file.hunks.flatMap((hunk) => hunk.lines.map((line) => line.sign + line.text));

test('reads files, hunks and how many lines changed', () => {
  const [file, ...others] = parseDiff(change('src/a.py', '@@ -1,2 +1,3 @@ def a():\n one\n-two\n+2\n+3\n'));
  assert.equal(others.length, 0);
  assert.deepEqual([file.path, file.added, file.removed], ['src/a.py', 2, 1]);
  assert.deepEqual(linesOf(file), [' one', '-two', '+2', '+3']);
});

test('a changed line that looks like a header stays in the file it is in', () => {
  // "-- a/x" removed and "++ b/other" added read exactly like the head of another file.
  const text = change('notes.sql', '@@ -1,2 +1,2 @@\n--- a/notes.sql\n+++ b/other.sql\n-x\n+@@ -9 +9 @@\n') + change('src/b.py', '@@ -1 +1 @@\n-a\n+b\n');
  const files = parseDiff(text);
  assert.deepEqual(files.map((file) => file.path), ['notes.sql', 'src/b.py']);
  assert.deepEqual(linesOf(files[0]), ['--- a/notes.sql', '+++ b/other.sql', '-x', '+@@ -9 +9 @@']);
});

test('new, deleted, moved and binary files are told apart', () => {
  const files = parseDiff([
    'diff --git a/new.txt b/new.txt', 'new file mode 100755', 'index 0000000..1111111', '--- /dev/null', '+++ b/new.txt', '@@ -0,0 +1 @@', '+x',
    'diff --git a/old.txt b/old.txt', 'deleted file mode 100644', 'index 1111111..0000000', '--- a/old.txt', '+++ /dev/null', '@@ -1 +0,0 @@', '-x',
    'diff --git a/from here.txt b/to.txt', 'similarity index 100%', 'rename from from here.txt', 'rename to to.txt',
    'diff --git a/logo.png b/logo.png', 'index 1111111..2222222 100644', 'Binary files a/logo.png and b/logo.png differ', ''].join('\n'));
  assert.deepEqual(files.map((file) => [file.path, file.change, file.binary]), [
    ['new.txt', 'added', false], ['old.txt', 'removed', false], ['to.txt', 'moved', false], ['logo.png', 'changed', true]]);
  assert.equal(files[2].oldPath, 'from here.txt');
  // That a new file can be run is worth seeing.
  assert.deepEqual(files[0].notes, ['new file mode 100755']);
});

test('a changed mode without changed lines is kept in sight', () => {
  const [file] = parseDiff('diff --git a/run.sh b/run.sh\nold mode 100644\nnew mode 100755\n');
  assert.deepEqual([file.path, file.notes], ['run.sh', ['old mode 100644', 'new mode 100755']]);
});

test('names git writes in quotes are read back', () => {
  const [file] = parseDiff('diff --git "a/caf\\303\\251 \\"x\\".txt" "b/caf\\303\\251 \\"x\\".txt"\n--- "a/caf\\303\\251 \\"x\\".txt"\n+++ "b/caf\\303\\251 \\"x\\".txt"\n@@ -1 +1 @@\n-a\n+b\n');
  assert.equal(file.path, 'caf\u00e9 "x".txt');
});

test('a missing newline at the end is said and counts as no line', () => {
  const files = parseDiff(change('a', '@@ -1 +1 @@\n-a\n\\ No newline at end of file\n+b\n\\ No newline at end of file\n') + change('b', '@@ -1 +1 @@\n-a\n+b\n'));
  assert.equal(files.length, 2);
  assert.equal(linesOf(files[0]).length, 4);
});

test('a diff cut in the middle of a hunk shows what is there', () => {
  const [file] = parseDiff(change('a', '@@ -1,40 +1,40 @@\n one\n+tw'));
  assert.deepEqual(linesOf(file), [' one', '+tw']);
});

test('text that is no diff is kept, not dropped', () => {
  const [file] = parseDiff('something odd\n');
  assert.deepEqual(file.notes, ['something odd']);
  assert.deepEqual(parseDiff(''), []);
  assert.deepEqual(parseDiff(undefined), []);
});

test('files that run by themselves are read first', () => {
  const diff = ['a.py', '.github/workflows/ci.yml', 'z.py'].map((path) => change(path, '@@ -1 +1 @@\n-a\n+b\n')).join('');
  const files = filesToRead({ diff, sensitive_paths: ['.github/workflows/ci.yml'], files: [] });
  assert.deepEqual(files.map((file) => [file.path, file.sensitive]), [['.github/workflows/ci.yml', true], ['a.py', false], ['z.py', false]]);
});

test('a file that moved away from a marked name is marked', () => {
  const diff = 'diff --git a/.envrc b/x\nsimilarity index 100%\nrename from .envrc\nrename to x\n';
  assert.equal(filesToRead({ diff, sensitive_paths: ['.envrc'] })[0].sensitive, true);
});

test('a file the diff leaves out is listed as not shown', () => {
  const files = filesToRead({ diff: change('a.py', '@@ -1 +1 @@\n-a\n+b\n'), files: [{ path: 'a.py' }, { path: 'big.txt', added: 9000, removed: 1 }], sensitive_paths: ['.husky/pre-commit'] });
  assert.deepEqual(files.map((file) => [file.path, file.change, file.added]), [['.husky/pre-commit', 'unseen', 0], ['a.py', 'changed', 1], ['big.txt', 'unseen', 9000]]);
});
