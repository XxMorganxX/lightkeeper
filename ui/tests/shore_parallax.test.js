import test from 'node:test';
import assert from 'node:assert/strict';
import { createSky } from '../web/lib/shore/parallax.js';
import { paintWindowSky } from '../web/lib/shore/window_sky.js';

globalThis.document = {
  createElement: () => ({ getContext: () => ({ setTransform() {} }) }),
};

function picture(scale = 1) {
  const sky = createSky({ width: 232, top: -500 }, scale);
  const frame = (time, gaze = { x: 0, y: 0 }) => {
    const copies = [];
    sky.draw({ drawImage: (tile, x, y) => copies.push({ tile, x, y }) }, time, gaze);
    return copies;
  };
  return { sky, frame };
}

test('depth sets both the order of the sky and the speed across it', () => {
  const { sky, frame } = picture();
  let paints = 0;
  for (const z of [-2, -5, -3]) sky.add({ z, top: z * 10, bottom: 0 }, () => paints++);
  const first = frame(0);
  const later = frame(10).filter(({ x }) => x < 0);
  assert.deepEqual(first.map(({ y }) => y), [450, 470, 480]);
  assert.deepEqual(later.map(({ y }) => y), first.map(({ y }) => y));
  const [far, middle, near] = later.map(({ x }) => -x);
  assert.ok(far > 0 && far < middle && middle < near);
  assert.deepEqual(frame(10), frame(10));
  assert.equal(paints, 3, 'only painted when built');
});

test('the next copy enters while the previous one leaves, including the glow across the edge', () => {
  const { sky, frame } = picture(2);
  sky.add({ z: -2, left: -6, right: 238, top: -20, bottom: 50 }, () => {});
  for (const time of [0, 0.01, 70, 5000, 86400]) {
    const copies = frame(time, { x: -3, y: 1 });
    assert.ok(copies[0].x <= 0);
    assert.ok(copies.at(-1).x + copies.at(-1).tile.width >= 464);
    for (let i = 1; i < copies.length; i++) {
      assert.ok(Math.abs(copies[i].x - copies[i - 1].x - 464) < 1e-8);
      assert.equal(copies[i].y, 962);
    }
  }
});

test('the planet and moon pass out of view before they return on the right', () => {
  const { sky, frame } = picture();
  const base = { createLinearGradient: () => ({ addColorStop() {} }), fillRect() {} };
  // Use the actual bounds and depths, skipping the artwork on each tile.
  const layout = { add: (strip) => sky.add(strip, () => {}) };
  paintWindowSky(base, layout, { look: 'day', area: { width: 232, top: -500 }, horizon: 113 });
  const start = frame(0);
  assert.equal(start.length, 2);
  const later = frame(10);
  const [planet, moon] = start.map(({ x }, i) => x - later[i].x);
  assert.ok(moon > planet && planet > 0);
  for (const { tile } of start) {
    let returned = false;
    for (let t = 1; t <= 360; t++) {
      const copies = frame(t).filter((copy) => copy.tile === tile);
      assert.ok(copies.length <= 1);
      if (copies[0]?.x > 228) returned = true;
    }
    assert.ok(returned);
  }
});
