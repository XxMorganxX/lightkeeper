import { test } from 'node:test';
import assert from 'node:assert/strict';
import { filmsToPause } from '../web/lib/one_film.js';

const film = (playing, inSight) => ({ playing, inSight });

test('a film on a page behind another is paused and the one in sight plays on', () => {
  const [behind, seen, still] = [film(true, false), film(true, true), film(false, true)];
  assert.deepEqual(filmsToPause([behind, seen, still]), [behind]);
});

test('starting a second film in sight pauses the first', () => {
  const [first, second] = [film(true, true), film(true, true)];
  assert.deepEqual(filmsToPause([first, second], first), [second]);
  assert.deepEqual(filmsToPause([first, second], second), [first]);
});

test('with none in sight every film is paused', () => {
  const behind = film(true, false);
  assert.deepEqual(filmsToPause([behind], behind), [behind]);
});
