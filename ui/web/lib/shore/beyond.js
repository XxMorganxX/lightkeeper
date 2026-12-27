// What the three scenes share past the sidebar's part of the world: a sun or moon, and stone.
import { TAU, fillPoly, mix, rgba, vertical } from './brushes.js';
import { soften } from './lighthouse.js';

/** All three show this much. The sidebar's 232 by 166 is the bottom left corner of it, unchanged. */
export const BEYOND_AREA = { width: 640, top: -134, wide: true };

/** The sun, or a moon with its seas, in a glow of its own colour. */
export function skyDisc(c, x, y, radius, look, { face, glow, strength = 1 }) {
  soften(c, x, y, radius * 5, radius * 5, glow, 0.5 * strength);
  soften(c, x, y, radius * 2.2, radius * 2.2, glow, 0.6 * strength);
  c.save();
  c.globalAlpha = strength;
  c.fillStyle = face;
  c.beginPath();
  c.arc(x, y, radius, 0, TAU);
  c.fill();
  if (look === 'night') {
    c.clip();
    c.fillStyle = rgba(mix(face, '#5E7896', 0.6), 0.45);
    [
      [-0.35, -0.3, 0.3],
      [0.12, 0.1, 0.24],
      [-0.4, 0.38, 0.17],
      [0.42, -0.36, 0.13],
      [0.3, 0.56, 0.18],
    ].forEach(([dx, dy, r]) => {
      c.beginPath();
      c.arc(x + dx * radius, y + dy * radius, r * radius, 0, TAU);
      c.fill();
    });
  }
  c.restore();
}

/** Basalt: each column is a few flat faces under a tilted lid. */
export function basalt(c, p, rand, columns) {
  columns.forEach(({ x, w, top, k }) => {
    const col = p.stone[k];
    const face = (a, b, m) => {
      c.fillStyle = vertical(c, top, 166, [
        [0, m],
        [0.55, mix(m, p.front, 0.55)],
        [1, p.crack],
      ]);
      c.fillRect(x + w * a, top, w * (b - a) + 0.25, 168 - top);
    };
    face(0, 0.3, mix(col, p.crack, 0.3));
    face(0.3, 0.74, mix(col, p.glint, 0.18));
    face(0.74, 1, mix(col, p.crack, 0.52));
    fillPoly(
      c,
      [
        [x, top],
        [x + w * 0.24, top - 1.5],
        [x + w * 0.8, top - 1.5],
        [x + w, top],
        [x + w * 0.74, top + 1.2],
        [x + w * 0.3, top + 1.2],
      ],
      mix(col, p.glint, 0.55),
    );
    c.strokeStyle = rgba(p.crack, 0.55);
    c.lineWidth = 0.4;
    for (let y = top + 6 + rand() * 7; y < 164; y += 7 + rand() * 10) {
      c.beginPath();
      c.moveTo(x, y);
      c.quadraticCurveTo(x + w / 2, y + 1.4, x + w, y);
      c.stroke();
    }
    if (rand() < 0.5) {
      c.fillStyle = rgba(p.glint, 0.4);
      c.fillRect(x + w * 0.32, top + 2 + rand() * 6, w * 0.4, 1.5 + rand() * 3);
    }
  });
}
