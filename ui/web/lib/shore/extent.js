// How much more of the world the scene shows past its place in the sidebar, and when it gets out of
// the way. Geometry only: boxes are `{left, right, top, bottom}` in window pixels,
// areas `{width, top}` in picture units. The shore's own place, `home`, also has a `width`: that of
// the scene as it is drawn there. In a low place it is less than the place itself, and the scene's
// foot, `bottom`, is below it.
import { HOME_AREA, SCENE } from './shore.js';

const WINDOW_SHARE = 0.6; // The most of the window's width it may cover.
const TOP_GAP = 16;
const FOOT_SPARE = 0.22; // How much of the scene's foot can be left out, for each part of its height there is no room for.
const LEAST_SIZE = 0.5; // Smaller than this the lighthouse is a speck.
const LEAST_HEIGHT = 44; // Pixels. In a lower place there would be only the rim.

/**
 * The part of `beyond` that fits the window, or null when none does. The scene is not magnified:
 * its bottom left corner stays as it is in the sidebar, and there is more above it and to its right.
 */
export function extendedArea(home, viewport, beyond, scale) {
  const unit = home.width / SCENE.width;
  const width = Math.min(beyond.width, SCENE.width * scale, (viewport.width * WINDOW_SHARE) / unit);
  if (!(width > SCENE.width)) return null;
  const top = Math.min(HOME_AREA.top, Math.max(beyond.top, SCENE.height - (home.bottom - TOP_GAP) / unit));
  return { width, top, wide: true };
}

/**
 * How the scene lies in a place this size. `size` is how large it is drawn, 1 being as wide as
 * the place: in a low one it is smaller, and more of the world shows beside it. `sunk` is how many
 * pixels of its foot, which is rock and water, are then below the place. The lamp always shows.
 */
export function sceneInWindow({ width, height }) {
  if (!width || !height) return { size: 1, sunk: 0 };
  const full = (width * SCENE.height) / SCENE.width;
  const low = Math.max(0, 1 - height / full);
  const size = Math.min(1, Math.max(LEAST_SIZE, height / (full * (1 - low * FOOT_SPARE))));
  return { size, sunk: Math.max(0, full * size - height) };
}

/** The top of what shows of the scene lying so, in picture units: below 0 in a place higher than the scene, which has more sky. */
export function topOfView({ width, height }, { size, sunk }) {
  if (!width) return HOME_AREA.top;
  return Math.min(HOME_AREA.top, SCENE.height - ((height + sunk) * SCENE.width) / (width * size));
}

/** Whether there is room for more than the rim of the window. */
export const opensAt = (height) => height >= LEAST_HEIGHT;

/** The part that fills the sidebar and no more: as wide as it, and up to the top of the window. Null when the scene fills it already. */
export function columnArea(home) {
  const unit = home.width / SCENE.width;
  const top = SCENE.height - home.bottom / unit;
  return top < HOME_AREA.top ? { width: (home.right - home.left) / unit, top, wide: true, column: true } : null;
}

/** Where that area is in the window. */
export function areaBox(home, { width, top }) {
  const unit = home.width / SCENE.width;
  return { left: home.left, right: home.left + width * unit, top: home.bottom - (SCENE.height - top) * unit, bottom: home.bottom };
}

const distance = ({ x, y }, box) =>
  Math.hypot(Math.max(box.left - x, 0, x - box.right), Math.max(box.top - y, 0, y - box.bottom));

export const isOver = (point, box) => distance(point, box) === 0;

/** True when the pointer is on or within `margin` of what the scene covers beyond its usual place. */
export function isNearExtension(point, home, extended, margin) {
  if (isOver(point, home)) return false;
  const above = { ...extended, bottom: home.top };
  const beside = { ...extended, left: home.right };
  return Math.min(distance(point, above), distance(point, beside)) <= margin;
}
