'use strict';
// A small fake page for running ui.js under Node, with no browser and no dependency.
//
// It builds one fake element for every id in index.html, gives each <input> and <select> a
// value, turns each label into the text `label[for="id"]` returns, and runs model.js,
// presets.js, and ui.js in one context, as the page loads them. It supports only what ui.js
// uses: getElementById, createElement, createTextNode, querySelector for a label, and
// querySelectorAll for 'tbody tr', plus textContent, appendChild, removeChild, firstChild,
// lastChild, setAttribute, className, value, validity, addEventListener,
// window.addEventListener, and window.setInterval.
//
// It is not a browser: it does not lay anything out or check styles. Browser behavior is
// checked separately, in headless Chrome and Edge, and noted in the session logs.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const WEB = path.join(__dirname, '..', '..');
const html = fs.readFileSync(path.join(WEB, 'index.html'), 'utf8');

// The page warns about stale presets from the day's date, so the fake page always runs on one day,
// before any shipped preset is stale (move it forward when presets are re-read). A test of
// staleness changes a preset's dates instead.
const CLOCK = "Date = class extends Date { constructor(...args) { if (args.length) { super(...args); } " +
  "else { super(2026, 11, 2, 12); } } };";

class FakeNode {
  constructor(tag) {
    this.tagName = tag;
    this.children = [];
    this.ownText = '';
    this.attrs = {};
    this.className = '';
    this.value = '';
    this.validity = { badInput: false };
    this.listeners = {};
  }
  get textContent() { return this.ownText + this.children.map((c) => c.textContent).join(''); }
  // As in a browser: the children are replaced by one text node (by none for ''), which
  // firstChild sees and removeChild can take away.
  set textContent(text) {
    if (this.tagName === '#text') { this.ownText = String(text); return; }
    this.children = [];
    if (String(text) !== '') {
      const node = new FakeNode('#text');
      node.ownText = String(text);
      this.children.push(node);
    }
  }
  get firstChild() { return this.children.length ? this.children[0] : null; }
  get lastChild() { return this.children.length ? this.children[this.children.length - 1] : null; }
  appendChild(node) { this.children.push(node); return node; }
  removeChild(node) { this.children.splice(this.children.indexOf(node), 1); return node; }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  getAttribute(name) { return name in this.attrs ? this.attrs[name] : null; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  querySelectorAll(selector) {
    if (selector !== 'tbody tr') { throw new Error('fake page: unsupported selector ' + selector); }
    const rows = [];
    const visit = (node) => {
      node.children.forEach((child) => {
        if (child.tagName === 'tbody') { child.children.forEach((r) => { if (r.tagName === 'tr') { rows.push(r); } }); }
        visit(child);
      });
    };
    visit(this);
    return rows;
  }
  // Descendants with a tag name, for the tests.
  all(tag) {
    const found = [];
    const visit = (node) => node.children.forEach((c) => { if (c.tagName === tag) { found.push(c); } visit(c); });
    visit(this);
    return found;
  }
}

function loadPage() {
  const nodes = {};
  const labels = {};
  const idRe = /<(\w+)\b[^>]*\bid="([^"]+)"/g;
  let m;
  while ((m = idRe.exec(html)) !== null) { nodes[m[2]] = new FakeNode(m[1]); }
  const labelRe = /<label\b[^>]*\bfor="([^"]+)"[^>]*>([\s\S]*?)<\/label>/g;
  while ((m = labelRe.exec(html)) !== null) { labels[m[1]] = m[2].replace(/<[^>]+>/g, '').trim(); }
  // An <input value="5"> starts with that value.
  const valueRe = /<input\b[^>]*\bid="([^"]+)"[^>]*\bvalue="([^"]*)"/g;
  while ((m = valueRe.exec(html)) !== null) { nodes[m[1]].value = m[2]; }

  const document = {
    getElementById: (id) => nodes[id] || null,
    createElement: (tag) => new FakeNode(tag),
    createTextNode: (text) => { const n = new FakeNode('#text'); n.ownText = String(text); return n; },
    querySelector: (selector) => {
      const match = /^label\[for="([^"]+)"\]$/.exec(selector);
      if (!match || !(match[1] in labels)) { return null; }
      const label = new FakeNode('label');
      label.textContent = labels[match[1]];
      return label;
    }
  };
  const windowListeners = {};
  const timers = [];
  const window = {
    addEventListener: (type, fn) => { (windowListeners[type] = windowListeners[type] || []).push(fn); },
    setInterval: (fn, ms) => { timers.push({ fn, ms }); return timers.length; }
  };
  const context = vm.createContext({ document, console, window });
  vm.runInContext(CLOCK, context);
  for (const file of ['model.js', 'presets.js', 'ui.js']) {
    vm.runInContext(fs.readFileSync(path.join(WEB, file), 'utf8'), context, { filename: file });
  }

  // What a browser does with an exception in an event handler: report it and carry on.
  const uncaught = [];
  function fire(listeners, event) {
    (listeners || []).forEach((fn) => {
      try { fn(event); } catch (error) { uncaught.push(error); }
    });
  }
  function type(id, value) {
    nodes[id].value = String(value);
    fire(nodes[id].listeners.input, { target: nodes[id] });
  }
  // Choosing an option in a select.
  function choose(id, value) {
    nodes[id].value = String(value);
    fire(nodes[id].listeners.change, { target: nodes[id] });
  }
  // The window's pageshow event: after the first load, and after Back or Forward.
  function show() { fire(windowListeners.pageshow, { persisted: false }); }
  // setDay moves the page's clock to another day (month 1 to 12); tick runs the repeating timers once.
  function setDay(year, month, day) {
    vm.runInContext(CLOCK.replace('super(2026, 11, 2, 12)', 'super(' + [year, month - 1, day, 12] + ')'), context);
  }
  function tick() { fire(timers.map((timer) => timer.fn)); }
  return {
    setDay,
    tick,
    timers,
    byId: (id) => nodes[id],
    text: (id) => nodes[id].textContent,
    type,
    choose,
    show,
    fill(values) { Object.keys(values).forEach((id) => type(id, values[id])); },
    uncaught,
    context
  };
}

module.exports = { loadPage };
