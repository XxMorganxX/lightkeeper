import test from 'node:test';
import assert from 'node:assert/strict';

// The fog only needs somewhere to draw; what it works out is what is tested here.
const sheets = [];
let puts = 0;
const canvas = () => ({
  style: {},
  setAttribute() {},
  remove() {},
  getContext() {
    const nothing = () => {};
    return { canvas: this, createImageData: (width, height) => ({ data: new Uint8ClampedArray(width * height * 4) }), putImageData: (picture) => {
        // Each time the mask comes first and then the bank of cloud.
        if ((puts += 1) % 2) sheets.last = picture.data;
        sheets[picture.data.length] = picture.data;
      }, clearRect: nothing, fillRect: nothing, drawImage: nothing, save: nothing, restore: nothing };
  },
});
globalThis.document = { createElement: canvas };
globalThis.window = { devicePixelRatio: 1 };
globalThis.getComputedStyle = () => ({ opacity: '1', getPropertyValue: () => '#fff' });
const { createFog } = await import('../web/lib/shore/fog.js');

const home = { left: 0, right: 221, top: 682, bottom: 840, width: 221 };
const box = { left: 0, right: 610, top: 554, bottom: 840 };
const lamp = { x: 55, y: 176, beam: [-0.3, 0.165] };
const make = () => {
  const fog = createFog({ append() {} }, { wipePixels: 40 });
  fog.rollOut(home, box);
  const run = (seconds, pointer = null) => {
    let most = 0;
    for (let t = 0; t < seconds; t += 0.1) {
      fog.step(0.1, [], 'day', () => {}, pointer, lamp);
      most = Math.max(most, fog.wiped());
    }
    return most;
  };
  return { fog, run };
};

test('fog_that_no_one_touched_never_counts_as_wiped', () => {
  const { run } = make();
  assert.ok(run(3) < 0.02);
});

test('nor_while_it_grows_a_little_at_a_time', () => {
  const { fog, run } = make();
  fog.fadeInAt(fog.startShare());
  for (let reach = 0.37; reach <= 1; reach += 0.15) {
    fog.stopAt(reach);
    assert.ok(run(0.6) < 0.02, `at ${reach}`);
  }
});

test('one_stroke_wipes_some_and_a_sweep_over_all_of_it_wipes_most', () => {
  const { fog, run } = make();
  run(4);
  const stroke = (y) => {
    // Not over the sidebar's own picture, as in the page.
    for (let x = y < 660 ? 0 : 230; x < 600; x += 100) {
      fog.wipe({ x, y }, { x: x + 100, y });
      run(0.1, { x: x + 100, y });
    }
  };
  stroke(700);
  assert.ok(fog.wiped() > 0.05 && fog.wiped() < 0.5, `one stroke wiped ${fog.wiped()}`);
  for (let y = 565; y < 840; y += 40) stroke(y);
  assert.ok(fog.wiped() > 0.7);
});

test('cutting_across_the_page_leaves_the_bank_beyond_the_cut_in_place', () => {
  const { fog, run } = make();
  run(4);
  const cut = () => {
    for (let y = 550; y < 840; y += 40) fog.wipe({ x: 270, y }, { x: 270, y: y + 40 });
    for (let x = 20; x < 270; x += 50) fog.wipe({ x, y: 630 }, { x: x + 50, y: 630 });
  };
  cut();
  run(0.3);
  cut();
  assert.ok(run(2) < 0.5);
  assert.ok(fog.solidAt(270, 700) < 0.1);
  assert.ok(fog.solidAt(410, 700) > 0.9);
});

// How much of the page is covered at a place in the window: the last thing drawn is the bank of cloud.
const coveredAt = (x, y) => {
  const data = sheets[168 * 120 * 4];
  return data[(Math.floor(((y - box.top) / 286) * 120) * 168 + Math.floor((x / 610) * 168)) * 4 + 3] / 255;
};

test('what_a_stroke_cleared_stays_clear_when_the_fog_has_moved_on', () => {
  const { fog, run } = make();
  run(4);
  const way = [560, 520, 480, 440, 400, 360, 320, 280].map((x) => ({ x, y: 700 }));
  assert.ok(way.some(({ x, y }) => coveredAt(x, y) > 0.2));
  for (let k = 1; k < way.length; k++) {
    fog.wipe(way[k - 1], way[k]);
    run(0.1, way[k]);
  }
  run(1.5);
  // The ends of a hole close first, so not where the stroke began.
  way.slice(2).forEach(({ x, y }) => assert.ok(coveredAt(x, y) < 0.1, `at ${x}: ${coveredAt(x, y)}`));
});

test('sent_back_it_goes_completely_and_soon', () => {
  const { fog } = make();
  for (let t = 0; t < 4; t += 0.1) fog.step(0.1, [], 'day', () => {}, null, lamp);
  fog.recede();
  let frames = 0;
  while (fog.step(1 / 30, [], 'day', () => {}, null, lamp)) assert.ok((frames += 1) < 60);
  assert.ok(sheets[168 * 120 * 4].every((v, k) => k % 4 !== 3 || v < 13));
});

// ---------- kept in the sidebar ----------

const column = { left: 0, right: 221, top: 0, bottom: 840 };
const makeColumn = () => {
  const fog = createFog({ append() {} }, { wipePixels: 40, inColumn: true });
  fog.rollOut(home, column);
  return { fog, run: (seconds) => { for (let t = 0; t < seconds; t += 0.1) fog.step(0.1, [], 'day', () => {}, null, lamp); } };
};
/** The share of a row, `up` of the way from the foot to the top, where the scene hides what is under it. */
const filledAt = (up) => {
  const data = sheets.last;
  const row = Math.min(239, Math.floor((1 - up) * 240));
  return Array.from({ length: 60 }, (_, i) => data[(row * 60 + i) * 4 + 3]).filter((v) => v > 128).length / 60;
};

test('a_crosswise_sweep_parts_the_sidebar_locally_and_the_gap_closes_again', () => {
  const { fog, run } = makeColumn();
  fog.fadeInAt(1);
  run(4);
  fog.wipe({ x: -40, y: 520 }, { x: 240, y: 520 });
  const frame = () => {
    fog.step(1 / 30, [], 'day', () => {}, null, lamp);
    assert.ok(filledAt(0.8) > 0.95, 'sky above the cut stays visible');
    assert.ok(filledAt(0.2) > 0.95, 'shore below the cut stays visible');
    assert.ok(fog.wiped() < 0.2, 'only the path counts toward dismissal');
  };
  frame();
  assert.ok(fog.solidAt(110, 520) < 0.1, 'the centre opens immediately');
  const first = fog.wiped();
  for (let i = 1; i < 15; i++) frame();
  assert.ok(fog.wiped() > first, 'the banks ease apart after the stroke');
  for (let i = 15; i < 60; i++) frame();
  assert.ok(fog.solidAt(110, 520) < 0.1);
  run(18);
  assert.ok(fog.solidAt(110, 520) > 0.95);
});

test('in_the_sidebar_the_fog_rises_a_little_at_a_time_and_fills_it_to_the_top', () => {
  const { fog, run } = makeColumn();
  fog.fadeInAt(fog.startShare());
  run(1);
  assert.ok(filledAt(0.05) > 0.9);
  assert.equal(filledAt(0.6), 0);
  fog.stopAt(0.5);
  run(4);
  assert.ok(filledAt(0.3) > 0.9);
  assert.equal(filledAt(0.9), 0);
  fog.stopAt(1);
  run(6);
  for (const up of [0.05, 0.5, 0.9, 0.999]) assert.equal(filledAt(up), 1, `at ${up}`);
});

test('in_the_sidebar_untouched_fog_never_counts_as_wiped_and_goes_completely_when_sent_back', () => {
  const { fog, run } = makeColumn();
  run(5);
  assert.ok(fog.wiped() < 0.02);
  fog.recede();
  let frames = 0;
  while (fog.step(1 / 30, [], 'day', () => {}, null, lamp)) assert.ok((frames += 1) < 60);
});

test('one_loose_sweep_down_the_sidebar_leaves_no_scraps_and_counts_as_enough', () => {
  const { fog } = makeColumn();
  fog.fadeInAt(1);
  for (let t = 0; t < 4; t += 0.1) fog.step(0.1, [], 'day', () => {}, null, lamp);
  let from = { x: 10, y: 40 };
  let most = 0;
  for (let y = 40, k = 0; y < 640; y += 46, k++)
    for (let n = 1; n <= 7; n++) {
      const to = { x: k % 2 ? 215 - (205 * n) / 7 : 10 + (205 * n) / 7, y: y + (46 * n) / 7 };
      fog.wipe(from, to);
      fog.step(1 / 30, [], 'day', () => {}, to, lamp);
      from = to;
      most = Math.max(most, fog.wiped());
    }
  assert.ok(most >= 0.7, `wiped ${most}`);
  for (let y = 100; y < 500; y += 20) for (const x of [8, 110, 190]) assert.ok(fog.solidAt(x, y) < 0.1, `a scrap at ${x}, ${y}: ${fog.solidAt(x, y)}`);
});
