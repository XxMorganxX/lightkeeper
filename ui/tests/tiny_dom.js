// node --test has no DOM: a small stand-in with just what the pages under test use. Importing it installs it.
export class Node {
  constructor(nodeName, nodeType = 1) { Object.assign(this, { nodeName: nodeName.toUpperCase(), nodeType, childNodes: [], attrs: new Map(), listeners: {}, parentNode: null, data: '' }); }
  // What was typed or picked, and until then what the markup says.
  get value() {
    if (this.typed !== undefined) return this.typed;
    if (this.nodeName !== 'SELECT') return this.getAttribute('value') || '';
    const options = this.childNodes.filter((node) => node.nodeName === 'OPTION');
    return (options.find((node) => node.attrs.has('selected')) || options[0])?.getAttribute('value') || '';
  }
  set value(text) { this.typed = text; }
  get dataset() { return new Proxy({}, { set: (_, key, value) => { this.setAttribute(`data-${key}`, value); return true; } }); }
  set className(value) { this.setAttribute('class', value); }
  get hidden() { return this.attrs.has('hidden'); }
  set hidden(on) { if (on) this.attrs.set('hidden', ''); else this.attrs.delete('hidden'); }
  get textContent() { return this.nodeType === 3 ? this.data : this.childNodes.map((node) => node.textContent).join(''); }
  set textContent(text) { this.replaceChildren(String(text)); }
  getAttributeNames() { return [...this.attrs.keys()]; }
  getAttribute(name) { return this.attrs.has(name) ? this.attrs.get(name) : null; }
  setAttribute(name, value) {
    this.attrs.set(name, String(value));
    if (name === 'id') byIds.set(String(value), this);
  }
  removeAttribute(name) { this.attrs.delete(name); }
  addEventListener(name, listener) { (this.listeners[name] ||= []).push(listener); }
  removeChild(node) { this.childNodes.splice(this.childNodes.indexOf(node), 1); node.parentNode = null; return node; }
  insertBefore(node, before) {
    if (node.parentNode) node.parentNode.removeChild(node);
    this.childNodes.splice(before ? this.childNodes.indexOf(before) : this.childNodes.length, 0, node);
    node.parentNode = this;
  }
  append(...nodes) { for (const node of nodes) this.insertBefore(typeof node === 'string' ? document.createTextNode(node) : node, null); }
  replaceChildren(...nodes) { while (this.childNodes.length) this.removeChild(this.childNodes[0]); this.append(...nodes); }
  querySelectorAll() { return []; }
  focus() {}
  showModal() { this.open = true; }
  close() { this.open = false; }
}
const byIds = new Map();
globalThis.Node = Node;
globalThis.document = {
  createElement: (tag) => new Node(tag),
  createElementNS: (_, tag) => new Node(tag),
  createTextNode: (text) => Object.assign(new Node('#text', 3), { data: text }),
  getElementById: (id) => { if (!byIds.has(id)) byIds.set(id, new Node('div')); return byIds.get(id); },
};
