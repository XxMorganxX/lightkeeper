// When the shore grows by itself: the longer its part of the page goes unused, the more
// of the larger scene shows. Time only; what counts as use is for living_shore.js to say.

const STEEPNESS = 4; // It grows e times as fast after each quarter of the time.

export function createIdleGrowth({ waitSeconds, growSeconds }) {
  let unused = 0;
  return {
    /**
     * Returns how much has grown, from 0 to 1, or null while it stays small. `used` starts the wait
     * again; `held` stops the clock where it is.
     */
    step(seconds, { used, held }) {
      if (used) unused = 0;
      else if (!held) unused += seconds;
      if (unused < waitSeconds) return null;
      return Math.expm1(STEEPNESS * Math.min(1, (unused - waitSeconds) / growSeconds)) / Math.expm1(STEEPNESS);
    },
    reset() {
      unused = 0;
    },
  };
}

/** How long the app has been out of focus. By the clock, since a window that is covered draws no frames. */
export function createTimeAway({ now, hasFocus }) {
  let since = hasFocus() ? null : now();
  return {
    leave() {
      since ??= now();
    },
    /** Seconds away since this was last asked. */
    take() {
      if (since === null) return 0;
      const seconds = (now() - since) / 1000;
      since = hasFocus() ? null : now();
      return seconds;
    },
  };
}

/** How far out the fog is then. It starts at the sidebar's edge: nothing before that would show. */
export const reachFor = (grown, homeShare) => homeShare + (1 - homeShare) * grown;
