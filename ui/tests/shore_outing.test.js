import { test } from 'node:test';
import assert from 'node:assert/strict';
import { randomFrom } from '../web/lib/shore/brushes.js';
import { createFlock } from '../web/lib/shore/flock.js';
import { harbour } from '../web/lib/shore/harbour.js';
import { headland } from '../web/lib/shore/headland.js';
import { PAGE_DEPTH, wayThrough } from '../web/lib/shore/outing.js';
import { nextBird } from '../web/lib/shore/rotation.js';
import { storm } from '../web/lib/shore/storm.js';

const FRAME = 1 / 60;
const card = { left: 800, right: 1390, top: 180, bottom: 820 };
const inCard = (x, y) => x > card.left && x < card.right && y > card.top && y < card.bottom;
const page = { left: 222, width: 1440, height: 920, cards: [card], isOpen: (x, y) => !inCard(x, y) };

const points = (way) => [...way.first(), ...way.more(), ...way.more()];

test('the_way_goes_both_behind_the_page_and_in_front_and_stays_in_the_window', () => {
  for (let seed = 0; seed < 200; seed++) {
    const first = wayThrough(page, randomFrom(seed)).first();
    assert.ok(first.some(([, , z]) => z < PAGE_DEPTH) && first.some(([, , z]) => z > 1.1));
    points(wayThrough(page, randomFrom(seed))).forEach(([x, y]) => assert.ok(x > page.left && x < 1440 && y > 0 && y < 920, `${x}, ${y}`));
  }
});

test('with_no_room_beside_the_cards_a_bird_still_has_a_way', () => {
  const way = points(wayThrough({ ...page, isOpen: () => false }, randomFrom(3)));
  assert.ok(way.length >= 5 && way.flat().every(Number.isFinite));
});

/** Fly one bird out until it is home, handing it to `look` each frame. Returns its seconds outside. */
function outing(scene, seed, seconds, look = () => {}) {
  const random = randomFrom(seed);
  const flock = createFlock(scene, random, (present) => nextBird('day', present, 0, random));
  for (let i = 0; i < 400; i++) flock.step(FRAME);
  const way = wayThrough(page, random);
  const inPicture = ([x, y, z]) => [x, y - 720, z];
  let bird = null;
  while (!bird) {
    bird = flock.sendOut({
      leave: [204, 48, 0.5],
      points: way.first().map(inPicture),
      more: () => way.more().map(inPicture),
      home: [[204, 44, 0.5], [150, 54, 0]],
      secondsFor: () => seconds,
    });
    flock.step(FRAME);
  }
  let outside = 0;
  let clock = 0;
  while (bird.then === 'home') {
    flock.step(FRAME);
    clock += FRAME;
    if (bird.out) outside += FRAME;
    assert.ok(clock < 150, 'a bird never came home');
    look(bird);
  }
  return { bird, outside };
}

for (const [name, scene] of Object.entries({ headland, storm, harbour })) {
  test(`a_bird_of_the_${name}_flies_out_smoothly_and_comes_home_to_rest`, () => {
    for (let seed = 1; seed <= 25; seed++) {
      let last = null;
      let farthest = 0;
      const { bird } = outing(scene, seed, 13 + (seed % 5) * 9, (b) => {
        if (last) assert.ok(Math.hypot(b.x - last.x, b.y - last.y) < 18, 'a bird jumped');
        assert.ok([b.x, b.y, b.z, b.yaw, b.pitch, b.roll, b.away, b.sag, b.effort].every(Number.isFinite));
        assert.ok(b.x > -60 && b.x < 1500 && b.y > -790 && b.y < 260, `${b.x}, ${b.y}`);
        if (!b.out) assert.ok(b.x < 262, `out of the picture and drawn by nobody, at ${b.x}`);
        farthest = Math.max(farthest, b.x);
        last = { x: b.x, y: b.y };
      });
      assert.ok(farthest > 350, `only got to ${farthest}`);
      assert.equal(bird.out, false);
      assert.equal(bird.then, 'perch');
    }
  });
}

test('a_bird_tires_steadily_and_glides_home_only_once_it_is_spent', () => {
  let tired = 0;
  outing(headland, 4, 20, (b) => {
    if (!b.out) return;
    assert.ok(b.tired >= tired);
    tired = b.tired;
    assert.equal(b.gliding, b.energy === 0);
  });
  assert.equal(tired, 1);
});

test('a_strong_bird_stays_out_longer_than_a_weak_one', () => {
  const mean = (seconds) => [1, 2, 3, 4, 5, 6].reduce((sum, seed) => sum + outing(headland, seed, seconds).outside, 0) / 6;
  assert.ok(mean(50) > mean(14) * 1.6);
});
