// Shows Markdown as an outline: the tree from lib/markdown.js, built with el(), so
// every word is a text node. No links are made: a link shows its words and then its address.
import { el } from './dom.js';
import { parseMarkdown } from './markdown.js';

function inline(nodes) {
  return nodes.map((node) => {
    if (node.t === 'text') return node.v;
    if (node.t === 'code') return el('code', { text: node.v });
    if (node.t === 'strong') return el('strong', {}, inline(node.c));
    if (node.t === 'em') return el('em', {}, inline(node.c));
    return el('span', { class: 'md-link' }, inline(node.c), el('span', { class: 'md-url', text: ` (${node.url})` }));
  });
}

function block(node) {
  switch (node.type) {
    case 'heading':
      // Inside a pane the text's own top heading sits below the pane's headings.
      return el(`h${Math.min(6, node.level + 3)}`, { class: `md-h md-h${Math.min(node.level, 4)}` }, inline(node.inline));
    case 'paragraph':
      return el('p', {}, inline(node.inline));
    case 'code':
      return el('pre', { class: 'md-code', tabindex: '0' }, el('code', { text: node.text }));
    case 'quote':
      return el('blockquote', {}, node.blocks.map(block));
    case 'rule':
      return el('hr', {});
    case 'table':
      return el('div', { class: 'md-table', tabindex: '0' }, el('table', {},
        el('thead', {}, el('tr', {}, node.head.map((cell) => el('th', {}, inline(cell))))),
        el('tbody', {}, node.rows.map((row) => el('tr', {}, row.map((cell) => el('td', {}, inline(cell))))))));
    default:
      return el(node.ordered ? 'ol' : 'ul', { class: 'md-list' }, node.items.map((item) => el('li', { dataset: { checked: item.checked === null ? undefined : String(item.checked) } },
        el('span', { class: 'md-item' },
          item.checked === null ? null : el('span', { class: 'visually-hidden', text: item.checked ? 'Done: ' : 'Not done: ' }),
          inline(item.inline)),
        item.children.map(block))));
  }
}

/**
 * @param {string} text Untrusted Markdown.
 * @param {{exact?: boolean}} options `exact` adds a fold holding the text exactly as written,
 *   for text a run is given: formatting must never be the only view of it.
 */
export function markdownView(text, { exact = false } = {}) {
  const source = typeof text === 'string' ? text : '';
  return el('div', { class: 'md' },
    parseMarkdown(source).map(block),
    exact && source ? el('details', { class: 'md-exact' }, el('summary', { text: 'Exact text' }), el('pre', { tabindex: '0', text: source })) : null);
}
