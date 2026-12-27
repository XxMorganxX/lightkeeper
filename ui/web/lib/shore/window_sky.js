// The sky of the little world behind the window, and what tells it from ours: a ringed
// planet and its moon, and by night a river of stars. Each passes behind the mountains at its own depth.
import { TAU, randomFrom, rgba, vertical } from './brushes.js';

const LOOKS = {
  day: { high: '#5E9AD0', deep: 0.62, planet: { lit: '#F6F9FE', dark: '#7FA3CC', ring: '#FFFFFF' }, moon: { lit: '#FFFFFF', dark: '#9FC0DF' }, strength: 0.8 },
  night: { high: '#070A26', deep: 0.75, planet: { lit: '#F0CFA6', dark: '#3A2F5E', ring: '#E9D9C4' }, moon: { lit: '#DDE9F7', dark: '#2A3A62' }, strength: 0.9 },
};
const RIVER = ['#6C63C9', '#3F7FC0', '#B0679F', '#4FA3A8']; // What the river of stars glows in, bit by bit along it.
const STAR_TINTS = ['#FFFFFF', '#CFE0FF', '#FFE6C4', '#E4D4FF'];

/** Where the river of stars is at a height: it winds up from the horizon on the right. */
const riverAt = (y, width) => width * (0.62 + 0.3 * Math.sin(y / 74 + 0.9));

function glow(c, x, y, radius, colour, strength) {
  const g = c.createRadialGradient(x, y, 0, x, y, radius);
  [
    [0, 1],
    [0.45, 0.42],
    [1, 0],
  ].forEach(([at, share]) => g.addColorStop(at, rgba(colour, strength * share)));
  c.fillStyle = g;
  c.fillRect(x - radius, y - radius, radius * 2, radius * 2);
}

/** A ball lit from the upper left, its far side sinking into the sky. */
function ball(c, x, y, radius, { lit, dark }, strength) {
  const g = c.createRadialGradient(x - radius * 0.5, y - radius * 0.55, radius * 0.1, x - radius * 0.25, y - radius * 0.3, radius * 1.45);
  g.addColorStop(0, rgba(lit, strength));
  g.addColorStop(0.5, rgba(lit, strength * 0.8));
  g.addColorStop(1, rgba(dark, strength * 0.55));
  c.fillStyle = g;
  c.beginPath();
  c.arc(x, y, radius, 0, TAU);
  c.fill();
}

function ringedPlanet(c, x, y, radius, colours, strength) {
  const ring = (from, to) => {
    [
      [2.05, 0.16, 0.5],
      [1.78, 0.24, 0.85],
      [1.5, 0.1, 0.4],
    ].forEach(([out, wide, share]) => {
      c.strokeStyle = rgba(colours.ring, strength * share);
      c.lineWidth = radius * wide;
      c.beginPath();
      c.ellipse(0, 0, radius * out, radius * out * 0.27, 0, from, to);
      c.stroke();
    });
  };
  c.save();
  c.translate(x, y);
  c.rotate(-0.38);
  ring(Math.PI, TAU); // Behind the planet,
  c.rotate(0.38);
  ball(c, 0, 0, radius, colours, Math.min(1, strength * 1.1));
  c.save();
  c.beginPath();
  c.arc(0, 0, radius, 0, TAU);
  c.clip();
  c.rotate(-0.38);
  [-0.42, -0.1, 0.3].forEach((at, i) => {
    c.fillStyle = rgba(colours.dark, strength * (0.12 + i * 0.05));
    c.fillRect(-radius, radius * at, radius * 2, radius * (0.12 + i * 0.05));
  });
  c.restore();
  c.rotate(-0.38);
  ring(0, Math.PI); // and in front of it.
  c.restore();
}

function starRiver(c, width, top, foot, random) {
  c.save();
  c.globalCompositeOperation = 'lighter';
  for (let y = foot; y > top; y -= 13) {
    const thin = Math.min(1, (foot - y) / 60); // It comes up out of the haze over the water.
    glow(c, riverAt(y, width) + (random() - 0.5) * 22, y, 26 + random() * 24, RIVER[Math.floor(random() * RIVER.length)], 0.17 * thin);
  }
  c.restore();
  const dust = Math.round((foot - top) * 1.5);
  for (let i = 0; i < dust; i++) {
    const y = top + random() * (foot - top);
    const aside = (random() + random() + random() - 1.5) * 34;
    c.fillStyle = rgba(STAR_TINTS[i % 4], (0.2 + random() * 0.45) * Math.min(1, (foot - y) / 60));
    c.fillRect(riverAt(y, width) + aside, y, 0.55, 0.55);
  }
}

function stars(c, width, top, foot, random) {
  const count = Math.round((width * (foot - top)) / 420);
  for (let i = 0; i < count; i++) {
    const [x, y] = [random() * width, top + random() * (foot - top)];
    const bright = random() ** 5; // Few are bright.
    const tint = STAR_TINTS[Math.floor(random() * 4)];
    if (bright > 0.55) glow(c, x, y, 2.6 + bright * 2.6, tint, 0.42);
    c.fillStyle = rgba(tint, 0.4 + bright * 0.6);
    c.beginPath();
    c.arc(x, y, 0.32 + bright * 0.62, 0, TAU);
    c.fill();
  }
}

/** Paint it over a scene's own sky, from the top of `area` to `horizon`, before anything stands in it. */
export function paintWindowSky(c, sky, { look, area: { width, top }, horizon }) {
  const { high, deep, planet, moon, strength } = LOOKS[look];
  const random = randomFrom(231);
  const foot = horizon - 26;
  c.fillStyle = vertical(c, top, foot, [
    [0, rgba(high, deep)],
    [0.6, rgba(high, deep * 0.4)],
    [1, rgba(high, 0)],
  ]);
  c.fillRect(0, top, width, foot - top);
  if (look === 'night') {
    sky.add({ z: -5, left: -64, right: width + 64, bottom: foot + 50 }, (x) => starRiver(x, width, top, foot, random));
    sky.add({ z: -4, left: -6, right: width + 6, bottom: foot + 6 }, (x) => stars(x, width, top, foot, random));
  }
  // Leave enough space for each body to disappear completely before it rises on the right.
  const x = width * 0.34;
  sky.add({ z: -3, left: x - 62, right: x + 62, top: -190, bottom: -66, period: width + 124 }, (c) => {
    glow(c, x, -128, 62, planet.lit, 0.16);
    ringedPlanet(c, x, -128, 19, planet, strength);
  });
  const mx = width * 0.6;
  sky.add({ z: -2.5, left: mx - 6, right: mx + 6, top: -52, bottom: -40, period: width + 12 }, (c) => ball(c, mx, -46, 5.4, moon, strength));
}
