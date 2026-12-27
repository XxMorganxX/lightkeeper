// What the storm and the harbour share: a lighthouse of any height, soft shapes, and a sky that
// fades into the page.

import { fillPoly, rgba, vertical } from './brushes.js';

/** A lighthouse at `lamp`, its body down to `foot`, as a tapering tower of any height and girth. */
export function towerShape({ x, y }, foot, top, base) {
  return [
    [x - top, y + 5.5],
    [x + top, y + 5.5],
    [x + base, foot],
    [x - base, foot],
  ];
}
export function lighthouse(c, p, { x, y }, tower, { bands = [], roofColour = p.metal, windows = [] }) {
  const [[l0, t], [r0], [r1, b], [l1]] = tower;
  const at = (v) => {
    const u = (v - t) / (b - t);
    return [l0 + (l1 - l0) * u, r0 + (r1 - r0) * u];
  };
  fillPoly(c, tower, p.white);
  bands.forEach(([v0, v1, colour = p.band]) => {
    const [a, d] = at(v0);
    const [e, f] = at(v1);
    fillPoly(
      c,
      [
        [a, v0],
        [d, v0 + 0.5],
        [f, v1 + 0.5],
        [e, v1],
      ],
      colour,
    );
  });
  c.fillStyle = p.metal;
  windows.forEach(([dx, v]) => {
    c.beginPath();
    c.roundRect(x + dx - 1.4, v, 2.8, 4, [1.4, 1.4, 0, 0]);
    c.fill();
  });
  c.beginPath();
  c.roundRect(x - 2.4, b - 7.5, 4.8, 7.6, [2.4, 2.4, 0, 0]);
  c.fill();
  c.fillRect(x - 10, y + 4.4, 20, 2);
  c.fillRect(x - 7, y - 5.4, 1.4, 10);
  c.fillRect(x + 5.6, y - 5.4, 1.4, 10);
  c.strokeStyle = p.metal;
  c.lineWidth = 0.55;
  c.beginPath();
  c.moveTo(x - 9.6, y + 1.2);
  c.lineTo(x + 9.6, y + 1.2);
  for (let i = 0; i <= 6; i++) {
    c.moveTo(x - 9.6 + i * 3.2, y + 1.2);
    c.lineTo(x - 9.6 + i * 3.2, y + 4.6);
  }
  c.stroke();
  fillPoly(
    c,
    [
      [x - 8.4, y - 5],
      [x, y - 12.6],
      [x + 8.4, y - 5],
    ],
    roofColour,
  );
  c.fillStyle = p.metal;
  c.fillRect(x - 0.45, y - 16, 0.9, 4);
}
/** Painted sky that melts into the page above it, so the scene never ends in a line. */
export function skyFade(c, y0, y1, { width }) {
  c.save();
  c.globalCompositeOperation = 'destination-out';
  c.fillStyle = vertical(c, y0, y1, [
    [0, '#000'],
    [0.5, 'rgba(0,0,0,.5)'],
    [1, 'rgba(0,0,0,0)'],
  ]);
  c.fillRect(0, y0 - 9, width, y1 - y0 + 9);
  c.restore();
}
export function soften(c, x, y, rx, ry, colour, a) {
  c.save();
  c.translate(x, y);
  c.scale(rx, ry);
  const g = c.createRadialGradient(0, 0, 0, 0, 0, 1);
  g.addColorStop(0, rgba(colour, a));
  g.addColorStop(0.5, rgba(colour, a * 0.45));
  g.addColorStop(1, rgba(colour, 0));
  c.fillStyle = g;
  c.fillRect(-1, -1, 2, 2);
  c.restore();
}
