// Pens and colours shared by the resting and the flying bird.

export const TAU = Math.PI * 2;
const rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
export const lerp = (a, b, t) => a + (b - a) * t;
export function blend(a, b, t) {
  const p = rgb(a);
  const q = rgb(b);
  return `rgb(${p.map((v, i) => Math.round(lerp(v, q[i], t))).join(',')})`;
}
export const hex = (a, b, t) => {
  const p = rgb(a);
  const q = rgb(b);
  return `#${p
    .map((v, i) =>
      Math.round(lerp(v, q[i], t))
        .toString(16)
        .padStart(2, '0'),
    )
    .join('')}`;
};
export const alpha = (h, a) => `rgba(${rgb(h).join(',')},${a})`;

/** One feather: narrow at the quill, round at the end. */
export function feather(c, x, y, angle, len, wide, fill, line) {
  const dx = Math.cos(angle);
  const dy = Math.sin(angle);
  const at = (u, v) => [x + dx * len * u - dy * wide * v, y + dy * len * u + dx * wide * v];
  c.beginPath();
  c.moveTo(x, y);
  c.bezierCurveTo(...at(0.3, 0.75), ...at(0.98, 0.95), ...at(1, 0));
  c.bezierCurveTo(...at(0.96, -0.8), ...at(0.3, -0.7), x, y);
  c.closePath();
  c.fillStyle = fill;
  c.fill();
  if (line) {
    c.strokeStyle = line;
    c.lineWidth = 0.7;
    c.stroke();
  }
}
export function dipped(c, x, y, angle, len, from, to, at) {
  const g = c.createLinearGradient(x, y, x + Math.cos(angle) * len, y + Math.sin(angle) * len);
  g.addColorStop(0, from);
  g.addColorStop(at, from);
  g.addColorStop(Math.min(1, at + 0.12), to);
  g.addColorStop(1, to);
  return g;
}
export const turnTo = (a, b, t) => {
  let d = b - a;
  while (d > Math.PI) d -= TAU;
  while (d < -Math.PI) d += TAU;
  return a + d * t;
};

/** Cut paper casts a small shadow. Canvas shadows ignore scale, so it is worked out here. */
export function lifted(c, amount, draw) {
  const m = c.getTransform();
  const k = Math.hypot(m.a, m.b);
  c.save();
  c.shadowColor = 'rgba(20,34,62,.42)';
  c.shadowBlur = amount * k;
  c.shadowOffsetY = amount * 0.5 * k;
  draw();
  c.restore();
}
/** Points along a closed outline of cubic curves, each with the way out from it. */
export function around(d, sx = 1, sy = 1, step = 0.075) {
  const n = d.match(/-?[\d.]+(?:e-?\d+)?/g).map(Number);
  const out = [];
  let from = [n[0], n[1]];
  for (let i = 2; i + 5 < n.length; i += 6) {
    const [a, b, e] = [
      [n[i], n[i + 1]],
      [n[i + 2], n[i + 3]],
      [n[i + 4], n[i + 5]],
    ];
    for (let t = 0; t < 1; t += step) {
      const u = 1 - t;
      const at = (k) => u * u * u * from[k] + 3 * u * u * t * a[k] + 3 * u * t * t * b[k] + t * t * t * e[k];
      const go = (k) => 3 * u * u * (a[k] - from[k]) + 6 * u * t * (b[k] - a[k]) + 3 * t * t * (e[k] - b[k]);
      out.push([at(0) * sx, at(1) * sy, Math.atan2(-go(0) * sy, go(1) * sx)]);
    }
    from = e;
  }
  return out;
}
/** Round the head, clear of the bill. */
export const ring = (x, y, r) =>
  Array.from({ length: 36 }, (_, i) => {
    const a = 0.55 + (i / 35) * (TAU - 1.1);
    return [x + Math.cos(a) * r, y + Math.sin(a) * r, a];
  });
/** Down: soft uneven tufts, combed backwards, a paler layer over a shaded one. */
export function down(c, points, colourAt, shadeAt, size) {
  [
    [1.25, shadeAt, 0],
    [1, colourAt, 0.5],
  ].forEach(([k, colour, off]) =>
    points.forEach(([x, y, out], i) => {
      const v = Math.sin(i * 7.3 + off * 9) * 0.5 + 0.5;
      const dir = turnTo(out, Math.PI * 0.82, 0.22 + v * 0.16);
      const len = size * k * (0.75 + v * 0.6);
      feather(c, x - Math.cos(out) * size * 0.55, y - Math.sin(out) * size * 0.55, dir, len + size * 0.3, size * 0.66, colour(x, y));
    }),
  );
}
/** What each hand adds inside the silhouette, once the body is filled. */
export function finish(c, sp, path, [x0, y0, x1, y1]) {
  c.save();
  c.clip(path);
  const at = (u, v) => [lerp(x0, x1, u), lerp(y0, y1, v)];
  if (sp.style === 'facet') {
    for (let j = 0; j < 5; j++)
      for (let i = 0; i < 6; i++) {
        const p = (a, b) => at((a + 0.28 * Math.sin(a * 5.1 + b * 3.7)) / 6, (b + 0.28 * Math.sin(a * 2.3 + b * 7.9)) / 5);
        const k = Math.sin(i * 12.9 + j * 78.2) * 0.5 + 0.5;
        [
          [p(i, j), p(i + 1, j), p(i, j + 1), k],
          [p(i + 1, j), p(i + 1, j + 1), p(i, j + 1), 1 - k],
        ].forEach(([a, b, d, v]) => {
          c.beginPath();
          c.moveTo(...a);
          c.lineTo(...b);
          c.lineTo(...d);
          c.closePath();
          const low = j / 5;
          c.fillStyle = v > 0.5 ? `rgba(196,224,255,${(v - 0.5) * 0.5 * (1.2 - low)})` : `rgba(24,52,104,${(0.5 - v) * 0.42 + low * 0.1})`;
          c.fill();
        });
      }
  }
  if (sp.speck) {
    c.fillStyle = alpha(sp.speck, 0.55);
    for (let i = 0; i < 34; i++) {
      const spot = (k) => {
        const v = Math.sin(i * k + 1.7) * 43758.5;
        return v - Math.floor(v);
      };
      const [x, y] = at(spot(12.9898), spot(78.233));
      c.beginPath();
      c.ellipse(x, y, 2.1, 1.1, 0.7, 0, TAU);
      c.fill();
    }
  }
  if (sp.rose) {
    [
      [0.72, 0.62, 30, 0.62],
      [0.45, 0.9, 26, 0.4],
    ].forEach(([u, v, radius, a]) => {
      const [x, y] = at(u, v);
      const g = c.createRadialGradient(x, y, 0, x, y, radius);
      g.addColorStop(0, alpha(sp.rose, a));
      g.addColorStop(0.7, alpha(sp.rose, a * 0.5));
      g.addColorStop(1, alpha(sp.rose, 0));
      c.fillStyle = g;
      c.fillRect(x - radius, y - radius, radius * 2, radius * 2);
    });
    c.strokeStyle = alpha('#D07A8C', 0.35);
    c.lineWidth = 4;
    c.stroke(path);
  }
  c.restore();
}
/** The line round the whole bird, or whatever a hand uses in its place. */
export function contour(c, sp, all, edge, width, points, front) {
  if (sp.style === 'paper') {
    lifted(c, 3, () => {
      c.fillStyle = sp.mantle || sp.body;
      c.fill(all);
    });
    return;
  }
  if (sp.style === 'fluff') {
    const tone = (x, y) => (sp.mantle && !front(x, y) ? sp.mantle : sp.body);
    down(c, points(), tone, (x, y) => hex(tone(x, y), sp.line, 0.26), 4.3);
    return;
  }
  c.strokeStyle = edge;
  c.lineWidth = sp.style === 'wash' ? 1.2 : sp.style === 'facet' ? 1.6 : width;
  c.stroke(all);
}
/** Lamp light on the side that faces it, laid inside the bird's own outline. */
export function rim(c, path, light, cx, cy) {
  if (!light || light.power <= 0.01) return;
  const n = Math.hypot(light.x, light.y) || 1;
  const ux = light.x / n;
  const uy = light.y / n;
  const g = c.createLinearGradient(cx + ux * 34, cy + uy * 26, cx - ux * 20, cy - uy * 18);
  g.addColorStop(0, alpha(light.color, 0.9 * light.power));
  g.addColorStop(0.45, alpha(light.color, 0.35 * light.power));
  g.addColorStop(1, alpha(light.color, 0));
  c.fillStyle = g;
  c.fill(path);
}
