// Day or night.
import { parts } from './state.js';

const LOOK_CHECK_MS = 30000;

/** The look changes by itself at sunrise and sundown. */
export function setUpLook() {
  const check = () => {
    const look = window.lightkeeperDaylight.lookAt(new Date());
    if (document.documentElement.dataset.theme !== look) document.documentElement.dataset.theme = look;
    parts.shore?.show(look);
    parts.scenery?.look();
  };
  setInterval(check, LOOK_CHECK_MS);
  // A computer that slept through sundown catches up when it is looked at again.
  document.addEventListener('visibilitychange', () => { if (!document.hidden) check(); });
  check();
  return check;
}
