// Small pieces that several pages draw with.
import { el } from '../lib/dom.js';

export function capital(text) {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function more(label, ...nodes) {
  return nodes.flat().some(Boolean) ? el('details', { class: 'fold more', dataset: { key: label } },
    el('summary', {}, label), el('div', { class: 'expanded' }, nodes)) : null;
}

export function excerpt(text, limit = 180) {
  const plain = text.trim().replace(/\s+/g, ' ');
  if (plain.length <= limit) return plain;
  return plain.slice(0, limit).replace(/\s+\S*$/, '') + '…';
}
