// Whether anyone can be looking: the document is shown and its window has the focus. While neither, nothing
// on the page moves: scripts ask here, and the styles rest under html[data-resting].

export function createAwake({ document, window }) {
  const heard = new Set();
  const now = () => !document.hidden && document.hasFocus();
  let awake = null;
  function check(leaving) {
    const next = leaving ? false : now();
    if (next === awake) return;
    const first = awake === null;
    awake = next;
    if (awake) delete document.documentElement.dataset.resting;
    else document.documentElement.dataset.resting = '';
    if (!first) heard.forEach((listener) => listener(awake));
  }
  check();
  // hasFocus() may still say yes while the blur is being told.
  window.addEventListener('blur', () => check(true));
  window.addEventListener('focus', () => check());
  document.addEventListener('visibilitychange', () => check());
  return { is: () => awake, onChange: (listener) => heard.add(listener) };
}
