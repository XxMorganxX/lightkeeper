// The shape of a track on Flow's chart, and the voyages along it (lib/flow_route.js, lib/flow_motion.js).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';
import { HEIGHT, curvesOf, gapFor, moorings, pathOf, pointAt, stationsOf, voyage } from '../web/lib/flow_route.js';
import { lasts, placesAlong } from '../web/lib/flow_motion.js';
import { TRACKS } from '../web/lib/run_flow.js';

const [CODE] = TRACKS;
const near = (a, b) => assert.ok(Math.hypot(a[0] - b[0], a[1] - b[1]) < 0.01, `${a} is not ${b}`);

test('there_is_a_way_into_every_step_and_back_where_the_graph_goes_back', () => {
  const curves = curvesOf(CODE, 900);
  assert.deepEqual([...curves.keys()], ['line>understand', 'understand>cross_check', 'cross_check>implement', 'implement>verify', 'verify>end', 'cross_check>understand', 'verify>implement']);
  for (const curve of curves.values()) assert.doesNotMatch(pathOf(curve), /NaN|undefined/);
});

test('all_of_it_is_on_the_chart_at_any_width', () => {
  for (const width of [280, 640, 868, 2000]) for (const track of TRACKS) {
    for (const [way, curve] of curvesOf(track, width)) for (let t = 0; t <= 1; t += 0.05) {
      const [x, y] = pointAt(curve, t);
      assert.ok(y > 40 && y < HEIGHT && x <= width && (x >= 0 || way.startsWith('line>')), `${way} at ${width}`);
    }
  }
});

test('a_step_lies_over_the_middle_of_its_column', () => {
  const css = fs.readFileSync(fileURLToPath(new URL('../web/flow.css', import.meta.url)), 'utf8');
  assert.equal(Number(/--gap: (\d+)px/.exec(css)[1]), gapFor(900));
  const { stations } = stationsOf(CODE, 900);
  const column = (900 - 34 * 4) / 5;
  assert.deepEqual(stations.map((one) => Math.round(one.x)), [0, 1, 2, 3, 4].map((i) => Math.round(column / 2 + i * (column + 34))));
});

test('a_voyage_goes_the_way_there_is_and_through_steps_that_were_missed', () => {
  assert.equal(voyage(CODE, 900, 'verify', 'implement').length, 1);
  assert.equal(voyage(CODE, 900, 'line', 'implement').length, 3);
  assert.equal(voyage(CODE, 900, 'verify', 'understand'), null); // the graph has no such way: the boat is simply there
  assert.ok(lasts(voyage(CODE, 900, 'line', 'end')) <= 5200);
});

test('a_boat_leaves_from_where_it_lay_and_ends_where_it_will_lie', () => {
  const places = placesAlong(voyage(CODE, 900, 'understand', 'implement'), [80, 90], [470, 60]);
  near(places[0], [80, 90]);
  near(places.at(-1), [470, 60]);
  assert.ok(places.every(([x], i) => i === 0 || x >= places[i - 1][0] - 1), 'it never turns round on the way');
});

test('boats_of_one_step_lie_apart_and_only_as_many_as_fit', () => {
  const places = moorings(40, 180);
  assert.equal(new Set(places.map((one) => `${one.x},${one.y}`)).size, places.length);
  assert.ok(places.length < 40 && places.every((one) => Math.abs(one.x) <= 90));
  assert.deepEqual(moorings(1, 60), [{ x: 0, y: 0 }]);
  assert.deepEqual(moorings(0, 180), []);
});
