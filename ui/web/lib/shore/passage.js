// How solid a bird is while the scene grows and goes back. Geometry only.
import { smooth } from './brushes.js';
import { HOME_AREA, SCENE } from './shore.js';

const BIRD_ROOM = 14; // Picture units from the right edge in which a bird thins out when extended.
const SOFT = 0.15; // The fog's own edge, as a share of the whole.

/**
 * In the sidebar's part of the picture a bird is always solid. Past it, it is seen only where the
 * scenery has come out, and leaves through thin air and not past a straight edge. A scene kept
 * in the sidebar only grows up, so only height counts.
 */
export function birdShows({ x, y }, reach, area) {
  const above = smooth(HOME_AREA.top, HOME_AREA.top - BIRD_ROOM, y);
  const up = (SCENE.height - y) / (SCENE.height - area.top);
  if (area.column) return 1 - above + above * smooth(0, SOFT, reach * (1 + SOFT) - up);
  const home = Math.max(smooth(SCENE.width - BIRD_ROOM, SCENE.width, x), above);
  if (home === 0) return 1;
  const far = ((x / area.width) ** 4 + up ** 4) ** 0.25; // As fog.js measures it.
  const out = smooth(0, SOFT, reach * (1 + SOFT) - far) * (1 - smooth(area.width - BIRD_ROOM, area.width, x));
  return 1 - home + home * out;
}
