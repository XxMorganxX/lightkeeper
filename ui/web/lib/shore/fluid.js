// How the fog moves: a small incompressible fluid on a coarse grid. The pointer and the
// fog's own coming and going push it; it curls, flows back round the sides, and comes to rest. What
// it gives fog.js is how far the fog has been carried from where it would hang. Numbers only, and
// few of them: the grid is far coarser than the fog, whose detail comes from its own texture.
const PRESSURE_ROUNDS = 10;
const PUSH = 5; // Pixels a second given to the fog for each pixel the pointer moves.
const WAKE = 1.1; // Of that push, how much goes sideways, first one way and then the other.
const FASTEST = 320;
const SLOWS = 1.9; // Share of its speed lost each second, as a rate.
const CURL = 3; // Puts back the small eddies that a coarse grid smooths away. From about 5 they feed themselves and never rest.
const RETURNS = 0.42; // How fast carried fog drifts back to its place, as a rate.
const FARTHEST = 90; // Pixels it can be carried.
const REST = 3; // Slower than this everywhere, it is still.
const EDDIES = [
  // Slow eddies that never stop: waves across and up, how each moves, and speed in pixels a second.
  { across: 2.6, up: 1.7, east: 0.21, north: 0.13, speed: 9 },
  { across: 5.3, up: 3.9, east: -0.34, north: 0.27, speed: 6 },
];

const clamp = (v, low, high) => (v < low ? low : v > high ? high : v);

/** `radius` is the reach of the pointer's push, in the pixels the size is given in. */
export function createFluid({ radius, columns: COLUMNS = 56, rows: ROWS = 40 }) {
  const field = () => new Float32Array(COLUMNS * ROWS);
  let [vx, vy, bentX, bentY, nextA, nextB] = Array.from({ length: 6 }, field);
  const [pressure, spread, spin] = Array.from({ length: 3 }, field);
  let wide = 1; // A cell, in pixels.
  let high = 1;
  let fastest = 0;
  let time = 0;
  let travelled = 0; // By the pointer, for the eddies it leaves behind on each side in turn.

  /** Follow the flow back to where what is here now came from, and take what was there. */
  function carryInto(from, to, columns, rows, seconds, share = 1) {
    const cellWide = (COLUMNS * wide) / columns;
    const cellHigh = (ROWS * high) / rows;
    const same = columns === COLUMNS && rows === ROWS;
    for (let j = 0, k = 0; j < rows; j++)
      for (let i = 0; i < columns; i++, k++) {
        const speedX = same ? vx[k] : sample(vx, COLUMNS, ROWS, ((i + 0.5) * COLUMNS) / columns - 0.5, ((j + 0.5) * ROWS) / rows - 0.5);
        const speedY = same ? vy[k] : sample(vy, COLUMNS, ROWS, ((i + 0.5) * COLUMNS) / columns - 0.5, ((j + 0.5) * ROWS) / rows - 0.5);
        to[k] = sample(from, columns, rows, i - (speedX * seconds * share) / cellWide, j - (speedY * seconds * share) / cellHigh);
      }
  }

  /** Make the flow go round and not pile up: take away whatever would squeeze it. */
  function project() {
    const ax = 1 / (wide * wide);
    const ay = 1 / (high * high);
    const all = 1 / (2 * (ax + ay));
    for (let j = 1; j < ROWS - 1; j++)
      for (let i = 1, k = j * COLUMNS + 1; i < COLUMNS - 1; i++, k++)
        spread[k] = (vx[k + 1] - vx[k - 1]) / (2 * wide) + (vy[k + COLUMNS] - vy[k - COLUMNS]) / (2 * high);
    // Starts from the last answer, which is nearly right, so a few rounds are enough.
    for (let round = 0; round < PRESSURE_ROUNDS; round++)
      for (let j = 1; j < ROWS - 1; j++)
        for (let i = 1, k = j * COLUMNS + 1; i < COLUMNS - 1; i++, k++)
          pressure[k] = ((pressure[k - 1] + pressure[k + 1]) * ax + (pressure[k - COLUMNS] + pressure[k + COLUMNS]) * ay - spread[k]) * all;
    for (let j = 1; j < ROWS - 1; j++)
      for (let i = 1, k = j * COLUMNS + 1; i < COLUMNS - 1; i++, k++) {
        vx[k] -= (pressure[k + 1] - pressure[k - 1]) / (2 * wide);
        vy[k] -= (pressure[k + COLUMNS] - pressure[k - COLUMNS]) / (2 * high);
      }
  }

  function curl(seconds) {
    for (let j = 1; j < ROWS - 1; j++)
      for (let i = 1, k = j * COLUMNS + 1; i < COLUMNS - 1; i++, k++)
        spin[k] = (vy[k + 1] - vy[k - 1]) / (2 * wide) - (vx[k + COLUMNS] - vx[k - COLUMNS]) / (2 * high);
    for (let j = 2; j < ROWS - 2; j++)
      for (let i = 2, k = j * COLUMNS + 2; i < COLUMNS - 2; i++, k++) {
        const gx = Math.abs(spin[k + 1]) - Math.abs(spin[k - 1]);
        const gy = Math.abs(spin[k + COLUMNS]) - Math.abs(spin[k - COLUMNS]);
        const by = (CURL * wide * spin[k] * seconds) / (Math.sqrt(gx * gx + gy * gy) + 1e-3);
        vx[k] += gy * by;
        vy[k] -= gx * by;
      }
  }

  /** The eddies that are always there. They move the fog and not what the pointer has wiped. */
  function drift(seconds) {
    EDDIES.forEach(({ across, up, east, north, speed }) => {
      const wave = (n, waves, turn) => Array.from({ length: n }, (_, i) => ((i + 0.5) / n) * waves * Math.PI + turn);
      const xs = wave(COLUMNS, across, time * east);
      const ys = wave(ROWS, up, time * north);
      const [sinX, cosX, sinY, cosY] = [xs.map(Math.sin), xs.map(Math.cos), ys.map(Math.sin), ys.map(Math.cos)];
      const by = speed * seconds;
      const lean = (up * COLUMNS * wide) / (across * ROWS * high); // So that they go round and do not squeeze.
      for (let j = 0, k = 0; j < ROWS; j++)
        for (let i = 0; i < COLUMNS; i++, k++) {
          bentX[k] += sinX[i] * cosY[j] * by * Math.min(1, lean);
          bentY[k] -= cosX[i] * sinY[j] * by * Math.min(1, 1 / lean);
        }
    });
  }

  return {
    columns: COLUMNS,
    rows: ROWS,
    /** How far the fog in each cell has been carried, in pixels. */
    get bentX() {
      return bentX;
    },
    get bentY() {
      return bentY;
    },
    stirred: () => fastest > REST,
    reset({ width, height }) {
      wide = width / COLUMNS;
      high = height / ROWS;
      [vx, vy, bentX, bentY, pressure].forEach((f) => f.fill(0));
      fastest = 0;
    },
    /** The pointer went from one `{ x, y }` to another. */
    push(from, to) {
      const dx = to.x - from.x;
      const dy = to.y - from.y;
      const length = Math.hypot(dx, dy);
      const steps = Math.min(40, Math.ceil(length / (radius / 2)));
      for (let s = 0; s < steps; s++) {
        const x = from.x + (dx * (s + 0.5)) / steps;
        const y = from.y + (dy * (s + 0.5)) / steps;
        travelled += length / steps;
        const side = Math.sin((travelled / radius) * 1.9) * WAKE;
        this.blow(x, y, ((dx - dy * side) / steps) * PUSH, ((dy + dx * side) / steps) * PUSH);
      }
    },
    /** Give the fog around a place some speed, in pixels a second. */
    blow(x, y, speedX, speedY) {
      const [left, right] = [x - radius, x + radius].map((v) => clamp(Math.round(v / wide), 0, COLUMNS));
      const [top, bottom] = [y - radius, y + radius].map((v) => clamp(Math.round(v / high), 0, ROWS));
      for (let j = top; j < bottom; j++)
        for (let i = left; i < right; i++) {
          const near = 1 - (((i + 0.5) * wide - x) ** 2 + ((j + 0.5) * high - y) ** 2) / radius ** 2;
          if (near <= 0) continue;
          const k = j * COLUMNS + i;
          vx[k] = clamp(vx[k] + speedX * near, -FASTEST, FASTEST);
          vy[k] = clamp(vy[k] + speedY * near, -FASTEST, FASTEST);
        }
      fastest = Math.max(fastest, Math.abs(speedX), Math.abs(speedY), REST * 2);
    },
    step(seconds) {
      time += seconds;
      if (fastest > REST) {
        curl(seconds);
        project();
        carryInto(vx, nextA, COLUMNS, ROWS, seconds);
        carryInto(vy, nextB, COLUMNS, ROWS, seconds);
        [vx, vy, nextA, nextB] = [nextA, nextB, vx, vy];
        carryInto(bentX, nextA, COLUMNS, ROWS, seconds);
        carryInto(bentY, nextB, COLUMNS, ROWS, seconds);
        [bentX, bentY, nextA, nextB] = [nextA, nextB, bentX, bentY];
        const kept = Math.exp(-SLOWS * seconds);
        fastest = 0;
        for (let k = 0; k < vx.length; k++) {
          vx[k] = clamp(vx[k] * kept, -FASTEST, FASTEST);
          vy[k] = clamp(vy[k] * kept, -FASTEST, FASTEST);
          bentX[k] += vx[k] * seconds;
          bentY[k] += vy[k] * seconds;
          fastest = Math.max(fastest, Math.abs(vx[k]), Math.abs(vy[k]));
        }
        if (fastest <= REST) [vx, vy, pressure].forEach((f) => f.fill(0));
      }
      drift(seconds);
      const stay = Math.exp(-RETURNS * seconds);
      for (let k = 0; k < bentX.length; k++) {
        bentX[k] = clamp(bentX[k] * stay, -FARTHEST, FARTHEST);
        bentY[k] = clamp(bentY[k] * stay, -FARTHEST, FARTHEST);
      }
    },
    /** Carry something else along, on a grid of its own: `share` is how readily it goes. */
    carry(from, to, columns, rows, seconds, share = 1) {
      carryInto(from, to, columns, rows, seconds, share);
    },
    flowAt: (x, y) => [vx, vy].map((f) => sample(f, COLUMNS, ROWS, x / wide - 0.5, y / high - 0.5)),
  };
}

/** A grid's value between its cells, smooth, and the edge's own past the edge. */
export function sample(cells, columns, rows, x, y) {
  x = clamp(x, 0, columns - 1.001);
  y = clamp(y, 0, rows - 1.001);
  const i = x | 0;
  const j = y | 0;
  const u = x - i;
  const v = y - j;
  const k = j * columns + i;
  return (cells[k] * (1 - u) + cells[k + 1] * u) * (1 - v) + (cells[k + columns] * (1 - u) + cells[k + columns + 1] * u) * v;
}
