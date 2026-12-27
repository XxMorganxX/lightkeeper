// Drawing tools shared by the shore's scenes.

export const TAU = Math.PI * 2;
export function randomFrom(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
export const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
export const hexRgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
export function mix(a, b, t) {
  const p = hexRgb(a);
  const q = hexRgb(b);
  const k = clamp(t, 0, 1);
  return `#${p
    .map((v, i) =>
      Math.round(v + (q[i] - v) * k)
        .toString(16)
        .padStart(2, '0'),
    )
    .join('')}`;
}
export const rgba = (h, a) => `rgba(${hexRgb(h).join(',')},${a})`;
export function trace(c, pts) {
  c.beginPath();
  pts.forEach(([x, y], i) => (i ? c.lineTo(x, y) : c.moveTo(x, y)));
  c.closePath();
}
export function fillPoly(c, pts, fill) {
  trace(c, pts);
  c.fillStyle = fill;
  c.fill();
}
export function inside(pts, x, y) {
  let hit = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const [xi, yi] = pts[i];
    const [xj, yj] = pts[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) hit = !hit;
  }
  return hit;
}
export function vertical(c, y0, y1, stops) {
  const g = c.createLinearGradient(0, y0, 0, y1);
  stops.forEach(([o, col]) => g.addColorStop(o, col));
  return g;
}
/** Fill a polygon with short brush strokes that follow `angle`, colours from `pick`. */
export function brush(c, poly, rand, { count, length, width, angle, pick, alpha = 0.7 }) {
  c.save();
  trace(c, poly);
  c.clip();
  c.lineCap = 'round';
  const xs = poly.map((p) => p[0]);
  const ys = poly.map((p) => p[1]);
  const x0 = Math.min(...xs);
  const x1 = Math.max(...xs);
  const y0 = Math.min(...ys);
  const y1 = Math.max(...ys);
  for (let i = 0; i < count; i++) {
    const x = x0 + rand() * (x1 - x0);
    const y = y0 + rand() * (y1 - y0);
    if (!inside(poly, x, y)) continue;
    const a = angle(x, y) + (rand() - 0.5) * 0.5;
    const l = length * (0.5 + rand());
    c.strokeStyle = rgba(pick(x, y, rand()), alpha * (0.5 + rand() * 0.5));
    c.lineWidth = width * (0.5 + rand());
    c.beginPath();
    c.moveTo(x - Math.cos(a) * l * 0.5, y - Math.sin(a) * l * 0.5);
    c.quadraticCurveTo(x + (rand() - 0.5) * 1.5, y + (rand() - 0.5) * 1.5, x + Math.cos(a) * l * 0.5, y + Math.sin(a) * l * 0.5);
    c.stroke();
  }
  c.restore();
}
/** An ink line that swells and thins, as a carved key block prints. */
export function ink(c, pts, col, width, rand) {
  c.strokeStyle = col;
  c.lineCap = 'round';
  for (let i = 1; i < pts.length; i++) {
    const [x0, y0] = pts[i - 1];
    const [x1, y1] = pts[i];
    c.lineWidth = width * (0.65 + rand() * 0.7);
    c.beginPath();
    c.moveTo(x0, y0);
    c.quadraticCurveTo((x0 + x1) / 2 + (rand() - 0.5), (y0 + y1) / 2 + (rand() - 0.5), x1, y1);
    c.stroke();
  }
}

export const smooth = (a, b, v) => {
  const t = clamp((v - a) / (b - a), 0, 1);
  return t * t * (3 - 2 * t);
};
