// The flying bird, built in three dimensions so it can bank, turn and come toward you.
// Bird space: x forward, y out to its right-hand side (toward us when it faces right), z up.
// Every point goes through one `frame`, which gives the screen place and `t`, how near it is to us.

import { TAU, alpha, blend, contour, down, feather, finish, hex, lerp, lifted, rim } from './pen.js';

const CAMERA = 0.46; // We look down on the birds a little, so level wings still show their tops.
const SPAN = 97;
const CHORD = 31;
const STEPS = 12;
const smooth = (a, b, v) => {
  const t = Math.max(0, Math.min(1, (v - a) / (b - a)));
  return t * t * (3 - 2 * t);
};

function frame(yaw, pitch, roll) {
  const [cy, sy, cp, sp, cr, sr] = [Math.cos(yaw), Math.sin(yaw), Math.cos(pitch), Math.sin(pitch), Math.cos(roll), Math.sin(roll)];
  const f = [cy * cp, sy * cp, sp];
  const s0 = [-sy, cy, 0];
  const u0 = [-sp * cy, -sp * sy, cp];
  const s = s0.map((v, i) => v * cr + u0[i] * sr);
  const u = u0.map((v, i) => v * cr - s0[i] * sr);
  const ce = Math.cos(CAMERA);
  const se = Math.sin(CAMERA);
  return ([x, y, z]) => {
    const [a, b, d] = [0, 1, 2].map((i) => f[i] * x + s[i] * y + u[i] * z);
    return { x: a, y: b * se - d * ce, t: b * ce + d * se };
  };
}

/** The tightest outline around some points. */
function hull(points) {
  const p = points.slice().sort((a, b) => a.x - b.x || a.y - b.y);
  if (p.length < 3) return p;
  const half = (list) => {
    const o = [];
    list.forEach((q) => {
      while (o.length > 1 && (o.at(-1).x - o.at(-2).x) * (q.y - o.at(-2).y) - (o.at(-1).y - o.at(-2).y) * (q.x - o.at(-2).x) <= 0) o.pop();
      o.push(q);
    });
    o.pop();
    return o;
  };
  return [...half(p), ...half(p.reverse())];
}
const outline = (path, pts) => {
  pts.forEach((q, i) => (i ? path.lineTo(q.x, q.y) : path.moveTo(q.x, q.y)));
  path.closePath();
  return path;
};
const disc = (o, r, n = 28) => Array.from({ length: n }, (_, i) => ({ x: o.x + Math.cos((i / n) * TAU) * r, y: o.y + Math.sin((i / n) * TAU) * r }));
/** Even points along an outline, each with the way out from it, for tufts of down. */
function evenly(pts, gap) {
  const out = [];
  let left = 0;
  pts.forEach((a, i) => {
    const b = pts[(i + 1) % pts.length];
    const d = Math.hypot(b.x - a.x, b.y - a.y);
    const way = Math.atan2(-(b.x - a.x), b.y - a.y);
    for (; left < d; left += gap) out.push([lerp(a.x, b.x, left / d), lerp(a.y, b.y, left / d), way]);
    left -= d;
  });
  return out;
}
/** A curve through every point. */
function flow(path, pts, begin) {
  if (begin) path.moveTo(pts[0].x, pts[0].y);
  else path.lineTo(pts[0].x, pts[0].y);
  for (let i = 1; i < pts.length - 1; i++) path.quadraticCurveTo(pts[i].x, pts[i].y, (pts[i].x + pts[i + 1].x) / 2, (pts[i].y + pts[i + 1].y) / 2);
  path.lineTo(pts.at(-1).x, pts.at(-1).y);
}

/**
 * One wing as a bending sheet. The beat starts at the shoulder and runs out to the tip, so the tip
 * always trails; on the way up the hand folds back, as a real wing does to slip through the air.
 */
function shapeWing(sp, at, side, { phase, effort, fold }) {
  const rising = smooth(-0.2, 1, Math.cos(phase)) * effort;
  const paddle = sp.puffin ? 1 : 0;
  const step = ((SPAN * sp.span) / STEPS) * (1 - 0.1 * rising) * (1 - 0.18 * fold);
  const lead = [];
  const trail = [];
  let p = [17, 6 * side, 6];
  for (let i = 0; i <= STEPS; i++) {
    const s = i / STEPS;
    const hand = smooth(0.22, 0.72, s);
    const beat = Math.sin(phase - s * 1.25);
    const glide = 0.3 - 0.52 * hand;
    const lift = lerp(glide, 0.16 + beat * (0.72 + 0.3 * s) - rising * hand * 0.35, effort) * (1 - fold * 0.9);
    const sweep = lerp(lerp(-0.32, 0.5, hand) + rising * lerp(-0.12, 0.62, hand) + paddle * 0.12, lerp(1.0, 1.42, hand), fold);
    if (i) p = [p[0] - Math.sin(sweep) * step, p[1] + Math.cos(sweep) * Math.cos(lift) * step * side, p[2] + Math.cos(sweep) * Math.sin(lift) * step];
    const wide = CHORD * sp.chord * ((paddle ? 1 - 0.12 * s - 0.88 * s ** 5 : 1 - 0.4 * s - 0.6 * s ** 3.6) + 0.28 * (1 - s) ** 5) * (1 - 0.3 * fold);
    const twist = 0.06 - Math.cos(phase - s * 1.6) * 0.42 * s * effort;
    const cut = sweep * fold * 0.6;
    const back = [-Math.cos(twist) * Math.cos(cut), (-Math.sin(cut) - Math.sin(twist) * Math.sin(lift)) * side, Math.sin(twist) * Math.cos(lift)];
    lead.push(at(p));
    trail.push(at([p[0] + back[0] * wide, p[1] + back[1] * wide, p[2] + back[2] * wide]));
  }
  const spot = (s, v) => {
    const k = Math.min(STEPS - 1e-6, Math.max(0, s * STEPS));
    const i = Math.floor(k);
    const mix = (list, key) => lerp(list[i][key], list[i + 1][key], k - i);
    return { x: lerp(mix(lead, 'x'), mix(trail, 'x'), v), y: lerp(mix(lead, 'y'), mix(trail, 'y'), v), t: lerp(mix(lead, 't'), mix(trail, 't'), v) };
  };
  let turn = 0;
  for (let i = 0; i < STEPS; i++)
    turn += (lead[i + 1].x - lead[i].x) * (trail[i].y - lead[i].y) - (lead[i + 1].y - lead[i].y) * (trail[i].x - lead[i].x);
  return { lead, trail, spot, top: turn * side > 0, depth: spot(0.4, 0.4).t };
}

function paintWing(c, sp, { lead, trail, spot, top }, near) {
  const plain = sp.style === 'paper';
  const pale = sp.puffin ? hex(sp.wing, sp.shade, 0.42) : hex(sp.shade, sp.body, 0.35);
  const base = top ? (near ? sp.wing : hex(sp.wing, sp.far, 0.55)) : pale;
  const soft = top ? (near ? sp.covert : hex(sp.covert, sp.far, 0.4)) : hex(pale, sp.puffin ? sp.wing : sp.body, 0.55);
  const tip = top ? sp.tip : hex(sp.tip, pale, 0.3);
  if (sp.style === 'facet') {
    const cuts = [0, 0.2, 0.4, 0.58, 0.76, 1];
    const rows = [0, 0.48, 1];
    for (let i = 0; i < cuts.length - 1; i++)
      for (let j = 0; j < 2; j++) {
        const q = [
          [cuts[i], rows[j]],
          [cuts[i + 1], rows[j]],
          [cuts[i + 1], rows[j + 1]],
          [cuts[i], rows[j + 1]],
        ].map(([s, v]) => spot(s, v));
        const tint = i > 3 ? tip : j ? base : soft;
        [
          [q[0], q[1], q[2], 0.3 - j * 0.12],
          [q[0], q[2], q[3], 0.05],
        ].forEach(([a, b, d, k]) => {
          c.fillStyle = c.strokeStyle = blend(tint, i % 2 ? '#9CC2F2' : '#14224A', i % 2 ? k + 0.08 : k * 0.7);
          c.lineWidth = 0.6;
          const f = outline(new Path2D(), [a, b, d]);
          c.fill(f);
          c.stroke(f);
        });
      }
    return;
  }
  // Scalloped behind, where the feathers end; longer fingers toward the tip.
  const sheet = new Path2D();
  flow(sheet, lead, true);
  for (let i = STEPS - 1; i >= 0; i--) {
    const a = trail[i + 1];
    const b = trail[i];
    const l = lead[i];
    const n = Math.hypot(b.x - l.x, b.y - l.y) || 1;
    const push = Math.min(3.2, n * 0.16) * (i > 6 ? 1.3 : 1);
    sheet.quadraticCurveTo((a.x + b.x) / 2 + ((b.x - l.x) / n) * push, (a.y + b.y) / 2 + ((b.y - l.y) / n) * push, b.x, b.y);
  }
  sheet.closePath();
  c.fillStyle = base;
  if (sp.style === 'fluff')
    down(
      c,
      trail.slice(0, -1).map((q, i) => [q.x, q.y, Math.atan2(q.y - lead[i].y, q.x - lead[i].x)]),
      () => base,
      () => hex(base, sp.line, 0.25),
      4.6,
    );
  if (plain) lifted(c, near ? 4 : 2, () => c.fill(sheet));
  else {
    if (sp.style !== 'wash') {
      c.strokeStyle = alpha(sp.line, 0.55);
      c.lineWidth = 1.8;
      const rim = new Path2D();
      flow(rim, lead.slice(1), true);
      flow(rim, trail.slice(1).reverse());
      c.stroke(rim);
    }
    c.fill(sheet);
  }
  c.save();
  c.clip(sheet);
  // Dark tips, set on a slant and bled softly into the wing.
  (plain
    ? [[0, 1]]
    : [
        [-0.1, 0.3],
        [-0.05, 0.45],
        [0, 1],
      ]
  ).forEach(([off, a]) => {
    const from = (sp.puffin ? 0.72 : 0.66) + off;
    const path = new Path2D();
    const edge = [0, 0.25, 0.5, 0.75, 1].map((v) => spot(from + 0.1 * (1 - v) ** 2, v * 1.15));
    outline(path, [...edge, ...[1, 0.9, 0.8].map((s) => spot(s, 1.5)), spot(1, 0), ...[1, 0.93, 0.86].map((s) => spot(s, -0.4))]);
    c.fillStyle = alpha(tip, a);
    c.fill(path);
  });
  const row = (reach) => {
    const path = new Path2D();
    const low = Array.from({ length: 9 }, (_, i) => {
      const s = (i / 8) * 0.84;
      return spot(s, reach * (1 - 0.75 * s ** 2.4));
    });
    flow(path, [...lead.slice(0, Math.round(STEPS * 0.84) + 1)], true);
    flow(path, low.reverse());
    path.closePath();
    return path;
  };
  const covert = row(0.56);
  c.fillStyle = soft;
  if (plain) lifted(c, 2.4, () => c.fill(covert));
  else c.fill(covert);
  if (!plain) {
    c.lineWidth = 0.95;
    c.strokeStyle = sp.style === 'wash' ? alpha('#FFFFFF', 0.6) : alpha(sp.puffin && top ? '#93A4CB' : sp.line, 0.34);
    for (let i = 1; i < 12; i++) {
      const s = i / 12;
      const a = spot(s, 0.6 * (1 - 0.7 * s ** 2.4));
      const b = spot(Math.min(1, s + 0.025), 1.1);
      c.beginPath();
      c.moveTo(a.x, a.y);
      c.lineTo(b.x, b.y);
      c.stroke();
    }
    c.fillStyle = alpha(hex(soft, '#FFFFFF', 0.5), sp.puffin ? 0.12 : 0.4);
    c.fill(row(0.28));
  }
  c.restore();
  // The arm itself has thickness, so a wing seen edge-on is still a wing.
  c.lineCap = 'round';
  c.strokeStyle = plain ? base : hex(soft, base, 0.3);
  [
    [3, 3.4],
    [6, 2.8],
    [8, 2],
  ].forEach(([n, w]) => {
    const path = new Path2D();
    flow(path, lead.slice(0, n + 1), true);
    c.lineWidth = w;
    c.stroke(path);
  });
}

/** The part of a patch on a ball that we can see: `axis` its middle, `wide` its half angle. */
function patch(view, r, axis, wide) {
  const n = Math.hypot(...axis);
  const a = axis.map((v) => v / n);
  const flat = Math.abs(a[2]) < 0.9 ? [0, 0, 1] : [1, 0, 0];
  const cross = (p, q) => [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]];
  let e = cross(a, flat);
  const m = Math.hypot(...e);
  e = e.map((v) => v / m);
  const g = cross(a, e);
  const pts = [];
  for (let i = 0; i < 24; i++) {
    const w = (i / 24) * TAU;
    const q = view(a.map((v, k) => v * Math.cos(wide) + (e[k] * Math.cos(w) + g[k] * Math.sin(w)) * Math.sin(wide)));
    if (q.t >= 0) pts.push({ x: q.x * r, y: q.y * r });
  }
  const mid = view(a);
  for (let i = 0; i < 32; i++) {
    const w = (i / 32) * TAU;
    if (mid.x * Math.cos(w) + mid.y * Math.sin(w) > Math.cos(wide)) pts.push({ x: Math.cos(w) * r, y: Math.sin(w) * r });
  }
  return pts.length > 2 ? outline(new Path2D(), hull(pts)) : null;
}

function paintBill(c, sp, view, r) {
  const k = sp.billSize || 1;
  const long = 13.5 * k;
  const deep = 4 * k;
  const x0 = r * 0.84;
  const low = -r * 0.1;
  const big = sp.puffin && !sp.plainBill;
  const cuts = big
    ? [
        [0, 9, -8, 4, hex(sp.wing, '#7E93B8', 0.55)],
        [5, 9, -8, 3.6, '#FFD98A'],
        [7, 8.4, -7.8, 3.3, sp.bill],
        [13, 4, -6.4, 2.2, sp.bill],
        [18, -2.5, -5, 0.5],
      ].map(([x, a, b, w, f]) => [x * k, a * k, b * k, w * k, f])
    : [
        [0, deep, -deep, deep * 0.8, sp.bill],
        [long * 0.62, deep * 0.62, -deep * 0.7, deep * 0.45, sp.billTip],
        [long, -deep * 0.25, -deep * 0.5, 0.4],
      ];
  const corners = ([x, a, b, w]) =>
    [
      [a, 0.35],
      [(a + b) / 2, 1],
      [b, 0.35],
    ].flatMap(([z, v]) => [1, -1].map((s) => view([x0 + x, s * w * v, low + z])));
  const order = cuts.slice(0, -1).map((_, i) => i);
  if (view([1, 0, 0]).t < 0) order.reverse();
  order.forEach((i) => {
    c.fillStyle = c.strokeStyle = cuts[i][4];
    c.lineWidth = 0.8;
    const p = outline(new Path2D(), hull([...corners(cuts[i]), ...corners(cuts[i + 1])]));
    c.fill(p);
    c.stroke(p);
  });
}

/** The head as a ball, so its face stays right from the side, from in front and from behind. */
function paintHead(c, sp, view, o, r, blink) {
  c.save();
  c.translate(o.x, o.y);
  const ahead = view([1, 0, 0]).t;
  const skull = new Path2D();
  skull.arc(0, 0, r, 0, TAU);
  if (ahead < 0) paintBill(c, sp, view, r);
  const fill = sp.puffin ? sp.mantle : sp.body;
  if (sp.style === 'paper') {
    c.fillStyle = fill;
    lifted(c, 2.6, () => c.fill(skull));
  } else if (sp.puffin || sp.rose || ahead < 0) {
    c.fillStyle = fill;
    c.fill(skull);
  }
  const put = (axis, wide, colour) => {
    const p = patch(view, r, axis, wide);
    if (p) {
      c.fillStyle = colour;
      c.fill(p);
    }
  };
  if (sp.mask) put([1, 0, 0.05], 0.55 + 0.55 * sp.maskSize, sp.mask);
  if (sp.puffin) [1, -1].forEach((s) => put([0.62, s * 0.86, -0.06], 0.72, sp.face || (sp.plume ? '#DCE4F0' : '#F6F8FB')));
  if (sp.speck)
    [
      [-0.6, 0.6],
      [0, 0.8],
      [0.5, 0.75],
      [-0.8, 0.1],
      [-0.2, 0.45],
    ].forEach(([x, z]) => [1, -1].forEach((s) => put([x, s * 0.6, z], 0.1, alpha(sp.speck, 0.55))));
  if (sp.style === 'facet') finish(c, sp, skull, [-r, -r, r, r]);
  if (ahead >= 0) paintBill(c, sp, view, r);
  [1, -1].forEach((s) => {
    put([0.52, s * 0.8, -0.46], 0.25, alpha(sp.blush, 0.55));
    const dir = [0.56, s * 0.82, 0.06];
    const q = view(dir);
    if (q.t < 0.12) return;
    const er = r * 0.235 * (sp.eye || 1);
    const thin = Math.min(1, 0.35 + q.t * 0.72);
    const ex = q.x * r;
    const ey = q.y * r;
    const oval = (k, colour) => {
      c.fillStyle = colour;
      c.beginPath();
      c.ellipse(ex, ey, er * k * thin, er * k, 0, 0, TAU);
      c.fill();
    };
    if (sp.puffin && !sp.plainBill) oval(1.28, '#E0573A');
    if (sp.plume)
      Array.from({ length: Math.min(sp.plumes || 3, 5) }, (_, i) => i).forEach((i) => {
        const end = view([-1.05 + i * 0.1, s * 0.95, 0.5 - i * 0.26]);
        const from = view([0.2, s * 0.9, 0.38]);
        feather(
          c,
          from.x * r,
          from.y * r,
          Math.atan2(end.y - from.y, end.x - from.x),
          Math.hypot(end.x - from.x, end.y - from.y) * r,
          2.3,
          i % 2 ? sp.plumeTip || '#FFE7A8' : sp.plume,
          alpha(sp.plumeLine || '#A8752A', 0.45),
        );
      });
    if (blink > 0.5) {
      oval(1.3, sp.puffin ? '#EDF1F7' : sp.body);
      c.strokeStyle = '#1B2233';
      c.lineWidth = 1.3;
      c.beginPath();
      c.arc(ex, ey - er * 0.5, er * thin, 0.35, Math.PI - 0.35);
      c.stroke();
      return;
    }
    oval(1, '#141A29');
    c.fillStyle = '#FFFFFF';
    c.beginPath();
    c.arc(ex + er * 0.28 * thin, ey - er * 0.36, er * 0.38, 0, TAU);
    c.fill();
  });
  c.restore();
}

/**
 * Draw a bird in flight, centred on the origin. `yaw` is its heading (0 right, a quarter turn
 * straight at us, a half turn left), `pitch` nose up, `roll` near wing up. `phase` is the wingbeat,
 * `effort` how hard it beats (0 glides), `fold` how far the wings are tucked, `spread` the tail.
 */
export function drawFlight(c, sp, { yaw = 0, pitch = 0, roll = 0, phase = 0, effort = 1, fold = 0, spread = 0, edge, edgeWidth, blink, light }) {
  const at = frame(yaw, pitch, roll);
  const gaze = frame(yaw, pitch * 0.75, roll * 0.35); // The head stays steadier than the body.
  c.translate(0, -Math.sin(phase - 0.5) * 3.5 * effort * (1 - fold));
  const ahead = at([1, 0, 0]).t;
  const wings = [1, -1].map((side) => shapeWing(sp, at, side, { phase, effort, fold })).sort((a, b) => a.depth - b.depth);
  const front = (w) => w.depth > ahead * (ahead > 0 ? 58 : 24) + 2;
  const nearest = wings[1];
  wings.filter((w) => !front(w)).forEach((w) => paintWing(c, sp, w, w === nearest && ahead > 0.6));

  const w = sp.plump * (sp.tall ? 1.12 : 1);
  const r = sp.head * 0.9;
  const spine = [
    [-37, 2.5, 4],
    [-28, 7.4, 2],
    [-16, 12.6 * w, 0],
    [-3, 16 * w, -1.4],
    [9, 16.4 * w, -1.2],
    [16, 14.2 * w, 1.4],
  ].map(([x, radius, z]) => ({ x, z, radius, o: at([x, 0, z]) }));
  const crown = at([26, 0, 9]);
  const nape = spine[5];
  const tail = () => {
    const wide = 0.4 * (1 + spread * 0.9) * (1 - fold * 0.65);
    const fan = [-1, 1, -0.5, 0.5, 0];
    const from = at([-31, 0, 3]);
    const flat = Math.abs(at([0, 0, 1]).t);
    fan.forEach((k) => {
      const long = sp.tail * (1 - Math.abs(k) * 0.08) + 6;
      const q = at([-31 - Math.cos(k * wide) * long, Math.sin(k * wide) * long, 3 + spread * 4]);
      feather(
        c,
        from.x,
        from.y,
        Math.atan2(q.y - from.y, q.x - from.x),
        Math.hypot(q.x - from.x, q.y - from.y),
        3.2 + flat * 4.5,
        sp.mantle || hex(sp.body, sp.shade, 0.3),
        alpha(sp.line, 0.5),
      );
    });
    if (sp.legs && fold < 0.5)
      [1, -1].forEach((s) => {
        const a = at([-20, s * 4, -8]);
        const b = at([-34, s * 4.5, -4]);
        c.strokeStyle = sp.legs;
        c.lineWidth = 3;
        c.lineCap = 'round';
        c.beginPath();
        c.moveTo(a.x, a.y);
        c.lineTo(b.x, b.y);
        c.stroke();
      });
  };
  // Head and body share one skin: a drop, round in front, dipped at the nape, drawn out behind.
  const trunk = hull(spine.flatMap((q) => disc(q.o, q.radius)));
  const neck = hull([...disc(nape.o, nape.radius * 0.92), ...disc(crown, r, 40)]);
  const torso = outline(new Path2D(), trunk);
  const skin = outline(outline(new Path2D(), trunk), neck);
  const ys = trunk.map((q) => q.y);
  const xs = trunk.map((q) => q.x);
  const [y0, y1] = [Math.min(...ys), Math.max(...ys)];
  const clear = (list, others) => evenly(list, 4.6).filter(([x, y]) => !others.some((o) => Math.hypot(o.o.x - x, o.o.y - y) < o.radius - 1));
  /** The dark back of a puffin, or a gull's grey saddle where the wings join. */
  const back = (reach, colour) => {
    const rings = spine.map((q, k) =>
      Array.from({ length: 15 }, (_, m) => {
        const a = ((m / 14) * 2 - 1) * reach[k];
        const n = at([0, Math.sin(a), Math.cos(a)]);
        return n.t < -0.02 || !reach[k] ? null : { x: q.o.x + n.x * q.radius * 1.03, y: q.o.y + n.y * q.radius * 1.03 };
      }).filter(Boolean),
    );
    const path = new Path2D();
    for (let k = 0; k < rings.length - 1; k++) {
      const h = hull([...rings[k], ...rings[k + 1]]);
      if (h.length > 2) outline(path, h);
    }
    c.save();
    c.clip(torso);
    c.fillStyle = colour;
    c.fill(path);
    c.restore();
  };
  const fillBody = (path) => {
    const g = c.createLinearGradient(4, y0, -4, y1);
    g.addColorStop(0, sp.body);
    g.addColorStop(0.5, sp.body);
    g.addColorStop(1, sp.shade);
    c.fillStyle = g;
    c.fill(path);
    if (sp.mantle) back([1.35, 1.35, 1.35, 1.35, 1.45, 2.7], sp.mantle);
    else {
      back([0, 0.3, 0.75, 0.95, 0.85, 0], alpha(sp.wing, 0.45));
      back([0, 0.1, 0.62, 0.82, 0.7, 0], sp.wing);
    }
    finish(c, sp, path, [Math.min(...xs), y0, Math.max(...xs), y1]);
    if (sp.collar) {
      const ring = Array.from({ length: 25 }, (_, k) => {
        const a = (k / 24) * TAU;
        return [at([16, Math.sin(a) * 14.8, 3 + Math.cos(a) * 14.8]), at([0, Math.sin(a), Math.cos(a)]).t > 0];
      });
      c.save();
      c.clip(path);
      c.strokeStyle = sp.collar;
      c.lineWidth = 2.2;
      c.beginPath();
      ring.forEach(([q, seen], k) => {
        if (seen && k && ring[k - 1][1]) c.lineTo(q.x, q.y);
        else c.moveTo(q.x, q.y);
      });
      c.stroke();
      c.restore();
    }
  };
  if (ahead >= -0.2) tail();
  contour(
    c,
    sp,
    skin,
    edge,
    edgeWidth,
    () => [...clear(trunk, [{ o: crown, radius: r }]), ...clear(neck, spine)],
    (x, y) => !sp.mantle || y > lerp(y0, y1, 0.55),
  );
  if (ahead < -0.2) {
    c.fillStyle = sp.body;
    c.fill(skin);
    paintHead(c, sp, gaze, crown, r, blink);
    fillBody(torso);
    tail();
  } else {
    fillBody(skin);
    paintHead(c, sp, gaze, crown, r, blink);
  }
  rim(c, skin, light, 0, -4);
  wings.filter(front).forEach((q) => paintWing(c, sp, q, q === nearest));
}
