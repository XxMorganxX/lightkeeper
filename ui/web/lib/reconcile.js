// Re-rendering without replacing what a person is using.
//
// The board and the lantern room are drawn again on every refresh and live event. Rebuilding
// them from scratch replaced every node each time: a click whose mousedown and mouseup fell on
// either side of a refresh was lost, focus fell to <body>, a screen reader lost its place (and
// the live region re-announced), and an open disclosure closed. Automation saw the same thing:
// the Release button it had found was detached before it could be clicked.
//
// So a render builds fresh nodes as before, then patches them onto the nodes already shown.
// A shown node is kept when the fresh one is the same kind of thing (same tag, same class, same
// key); its attributes and text are updated in place. Listeners stay those of the kept node, so
// callers only patch nodes whose handlers mean the same thing for the same key (a slip's handlers
// act on its job id; the lantern room's read the current view when clicked).
//
// Only plain node methods are used, so the tests can run without a browser.

const ELEMENT_NODE = 1;
const TEXT_NODE = 3;

function keyOf(node) {
  if (node.nodeType !== ELEMENT_NODE) return null;
  return node.getAttribute('data-job-id') || node.getAttribute('data-key') || null;
}

function sameKind(shown, fresh) {
  if (shown.nodeType !== fresh.nodeType) return false;
  if (shown.nodeType === TEXT_NODE) return true;
  if (shown.nodeType !== ELEMENT_NODE) return false;
  return shown.nodeName === fresh.nodeName
    && shown.getAttribute('class') === fresh.getAttribute('class')
    && keyOf(shown) === keyOf(fresh);
}

// State the person set on the node, which a fresh node knows nothing about.
function isUserState(node, name) {
  return node.nodeName === 'DETAILS' && name === 'open';
}

function patchNode(shown, fresh) {
  if (shown.nodeType === TEXT_NODE) {
    if (shown.data !== fresh.data) shown.data = fresh.data;
    return;
  }
  for (const name of shown.getAttributeNames()) {
    if (fresh.getAttribute(name) === null && !isUserState(shown, name)) shown.removeAttribute(name);
  }
  for (const name of fresh.getAttributeNames()) {
    const value = fresh.getAttribute(name);
    if (shown.getAttribute(name) !== value) shown.setAttribute(name, value);
  }
  // A textarea's children are only its default value; what was typed lives in .value.
  if (shown.nodeName === 'TEXTAREA') return;
  morphChildren(shown, Array.from(fresh.childNodes));
}

/**
 * Make `parent`'s children exactly `nodes`, in order. Nodes already in the right place are not
 * touched, so focus, selection and the pointer's target stay where they are.
 */
export function placeChildren(parent, nodes) {
  const wanted = new Set(nodes);
  for (const child of Array.from(parent.childNodes)) if (!wanted.has(child)) parent.removeChild(child);
  nodes.forEach((node, index) => {
    const current = parent.childNodes[index];
    if (current !== node) parent.insertBefore(node, current || null);
  });
}

/**
 * Patch `parent`'s children to look like `freshNodes`, keeping every shown node that matches.
 * Keyed nodes (data-job-id or data-key) match by key wherever they are; others by position.
 */
export function morphChildren(parent, freshNodes) {
  const shown = Array.from(parent.childNodes);
  const byKey = new Map();
  for (const node of shown) {
    const key = keyOf(node);
    if (key && !byKey.has(key)) byKey.set(key, node);
  }
  const used = new Set();
  const result = freshNodes.map((fresh, index) => {
    const key = keyOf(fresh);
    const candidate = key ? byKey.get(key) : shown[index];
    if (candidate && !used.has(candidate) && (key || !keyOf(candidate)) && sameKind(candidate, fresh)) {
      used.add(candidate);
      patchNode(candidate, fresh);
      return candidate;
    }
    return fresh;
  });
  placeChildren(parent, result);
}
