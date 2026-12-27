import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fallenBridge } from '../web/lib/shore/fallen_bridge.js';
import { storm } from '../web/lib/shore/storm.js';

/** A canvas context that only notes where, in the picture, each thing drawn is. Soft glows are left out. */
function recorder() {
  const points = [];
  const saved = [];
  let m = [1, 0, 0, 1, 0, 0];
  const times = ([a, b, c, d, e, f]) => {
    const [A, B, C, D, E, F] = m;
    m = [A * a + C * b, B * a + D * b, A * c + C * d, B * c + D * d, A * e + C * f + E, B * e + D * f + F];
  };
  let path = [];
  const add = (x, y) => path.push([m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]]);
  const keep = () => points.push(...path);
  const c = {
    points,
    depth: () => saved.length,
    save: () => saved.push(m),
    restore: () => { m = saved.pop(); },
    translate: (x, y) => times([1, 0, 0, 1, x, y]),
    scale: (x, y) => times([x, 0, 0, y, 0, 0]),
    rotate: (a) => times([Math.cos(a), Math.sin(a), -Math.sin(a), Math.cos(a), 0, 0]),
    beginPath: () => { path = []; },
    closePath() {},
    clip() {},
    moveTo: add,
    lineTo: add,
    quadraticCurveTo: (cx, cy, x, y) => add(x, y),
    fill: keep,
    stroke: keep,
    fillRect() {},
    createRadialGradient: () => ({ addColorStop() {} }),
  };
  return c;
}
const drawn = (look, t) => {
  const c = recorder();
  fallenBridge.still(c, storm.palette[look], look);
  fallenBridge.afloat(c, storm.palette[look], t, look);
  return c;
};

for (const look of ['day', 'night']) {
  test(`the_fallen_bridge_stays_under_the_lamps_beam_by_${look}`, () => {
    const { lamp, beam } = storm.place;
    for (const [x, y] of drawn(look, 3).points.filter(([at]) => at < 232)) {
      const edge = lamp.y + (x - lamp.x + 9) * Math.tan(beam[1]);
      assert.ok(y > edge, `${x.toFixed(1)}, ${y.toFixed(1)} is in the beam, which ends at ${edge.toFixed(1)}`);
    }
  });

  test(`the_fallen_bridge_stands_clear_of_the_lighthouse_by_${look}`, () => {
    const right = Math.max(...storm.place.tower.map(([x]) => x));
    for (const [x] of drawn(look, 3).points) assert.ok(x > right + 15, `x ${x}`);
  });

  test(`drawing_the_fallen_bridge_leaves_the_canvas_as_it_was_by_${look}`, () => {
    assert.equal(drawn(look, 3).depth(), 0);
  });
}

test('only_the_water_moves_round_the_wreck_and_it_moves_little', () => {
  const [a, b] = [drawn('day', 3).points, drawn('day', 3.1).points];
  assert.equal(a.length, b.length);
  a.forEach(([x, y], i) => assert.ok(Math.hypot(x - b[i][0], y - b[i][1]) < 0.6));
});
