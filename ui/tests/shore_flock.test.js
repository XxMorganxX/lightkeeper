import { test } from 'node:test';
import assert from 'node:assert/strict';
import { randomFrom } from '../web/lib/shore/brushes.js';
import { createFlock } from '../web/lib/shore/flock.js';
import { harbour } from '../web/lib/shore/harbour.js';
import { headland } from '../web/lib/shore/headland.js';
import { nextBird } from '../web/lib/shore/rotation.js';
import { storm } from '../web/lib/shore/storm.js';

const FRAME = 1 / 30;
const airborne = (bird) => bird.state === 'fly' || bird.state === 'dive';

/** Run a scene's birds for some minutes, handing every bird to `look` on every frame. */
function watch(scene, minutes, look) {
  const random = randomFrom(7);
  const flock = createFlock(scene, random, (present) => nextBird('day', present, 0, random));
  for (let frame = 0; frame < minutes * 60 * 30; frame++) {
    flock.step(FRAME);
    flock.birds.forEach((bird) => look(bird, flock));
  }
}

for (const [name, scene] of Object.entries({ headland, storm, harbour })) {
  test(`in_the_${name}_birds_fly_smoothly_stay_near_and_come_down`, () => {
    const before = new Map();
    const seen = new Set();
    watch(scene, 10, (bird) => {
      seen.add(bird.state);
      const last = before.get(bird.id);
      if (airborne(bird)) {
        assert.ok(bird.x > -45 && bird.x < 277 && bird.y > -15 && bird.y < 160 && Math.abs(bird.z) < 1.4, `${bird.x}, ${bird.y}, ${bird.z}`);
        assert.ok([bird.yaw, bird.pitch, bird.roll, bird.fold, bird.beat].every(Number.isFinite));
        if (last && last.airborne) assert.ok(Math.hypot(bird.x - last.x, bird.y - last.y) < 6, 'a bird jumped');
      }
      before.set(bird.id, { x: bird.x, y: bird.y, airborne: airborne(bird) });
    });
    assert.deepEqual([...seen].sort(), ['away', 'dive', 'float', 'fly', 'perch', 'under']);
  });
}

test('no_two_birds_in_the_air_or_at_rest_are_the_same_kind', () => {
  watch(headland, 10, (bird, flock) => {
    const kinds = flock.birds.filter((other) => other.state !== 'away').map((other) => other.species);
    assert.equal(new Set(kinds).size, kinds.length);
  });
});

test('with_more_of_the_world_in_view_birds_wander_over_it_smoothly_and_go_home_after', () => {
  for (const scene of [headland, storm, harbour]) {
    const random = randomFrom(11);
    const flock = createFlock(scene, random, (present) => nextBird('day', present, 0, random));
    const before = new Map();
    let furthest = 0;
    const run = (minutes, look) => {
      for (let frame = 0; frame < minutes * 60 * 30; frame++) {
        flock.step(FRAME);
        flock.birds.forEach((bird) => {
          const last = before.get(bird.id);
          if (airborne(bird) && last?.airborne) assert.ok(Math.hypot(bird.x - last.x, bird.y - last.y) < 6, 'a bird jumped');
          before.set(bird.id, { x: bird.x, y: bird.y, airborne: airborne(bird) });
          look(bird);
        });
      }
    };
    flock.roam(640);
    run(10, (bird) => {
      if (airborne(bird)) {
        assert.ok(bird.x > -60 && bird.x < 690 && bird.y > -100 && bird.y < 160, `${bird.x}, ${bird.y}`);
        furthest = Math.max(furthest, bird.x);
      }
    });
    assert.ok(furthest > 450, `only as far as ${furthest}`);
    flock.roam(232);
    run(2, () => {});
    run(5, (bird) => assert.ok(!airborne(bird) || bird.x < 290, `still out at ${bird.x}`));
  }
});
