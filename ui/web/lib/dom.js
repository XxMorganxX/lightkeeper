// The only way the page builds markup. Everything shown from the service (titles, prompts,
// notes, summaries, transcripts) is untrusted text, so this never parses HTML: strings become
// text nodes, and attributes are set one by one. Links are made only by the caller, from a URL
// it has already checked. Bidirectional and control characters in any string shown are made
// visible (lib/visible_text.js), so job text cannot reorder itself or what sits next to it.
import { visibleText } from './visible_text.js';

/**
 * el('p', { class: 'x', dataset: { tone: 'lamp' }, on: { click } }, 'text', childNode)
 */
export function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (value === undefined || value === null || value === false) continue;
    if (name === 'class') node.className = value;
    else if (name === 'dataset') {
      // A missing value means no attribute, not data-x="undefined".
      for (const [key, data] of Object.entries(value)) if (data !== undefined && data !== null) node.dataset[key] = data;
    }
    else if (name === 'on') for (const [event, handler] of Object.entries(value)) node.addEventListener(event, handler);
    else if (name === 'text') node.textContent = visibleText(value);
    else if (name === 'style' || name.startsWith('on')) throw new Error(`el(): ${name} is not allowed`);
    else if (value === true) node.setAttribute(name, '');
    else node.setAttribute(name, visibleText(value));
  }
  append(node, children);
  return node;
}

const SVG_NAMESPACE = 'http://www.w3.org/2000/svg';

/**
 * svg('circle', { class: 'mk', cx: '40%', cy: 13, r: 4.5 })
 * Drawings are positioned with attributes, never styles: the page's CSP allows no inline style.
 */
export function svg(tag, attributes = {}, ...children) {
  const node = document.createElementNS(SVG_NAMESPACE, tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (value === undefined || value === null || value === false) continue;
    if (name === 'style' || name.startsWith('on')) throw new Error(`svg(): ${name} is not allowed`);
    node.setAttribute(name, visibleText(String(value)));
  }
  append(node, children);
  return node;
}

/** Appends one child or a (nested) list of children. */
export function append(node, children) {
  const list = Array.isArray(children) ? children.flat(Infinity) : [children];
  for (const child of list) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(visibleText(child)));
  }
  return node;
}

export function clear(node) {
  node.replaceChildren();
  return node;
}

export function byId(id) {
  return document.getElementById(id);
}
