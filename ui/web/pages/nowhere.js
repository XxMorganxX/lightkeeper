// An address that is no page's: core/router.js shows this for it.
import { state } from '../core/state.js';
import { byId, el } from '../lib/dom.js';

export default {
  name: 'nowhere',
  address: /^(?!)/, // opened by no address of its own
  draw() {
    if (state.screen !== 'nowhere') return;
    byId('nowhere').replaceChildren(el('header', { class: 'page-head' }, el('h1', { text: 'There is no such page' })),
      el('p', { class: 'empty' }, el('a', { class: 'link', href: '#today', text: 'Go to Today' })));
  },
};
