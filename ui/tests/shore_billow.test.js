import test from 'node:test';
import assert from 'node:assert/strict';
import { BILLOW_TILE as N, makeBillow, makeMist } from '../web/lib/shore/billow.js';

const billow = makeBillow();

test('heights_run_from_0_to_1', () => {
  assert.equal(Math.min(...billow), 0);
  assert.equal(Math.max(...billow), 1);
});

test('the_tile_repeats_without_a_seam', () => {
  const step = (a, b) => Math.abs(billow[a] - billow[b]);
  let inside = 0;
  let seam = 0;
  for (let k = 0; k < N; k += 1) {
    for (let i = 0; i < N - 1; i += 1) inside = Math.max(inside, step(k * N + i, k * N + i + 1), step(i * N + k, (i + 1) * N + k));
    seam = Math.max(seam, step(k * N, k * N + N - 1), step(k, (N - 1) * N + k));
  }
  assert.ok(seam <= inside);
});

test('puffs_are_round_on_top_and_creased_between', () => {
  // How sharply the height bends at each place: creases bend up hard, tops bend down gently.
  let crease = 0;
  let top = 0;
  for (let y = 0; y < N; y += 1)
    for (let x = 1; x < N - 1; x += 1) {
      const bend = billow[y * N + x - 1] + billow[y * N + x + 1] - 2 * billow[y * N + x];
      crease = Math.max(crease, bend);
      top = Math.max(top, -bend);
    }
  assert.ok(crease > top);
});

test('mist_runs_from_0_to_1_and_repeats_without_a_seam', () => {
  const mist = makeMist();
  assert.equal(Math.min(...mist), 0);
  assert.equal(Math.max(...mist), 1);
  let seam = 0;
  for (let k = 0; k < N; k += 1) seam = Math.max(seam, Math.abs(mist[k * N] - mist[k * N + N - 1]), Math.abs(mist[k] - mist[(N - 1) * N + k]));
  assert.ok(seam < 0.12);
});

test('mist_has_no_creases', () => {
  const sharpest = (tile) => {
    let most = 0;
    for (let y = 0; y < N; y += 1) for (let x = 1; x < N - 1; x += 1) most = Math.max(most, Math.abs(tile[y * N + x - 1] + tile[y * N + x + 1] - 2 * tile[y * N + x]));
    return most;
  };
  assert.ok(sharpest(makeMist()) < sharpest(billow) / 3);
});
