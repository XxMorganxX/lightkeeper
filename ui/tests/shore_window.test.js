import test from 'node:test';
import assert from 'node:assert/strict';

// The rim only needs somewhere to draw; what it draws is what is tested here.
const drawn = {};
globalThis.document = {
  createElement: () => ({
    style: {},
    setAttribute() {},
    getContext: () => ({
      createImageData: (width, height) => ({ width, height, data: new Uint8ClampedArray(width * height * 4) }),
      putImageData: (picture) => Object.assign(drawn, picture),
    }),
  }),
};
const { createWindowFog, cutRound, outsideOpening } = await import('../web/lib/shore/window_fog.js');
const { areaBox, columnArea, opensAt, sceneInWindow, topOfView } = await import('../web/lib/shore/extent.js');

const CELL = 4;
const place = { left: 0, right: 221, top: 700, bottom: 859 };
/** How solid the rim is `x` from the left and `up` from the foot of the shore, in pixels, from 0 to 255. */
function rim(look, box = place, more = {}, seconds = 0) {
  createWindowFog({ append() {} }).step(seconds, look, box, more);
  const { width, height, data } = drawn;
  const at = (x, up) => data[((height - 1 - Math.floor(up / CELL)) * width + Math.min(width - 1, Math.floor(x / CELL))) * 4 + 3];
  const most = (points) => Math.max(...points.map(([x, up]) => at(x, up)));
  return { at, most, width, height };
}
const along = (from, to, point) => Array.from({ length: Math.ceil((to - from) / CELL) }, (_, i) => point(from + i * CELL));

for (const look of ['day', 'night']) {
  test(`fog_only_traces_the_top_and_right_of_the_opening_by_${look}`, () => {
    const { most } = rim(look);
    assert.equal(most(along(0, 170, (x) => [x, 2])), 0, 'foot');
    assert.ok(most(along(60, 160, (x) => [x, 150])) > 90, 'top');
    assert.equal(most(along(0, 110, (up) => [2, up])), 0, 'left');
    assert.ok(most(along(50, 110, (up) => [210, up])) > 90, 'right');
  });

  test(`clouds_drift_along_both_banks_by_${look}`, () => {
    const sample = (seconds) => {
      const { at } = rim(look, place, {}, seconds);
      return { top: along(10, 160, (x) => at(x, 150)), right: along(10, 110, (up) => at(210, up)) };
    };
    const start = sample(0);
    const later = sample(20);
    assert.notDeepEqual(later.top, start.top);
    assert.notDeepEqual(later.right, start.right);
  });

  test(`the_middle_of_the_window_is_clear_by_${look}`, () => {
    assert.equal(rim(look).most(along(80, 140, (x) => [x, 80])), 0);
  });

  test(`nothing_is_drawn_at_the_edge_beside_the_page_by_${look}`, () => {
    for (const [raised, lean] of [[0, 0], [0, -3.5], [300, 3.5], [700, 0]]) {
      const { most } = rim(look, place, { raised, lean });
      assert.equal(most(along(0, 159 + raised, (up) => [220, up])), 0, `right, raised ${raised}`);
    }
  });
}

test('as_the_fog_grows_the_right_edge_goes_up_with_it_and_the_top_gives_way_to_its_front', () => {
  const { most } = rim('night', place, { raised: 400 });
  assert.equal(most(along(300, 420, (up) => [15, up])), 0, 'left');
  assert.ok(most(along(300, 420, (up) => [206, up])) > 90, 'right');
  assert.equal(most(along(60, 160, (x) => [x, 150])), 0, 'where the top was');
  assert.equal(most(along(60, 160, (x) => [x, 555])), 0, 'at the front');
});

test('where_the_scene_is_swept_away_the_rim_goes_with_it', () => {
  const { most } = rim('night', place, { raised: 400, solidAt: (x, y) => (y < 500 ? 0 : 1) });
  assert.equal(most(along(364, 500, (up) => [210, up])), 0, 'swept');
  assert.ok(most(along(200, 340, (up) => [210, up])) > 90, 'not swept');
  assert.ok(most(along(50, 110, (up) => [210, up])) > 90, 'the window itself');
});

test('in_a_low_place_most_of_the_height_is_still_picture', () => {
  const { at } = rim('day', { ...place, top: 790 });
  const clear = along(0, 69, (up) => at(110, up)).filter((solid) => solid < 128).length * CELL;
  assert.ok(clear > 69 * 0.4, `${clear} pixels`);
});

test('the_opening_is_round_at_its_corners', () => {
  const opening = { width: 200, height: 130, round: 60 };
  assert.ok(outsideOpening({ x: 2, y: 2 }, opening) > 15);
  assert.equal(outsideOpening({ x: 100, y: 0 }, opening), 0);
  assert.equal(outsideOpening({ x: 0, y: 65 }, opening), 0);
  assert.ok(outsideOpening({ x: 100, y: 65 }, opening) < -50);
});

test('the_picture_is_never_cut_rounder_than_its_place_allows', () => {
  assert.equal(cutRound(60), 30);
  assert.equal(cutRound(159), 42);
});

test('with_room_for_it_the_scene_is_as_wide_as_the_sidebar', () => {
  assert.deepEqual(sceneInWindow({ width: 232, height: 166 }), { size: 1, sunk: 0 });
  assert.deepEqual(sceneInWindow({ width: 0, height: 0 }), { size: 1, sunk: 0 });
});

test('in_a_lower_place_it_is_smaller_so_that_the_whole_lighthouse_shows', () => {
  let before = 1;
  for (const height of [150, 120, 90, 70]) {
    const { size, sunk } = sceneInWindow({ width: 232, height });
    assert.ok(size < before, `${height}: smaller`);
    // What is left out is at the foot, never at the top where the lamp is.
    assert.ok(sunk >= 0 && Math.abs(166 * size - sunk - height) < 0.01, `${height}: its top at the top`);
    assert.ok(sunk / (166 * size) < 0.2, `${height}: little of its foot is left out`);
    before = size;
  }
});

test('a_smaller_scene_still_fills_the_sidebar_with_more_of_the_world', () => {
  const home = { left: 0, right: 232, top: 700, bottom: 800, width: 116 };
  const area = columnArea(home);
  assert.equal(area.width, 464);
  const box = areaBox(home, area);
  assert.equal(box.right, 232);
  assert.ok(Math.abs(box.top) < 0.01);
});

test('a_place_higher_than_the_scene_shows_more_sky_and_the_scene_no_larger', () => {
  const place = { width: 232, height: 266 };
  assert.deepEqual(sceneInWindow(place), { size: 1, sunk: 0 });
  assert.equal(topOfView(place, sceneInWindow(place)), -100);
});

test('a_place_no_higher_than_the_scene_shows_no_sky_above_it', () => {
  for (const height of [166, 120, 70]) {
    const place = { width: 232, height };
    assert.ok(Math.abs(topOfView(place, sceneInWindow(place))) < 0.01, `${height}`);
  }
  assert.equal(topOfView({ width: 0, height: 0 }, { size: 1, sunk: 0 }), 0);
});

test('a_place_too_low_for_a_picture_stays_shut', () => {
  assert.equal(opensAt(30), false);
  assert.equal(opensAt(69), true);
});

test('hiding the sidebar during a resize skips the zero-width canvas and resumes when visible', () => {
  const edge = createWindowFog({ append() {} });
  edge.draw('day', place);
  const before = drawn.data;
  edge.draw('day', { left: 0, top: 0, right: 0, bottom: 0 });
  assert.equal(drawn.data, before);
  edge.draw('day', place);
  assert.notEqual(drawn.data, before);
});
