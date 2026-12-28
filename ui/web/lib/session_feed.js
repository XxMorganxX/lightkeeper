// Reads every session at work, again and again, but only while somebody can see what is drawn from it: Flow
// (lib/flow_page.js) and the map in Terminals (lib/session_map.js).
import { nowSeconds } from './format.js';

const CLOCK_SLACK_SECONDS = 2;
const PATIENCE_AFTER_ERROR = 3;

/**
 * @param read `() => Promise<{now, sessions, checks}>`
 * @param onError given what a read failed with, answers `{over, words}`: whether to stop asking, and what to say
 * @param onRead called after each read, whatever came of it, while it is on screen
 */
export function createSessionFeed({ read, onError, onRead, pollMs }) {
  let answer = null; // null until the service has answered once
  let offset = 0; // this clock minus the service's
  let problem = '';
  let over = false; // the page's own session ended: nothing more can be read
  let visible = false;
  let reading = false;
  let timer = null;

  function schedule(delay) {
    if (timer !== null) clearTimeout(timer);
    timer = visible && !over && !document.hidden ? setTimeout(refresh, delay) : null;
  }

  async function refresh() {
    timer = null;
    if (reading) return;
    reading = true;
    try {
      const got = await read();
      const drift = nowSeconds() - got.now;
      // Held steady, or every answer's delay would move every clock on the page.
      if (answer === null || Math.abs(drift - offset) > CLOCK_SLACK_SECONDS) offset = drift;
      answer = { ...got, sessions: Array.isArray(got.sessions) ? got.sessions : [], checks: Array.isArray(got.checks) ? got.checks : [] };
      problem = '';
    } catch (err) {
      const said = onError(err);
      over = said.over;
      problem = said.words || 'The sessions could not be read. Trying again.';
    } finally {
      reading = false;
    }
    if (!visible) return;
    onRead();
    schedule(problem ? pollMs * PATIENCE_AFTER_ERROR : pollMs);
  }

  document.addEventListener('visibilitychange', () => schedule(0));

  return {
    answer: () => answer,
    problem: () => problem,
    offset: () => offset,
    /** The service's clock, as every time in the answer is. */
    now: () => nowSeconds() - offset,
    /** Whether what is drawn from it is on screen: only then is anything read. */
    setVisible(on) {
      if (visible === Boolean(on)) return;
      visible = Boolean(on);
      schedule(0);
    },
  };
}
