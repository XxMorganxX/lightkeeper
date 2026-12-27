import test from 'node:test';
import assert from 'node:assert/strict';
import { createFluid } from '../web/lib/shore/fluid.js';

const size = { width: 610, height: 286 };
const make = () => {
  const fluid = createFluid({ radius: 40 });
  fluid.reset(size);
  return fluid;
};
const run = (fluid, seconds) => {
  for (let t = 0; t < seconds; t += 1 / 30) fluid.step(1 / 30);
};
const stir = (fluid) => {
  for (let x = 200; x < 320; x += 10) fluid.push({ x, y: 143 }, { x: x + 10, y: 143 });
};

test('it_starts_still', () => {
  const fluid = make();
  assert.equal(fluid.stirred(), false);
  assert.deepEqual(fluid.flowAt(300, 143), [0, 0]);
});

test('the_fog_goes_the_way_the_pointer_went', () => {
  const fluid = make();
  stir(fluid);
  run(fluid, 0.1);
  assert.ok(fluid.stirred());
  assert.ok(fluid.flowAt(280, 143)[0] > 30);
});

test('and_flows_back_round_its_sides_as_a_fluid_does', () => {
  const fluid = make();
  for (let x = 200; x < 320; x += 10) fluid.blow(x, 143, 50, 0);
  run(fluid, 0.1);
  assert.ok(fluid.flowAt(270, 40)[0] < -1);
  assert.ok(fluid.flowAt(270, 246)[0] < -1);
});

test('it_comes_to_rest', () => {
  const fluid = make();
  stir(fluid);
  run(fluid, 6);
  assert.equal(fluid.stirred(), false);
  for (let i = 0; i < 12; i += 1) stir(fluid);
  run(fluid, 6);
  assert.equal(fluid.stirred(), false);
});

test('wild_stirring_never_blows_it_up', () => {
  const fluid = make();
  for (let i = 0; i < 400; i += 1) {
    fluid.push({ x: (i * 97) % 610, y: (i * 61) % 286 }, { x: (i * 211) % 610, y: (i * 137) % 286 });
    fluid.step(0.1);
  }
  for (const field of [fluid.bentX, fluid.bentY]) assert.ok(field.every((v) => Math.abs(v) <= 90));
});

test('what_drifts_in_it_is_carried_along', () => {
  const fluid = make();
  const before = new Float32Array(61 * 28);
  const after = new Float32Array(61 * 28);
  for (let j = 10; j < 18; j += 1) for (let i = 22; i < 28; i += 1) before[j * 61 + i] = 1;
  stir(fluid);
  fluid.step(1 / 30);
  fluid.carry(before, after, 61, 28, 0.2);
  const middle = (cells) => {
    let sum = 0;
    let all = 0;
    cells.forEach((v, k) => {
      sum += v * (k % 61);
      all += v;
    });
    return sum / all;
  };
  assert.ok(middle(after) > middle(before) + 0.5);
});
