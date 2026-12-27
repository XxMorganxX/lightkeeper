// The birds are simulated, not looped: they choose figures, fly them, fish, float and rest.
// Nothing here draws, so all of it runs without a page.

import { SPECIES } from './birds.js';
import { TAU, clamp, smooth } from './brushes.js';
const HOME = 232; // The width of the sidebar's part of the picture.

// Birds fly curves in three dimensions. `x` and `y` are places in the picture; `z` runs from -1,
// far out by the mountain, to 1, close to us. Depth sets a bird's size and how fast it seems to go.
const DEEP = 62; // How many picture units one step of depth is worth, for speed and heading.
const OUTING_SPEED = 125; // Out over the page there is much more air to cross.
const GLIDE_SPEED = 98;
export const sizeAt = (z) => Math.exp(z * 0.78);
const turnTo = (a, b, t) => {
  let d = (b - a) % TAU;
  if (d > Math.PI) d -= TAU;
  if (d < -Math.PI) d += TAU;
  return a + d * t;
};
const length = (v) => Math.hypot(...v);

/**
 * The birds of one scene. `choose(present)` names the species of a bird as it flies in, given the
 * species already here.
 */
export function createFlock(style, rand, choose) {
  const { lamp: LAMP, horizon, sea, perches } = style.place;
  const top = LAMP.y - 50.5;
  const cfg = style.birds;
  let W = HOME; // How wide the picture is now.
  const ripples = [];
  const drops = [];
  const between = (a, b) => a + rand() * (b - a);
  const either = () => (rand() < 0.5 ? 1 : -1);
  const birds = Array.from({ length: cfg.count }, (_, i) => ({
    id: i,
    seed: rand() * 9,
    size: cfg.size * between(0.88, 1.1),
    clock: rand() * 9,
    state: 'away',
    species: null,
    wait: i * 2.4 + 0.4,
    x: -20,
    y: 40,
    z: 0,
    v: [cfg.speed, 0, 0],
    speed: cfg.speed,
    face: 1,
    yaw: 0,
    pitch: 0,
    roll: 0,
    spread: 0,
    beat: rand() * 6,
    effort: 1,
    fold: 0,
    route: null,
    then: null,
    out: false, // Beyond the picture, where the page draws it (outing.js).
    away: 0, // How far from home it is, 0 to 1.
    energy: 1, // What is left of its strength on this outing.
    tired: 0,
    gliding: false, // Spent, and coming home on still wings.
    sag: 0, // How far it sinks between its strokes when tired, in picture units.
    step: Math.floor(rand() * cfg.plans.length),
  }));
  const waterSpot = () => {
    let x = between(...sea.x);
    const y = between(...sea.y);
    const s = sea.shy;
    if (s && y > s[2] && x > s[0] && x < s[1]) x = between(sea.x[0], s[0]);
    return [x, y];
  };
  const splash = (x, y, n) => {
    ripples.push({ x, y, age: 0 }, { x, y, age: -0.35 }, { x, y, age: -0.75 });
    for (let i = 0; i < n; i++) drops.push({ x, y, y0: y, vx: between(-13, 13), vy: between(-34, -14), age: 0 });
  };
  const freePerch = () => {
    const open = perches.filter(([x, y]) => !birds.some((o) => o.perch && o.perch[0] === x && o.perch[1] === y));
    return open[Math.floor(rand() * open.length)];
  };

  /**
   * Lay a smooth curve from where the bird is, starting the way it is already going, through every
   * point. A point is [x, y, z], and may carry the direction to pass it in.
   */
  function fly(b, points) {
    const here = [b.x, b.y, b.z * DEEP];
    const way = b.v.map((v) => v / (length(b.v) || 1));
    const list = points.map(([x, y, z = 0, heading]) => ({ at: [x, y, z * DEEP], heading }));
    while (list.length > 1 && !list[0].heading && length(list[0].at.map((v, i) => v - here[i])) < 26) list.shift(); // Too close to turn for.
    const ahead = list[0].at.map((v, i) => v - here[i]);
    const far = length(ahead) || 1;
    const facing = way.reduce((sum, v, i) => sum + (v * ahead[i]) / far, 0);
    if (facing < -0.1 && far > 12) {
      // Wheel round through depth instead of flipping over.
      const side = b.z > 0.1 ? -1 : b.z < -0.4 ? 1 : either();
      list.unshift({
        at: [
          b.out ? here[0] + way[0] * 60 + ahead[0] * 0.15 : clamp(here[0] + way[0] * 27 + ahead[0] * 0.15, -28, W + 28),
          b.out ? here[1] + between(6, 24) : clamp(here[1] + between(-9, 3), 14, 104),
          here[2] + side * between(0.42, 0.65) * DEEP,
        ],
      });
    }
    const at = [here, ...list.map((q) => q.at)];
    const gaps = list.map((_, i) => length(at[i + 1].map((v, k) => v - at[i][k])) || 1);
    const tangents = at.map((p, i) => {
      const set = i === 0 ? way : list[i - 1].heading;
      if (set) {
        const n = length(set) || 1;
        return set.map((v) => v / n);
      }
      const [a, z] = [at[Math.max(0, i - 1)], at[Math.min(at.length - 1, i + 1)]];
      const t = z.map((v, k) => v - a[k]);
      const n = length(t) || 1;
      return t.map((v) => v / n);
    });
    b.route = { at, gaps, tangents, i: 0, u: 0 };
  }
  /** Move along the curve and say how much of it is left. */
  function follow(b, distance) {
    const r = b.route;
    let left = distance;
    for (let guard = 0; guard < 8; guard++) {
      const { i, u } = r;
      const [p, q, m, n, g] = [r.at[i], r.at[i + 1], r.tangents[i], r.tangents[i + 1], r.gaps[i]];
      const slope = p.map((v, k) => (6 * u * u - 6 * u) * (v - q[k]) + ((3 * u * u - 4 * u + 1) * m[k] + (3 * u * u - 2 * u) * n[k]) * g);
      const fast = Math.max(length(slope), g * 0.25);
      const to = u + left / fast;
      const t = Math.min(1, to);
      const t2 = t * t;
      const t3 = t2 * t;
      const place = p.map((v, k) => (2 * t3 - 3 * t2 + 1) * v + (t3 - 2 * t2 + t) * m[k] * g + (-2 * t3 + 3 * t2) * q[k] + (t3 - t2) * n[k] * g);
      if (length(slope) > 0.01) b.way = slope.map((v) => v / length(slope));
      b.x = place[0];
      b.y = place[1];
      b.z = place[2] / DEEP;
      r.u = t;
      if (to < 1) break;
      if (i + 1 >= r.gaps.length) return 0;
      left = (to - 1) * fast;
      r.i += 1;
      r.u = 0;
    }
    return r.gaps[r.i] * (1 - r.u) + r.gaps.slice(r.i + 1).reduce((sum, g) => sum + g, 0);
  }

  // Each plan is a figure in the air. Chance bends every one, so none is flown the same way twice.
  const FIGURES = {
    /** Out across the wider world and back towards the light, high or low, near or far. */
    wander(b) {
      const s = b.x < W * 0.5 ? 1 : -1;
      const x = (u) => (s > 0 ? HOME * 0.8 + u * (W * 0.86 - HOME * 0.8) : W * 0.86 - u * (W * 0.86 - HOME * 0.6));
      const y = between(-20, 70);
      return [0.15, 0.5, 0.85, 1].map((u, i) => [x(u), clamp(y + between(-26, 26), -48, 88), Math.sin(i * 1.7 + y) * 0.55]);
    },
    /** Out of the distance, through the beam, and up past us. */
    beam(b) {
      const s = b.x < 120 ? 1 : -1;
      const y = between(36, 56) + top;
      const deep = either();
      return s > 0
        ? [
            [96, y + 4, deep * 0.2],
            [between(126, 146), y - 4, 0],
            [between(172, 190), y + 8, -deep * 0.55],
            [between(196, 212), y - 12, -deep * 0.2],
            [between(150, 172), 26, deep * 0.6],
          ]
        : [
            [between(188, 206), y - 8, -deep * 0.6],
            [between(140, 158), y + 3, 0],
            [between(100, 114), y - 2, deep * 0.35],
            [between(82, 94), 24, deep * 0.7],
            [between(118, 140), 20, -deep * 0.2],
          ];
    },
    /** Wind round the lighthouse: in front of the lamp, then away behind it. */
    lamp(b) {
      const s = b.x < LAMP.x ? 1 : -1;
      const turns = rand() < 0.4 ? 2 : 1;
      const n = turns * 6 + 1;
      const drop = between(-14, 16);
      const wide = between(24, 31);
      return Array.from({ length: n }, (_, i) => {
        const a = (i / 6) * TAU;
        return [LAMP.x - s * Math.cos(a) * wide, LAMP.y + 3 - drop * (i / n - 0.5) * 1.6 + Math.sin(a) * 5, Math.sin(a) * 0.62];
      });
    },
    /** Fall, skim the waves right in front of us, then climb and turn over the sea. */
    skim() {
      const s = either();
      const x = (v) => (s > 0 ? v : 372 - v);
      const wave = horizon + between(0, 6);
      return [
        [x(150), between(26, 40), -0.3],
        [x(150 + 6), 88, 0.25],
        [x(178), wave, 0.72, [s, 0.05, 0.1]],
        [x(206), wave - 12, 0.5],
        [x(214), 62, -0.1],
        [x(182), 30, -0.55],
      ];
    },
    /** A lazy eight: big and near on one side, small and far on the other. */
    eight() {
      const cx = between(142, 160);
      const cy = between(48, 60);
      const s = either();
      const lead = either();
      return Array.from({ length: 9 }, (_, i) => {
        const a = (i / 8) * TAU;
        return [cx + s * Math.sin(a) * 50, cy - Math.sin(a * 2) * 17, lead * Math.cos(a) * 0.72];
      });
    },
    /** From a speck by the mountain to almost touching the glass, then a hard bank away. */
    toward() {
      const s = either();
      const x = between(140, 170);
      return [
        [x + s * 34, 74, -0.95],
        [x + s * 10, 78, -0.6],
        [x - s * 4, 66, 0.2, [-s * 0.25, -0.1, 1]],
        [x - s * 14, 46, 0.86, [-s, -0.35, 0.25]],
        [x - s * 44, 30, 0.25],
      ];
    },
    /** Ride a thermal: a slow rising corkscrew. */
    soar() {
      const cx = between(120, 186);
      const s = either();
      const start = rand() * TAU;
      return Array.from({ length: 13 }, (_, i) => {
        const a = start + s * (i / 6) * TAU;
        return [cx + Math.cos(a) * 26, 82 - i * 4.6, Math.sin(a) * 0.55 - 0.15];
      });
    },
  };
  function plan(b, kind, aim) {
    const resting = b.state === 'perch' || b.state === 'float';
    const size = b.size * 4.4;
    if (resting) {
      b.y -= size * (b.state === 'perch' ? 1 : 0.5);
      b.z = 0;
      b.v = [b.face * 11, -14, either() * 5];
      b.speed = 12;
      b.yaw = b.face > 0 ? 0 : Math.PI;
      b.pitch = 0.5;
      b.effort = 1;
      b.fold = 0;
    }
    b.state = 'fly';
    b.perch = null;
    b.then = null;
    b.out = false;
    b.away = 0;
    b.gliding = false;
    b.energy = 1;
    b.tired = 0;
    b.sag = 0;
    if (kind === 'dive') {
      const [x, y] = aim || waterSpot();
      const s = Math.abs(b.x - x) > 6 ? Math.sign(x - b.x) : either();
      b.aim = [x, y];
      b.then = 'dive';
      const top = between(40, 58);
      fly(b, [
        [x - s * 34, top + 16, -0.35],
        [x - s * 9, top, 0.3, [s, -0.25, 0]],
        [x, y, 0, [s * 0.16, 1, -0.1]],
      ]);
    } else if (kind === 'perch') {
      b.perch = freePerch();
      const [x, y] = b.perch;
      const s = b.x < x ? 1 : -1;
      b.then = 'perch';
      fly(b, [
        [x - s * 34, y - 20, either() * 0.45],
        [x - s * 12, y - size - 1, 0.12, [s, 0.25, -0.1]],
        [x, y - size, 0, [s, -0.7, 0]],
      ]); // Swoops in low, then flares up onto the rock.
    } else if (kind === 'exit') {
      const s = b.v[0] > 0 ? 1 : -1;
      b.then = 'away';
      fly(b, [
        [s > 0 ? W - 44 : 44, between(24, 60), between(-0.7, 0.6)],
        [s > 0 ? W + 30 : -30, between(14, 62), between(-0.5, 0.7)],
      ]);
    } else if (kind === 'outing') {
      b.then = 'home';
      fly(b, [aim.leave, ...aim.points, ...aim.home]);
      const end = b.route.gaps.length - aim.home.length + 1;
      b.trip = { first: end - aim.points.length - 1, end, aim };
    } else fly(b, FIGURES[kind](b));
  }
  /** Out over the page: more to fly while it has the strength, and home on still wings when not. */
  function flyOn(b, points) {
    fly(b, [...points, ...b.trip.aim.home]);
    b.trip.first = -1;
    b.trip.end = b.route.gaps.length - b.trip.aim.home.length + 1;
    b.left = 99;
  }
  function spend(b, dt) {
    const climbing = clamp(-b.way[1], 0, 1);
    b.energy = Math.max(0, b.energy - (dt / b.trip.aim.seconds) * (0.85 + climbing * 0.6));
    b.tired = (1 - b.energy) ** 1.5;
    if (!b.energy) {
      b.gliding = true;
      const [hx, hy] = b.trip.aim.home[0];
      flyOn(b, [[b.x + (hx - b.x) * 0.55, b.y + (hy - b.y) * 0.45, Math.max(0.95, b.z * 0.7)]]);
    } else if (b.route.i >= b.trip.end - 1) flyOn(b, b.trip.aim.more());
  }
  const next = (b) => {
    // With more of the world in view, every other flight is off across it.
    const far = W > HOME && b.step % 2 === 1;
    const kind = cfg.plans[b.step++ % cfg.plans.length];
    plan(b, far && kind !== 'exit' ? 'wander' : kind);
  };
  /** A bird comes in from one side, and only now is it any bird in particular. */
  const arrive = (b, s) => {
    b.species = choose(birds.filter((o) => o !== b && o.state !== 'away').map((o) => o.species));
    b.state = 'fly';
    b.x = s > 0 ? -26 : W + 26;
    b.y = between(22, 62);
    b.z = between(-0.8, 0.5);
    b.v = [s * cfg.speed, 0, 0];
    b.speed = cfg.speed;
    b.yaw = s > 0 ? 0 : Math.PI;
    b.fold = 0;
    b.left = 99;
  };
  function step(dt) {
    birds.forEach((b) => {
      b.clock += dt;
      const ease = (rate) => Math.min(1, dt * rate);
      if (b.state === 'away') {
        if ((b.wait -= dt) <= 0) {
          arrive(b, either());
          next(b);
          if (b.then === 'away') next(b);
        }
        return;
      }
      if (b.state === 'under') {
        if ((b.wait -= dt) <= 0) {
          b.state = 'float';
          b.wait = between(3, 7);
          ripples.push({ x: b.x, y: b.y, age: 0 });
        }
        return;
      }
      if (b.state === 'float') {
        b.x += b.face * dt * 0.9;
        b.y = b.waterY + Math.sin(b.clock * 1.4) * 0.6;
        if (Math.floor(b.clock / 1.9) !== Math.floor((b.clock - dt) / 1.9)) ripples.push({ x: b.x, y: b.y, age: 0.5 });
        if ((b.wait -= dt) <= 0) {
          splash(b.x, b.y, 4);
          plan(b, rand() < 0.5 ? 'eight' : 'beam');
        }
        return;
      }
      if (b.state === 'perch') {
        if ((b.wait -= dt) <= 0) next(b);
        else if (Math.sin(b.clock * 0.41 + b.seed) > 0.995) b.face = -Math.sign(b.face);
        return;
      }

      // Height is spent on speed and bought back with it, so falls are fast and climbs are slow.
      const last = b.route.i === b.route.gaps.length - 1;
      const sinking = b.v[1] / (length(b.v) || 1);
      const plunging = b.then === 'dive' && last;
      const landing = b.then === 'perch' && last;
      const left = b.left ?? 99;
      const cruise = cfg.speed + ((b.gliding ? GLIDE_SPEED : OUTING_SPEED * (1 - 0.46 * b.tired)) - cfg.speed) * b.away;
      const want = plunging
        ? 135
        : landing
          ? clamp(left * 2, 7, cfg.speed)
          : cruise * (1 + 0.62 * sinking) * (b.then === 'dive' && b.route.i === b.route.gaps.length - 2 ? 0.85 : 1);
      b.speed += (want - b.speed) * ease(plunging ? 1.5 : landing ? 5 : 1.5);
      const before = b.yaw;
      b.left = follow(b, b.speed * (0.72 + 0.28 * sizeAt(b.z)) * dt);
      b.v = b.way.map((v) => v * b.speed);
      if (b.then === 'home') {
        const { i, u } = b.route;
        const { first, end } = b.trip;
        b.out = i >= first && i < end;
        b.away = !b.out ? 0 : i === first ? smooth(0, 1, u) : i === end - 1 && b.gliding ? smooth(1, 0, u) : 1;
        if (b.out && i > first && !b.gliding) spend(b, dt);
      }
      b.state = plunging && b.route.u > 0.12 ? 'dive' : 'fly';
      const [vx, vy, vz] = b.way;
      const level = Math.hypot(vx, vz);
      if (level > 0.35) b.yaw += clamp(turnTo(0, Math.atan2(vz, vx) - b.yaw, ease(9)), -5.2 * dt, 5.2 * dt);
      const rate = turnTo(0, b.yaw - before, 1) / dt;
      const flare = landing ? smooth(16, 2, b.left) : 0;
      // Tired, it rows at the air: nose up, rocking, dropping between strokes and hauling itself back.
      const toil = b.gliding ? 0 : b.tired * b.away;
      const falter = Math.max(0, Math.sin(b.clock * 1.7 + b.seed)) ** 4;
      b.sag += (toil * (5 * Math.cos(b.beat) + 11 * falter) - b.sag) * ease(9);
      b.roll += (-Math.atan(rate * 0.62) * 1.05 + toil * 0.24 * Math.sin(b.clock * 3.1) - b.roll) * ease(5); // Leans into the turn.
      b.pitch += (clamp(Math.atan2(-vy, level) * (plunging ? 1 : 0.8), -1.5, 0.85) * (1 - flare) + flare * 0.75 + toil * 0.42 - b.pitch) * ease(plunging ? 11 : 7);
      b.spread += (Math.max(flare, toil * 0.8, b.gliding ? 0.55 : 0, Math.min(1, Math.abs(b.roll) * 0.9)) - b.spread) * ease(6);
      b.fold += ((plunging ? smooth(0.05, 0.45, b.route.u) : clamp(sinking * 0.5 - 0.18, 0, 0.3)) - b.fold) * ease(plunging ? 12 : 4);
      const work = vy < -0.12 || landing || b.speed < cfg.speed * 0.7 || Math.sin(b.clock * 1.05 + b.seed) > 0.5;
      b.effort += ((plunging || b.gliding ? 0 : toil > 0.15 ? 1 + toil * 0.3 - falter * 0.5 : work ? 1 : 0) - b.effort) * ease(3.2);
      b.beat += dt * TAU * SPECIES[b.species].beat * (0.62 + 0.32 * b.effort + 0.35 * flare + clamp(-vy, 0, 1) * 0.25) * (1 - toil * 0.34);
      if (!b.out && b.y > horizon - 6 && b.y < horizon + 9 && !plunging && b.x > sea.x[0] + 4 && Math.floor(b.clock * 3.2) !== Math.floor((b.clock - dt) * 3.2))
        ripples.push({ x: b.x, y: Math.max(horizon + 5, b.y + 5 * sizeAt(b.z)), age: 1 }); // Wingtips brush the water.
      if (b.left > 0) return;
      b.face = Math.cos(b.yaw) < 0 ? -1 : 1;
      b.left = 99;
      if (b.then === 'dive') {
        [b.x, b.y] = b.aim;
        b.z = 0;
        b.waterY = b.y;
        b.state = 'under';
        b.wait = 1.1;
        splash(b.x, b.y, 11);
      } else if (b.then === 'perch') {
        b.state = 'perch';
        [b.x, b.y] = b.perch;
        b.z = 0;
        b.wait = between(5, 12) * (b.weary ? 2 : 1);
        b.weary = false;
      } else if (b.then === 'away') {
        b.state = 'away';
        b.wait = between(1.5, 5);
      } else if (b.then === 'home') {
        b.weary = true; // Home, and glad to sit down.
        plan(b, freePerch() ? 'perch' : 'eight');
      } else next(b);
    });
    for (let i = ripples.length - 1; i >= 0; i--) if ((ripples[i].age += dt) > 2.4) ripples.splice(i, 1);
    for (let i = drops.length - 1; i >= 0; i--) {
      const q = drops[i];
      q.vy += 75 * dt;
      q.x += q.vx * dt;
      q.y += q.vy * dt;
      if (q.y > q.y0 + 1) drops.splice(i, 1);
    }
  }
  /** Ask a bird for something now: the nearest one that is free, else one flies in. */
  function ask(kind, at) {
    const free = birds.filter((b) => b.state === 'fly' && b.then !== 'dive' && b.then !== 'home');
    const pool = free.length ? free : birds.filter((b) => b.state === 'perch' || b.state === 'float' || b.state === 'away');
    const b = pool.sort((m, n) => Math.hypot(m.x - 130, m.y - 50) - Math.hypot(n.x - 130, n.y - 50))[0];
    if (!b) return;
    if (b.state === 'away') arrive(b, -1);
    if (b.state === 'float') splash(b.x, b.y, 4);
    b.left = 99;
    plan(b, kind, at);
  }
  /**
   * Send a bird out of the picture along `{ leave, points, home }`: the place it leaves by, places
   * outside, and the places it comes back through. It flies on through the places `more()` gives
   * until it is spent, after about `secondsFor(species)`. Returns the bird, or null when none can go.
   */
  function sendOut({ secondsFor, ...trip }) {
    const b = birds.find((q) => q.state === 'fly' && q.then !== 'dive' && q.then !== 'home') || birds.find((q) => q.state === 'perch');
    if (!b) return null;
    b.left = 99;
    plan(b, 'outing', { ...trip, seconds: secondsFor(b.species) });
    return b;
  }
  /** A bird whose way home can no longer be shown comes in again from the side. */
  function recall(b) {
    b.state = 'away';
    b.out = false;
    b.away = 0;
    b.then = null;
    b.weary = false;
    b.wait = between(0.5, 1.5);
  }
  return {
    birds,
    ripples,
    drops,
    step,
    ask,
    sendOut,
    recall,
    /** The picture is this wide now: birds come, go and wander over all of it. */
    roam(width) {
      W = width;
    },
  };
}
