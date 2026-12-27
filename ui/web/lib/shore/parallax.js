// The sky shares the birds' perspective: farther behind the lamp means a more negative z.
// Paint each strip once, including any glow outside its repeat width.
import { sizeAt } from './flock.js';

const SPEED = 12; // Picture units per second at the lamp (z = 0).

export function createSky(area, scale) {
  const strips = [];
  function add({ z, left = 0, right = area.width, top = area.top, bottom, period = area.width }, paint) {
    top = Math.max(top, area.top);
    if (bottom <= top) return;
    const tile = document.createElement('canvas');
    tile.width = Math.ceil((right - left) * scale);
    tile.height = Math.ceil((bottom - top) * scale);
    const c = tile.getContext('2d');
    c.setTransform(scale, 0, 0, scale, -left * scale, -top * scale);
    paint(c);
    strips.push({ tile, z, left, top, period });
    strips.sort((a, b) => a.z - b.z);
  }

  // Draw in device pixels. Start with the leftmost copy that still overlaps the view.
  function draw(c, seconds, gaze) {
    for (const { tile, z, left, top, period } of strips) {
      const step = period * scale;
      let x = ((left + (gaze.x - SPEED * seconds) * sizeAt(z)) * scale) % step;
      if (x + tile.width <= 0) x += step;
      while (x + tile.width > step) x -= step;
      const y = (top - area.top + gaze.y) * scale;
      for (; x < area.width * scale; x += step) c.drawImage(tile, x, y);
    }
  }
  return { add, draw };
}
