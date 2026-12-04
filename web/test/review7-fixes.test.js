'use strict';
// Code review 7 of 2026-12-03, findings 1 and 3 for the page (finding 2 is in page.test.js).
const test = require('node:test');
const assert = require('node:assert');
const { loadPage } = require('./support/fakepage.js');

// The fake page starts on 2026-12-02. This preset is fresh then and stale from 2026-12-07.
function aging() {
  const page = loadPage();
  const preset = page.context.PRESETS.tariff.filter((p) => p.kind !== 'scenario')[0];
  preset.as_of = '2026-12-01';
  preset.shelf_life_days = 5;
  preset.tier = 'A';
  page.show(); // draws the lines with these dates
  return { page, preset };
}
const banner = (page) => page.text('stale-banner');
const STALE = /Stale preset: .*19 days ago/;

function allDatesMoved(page) {
  assert.match(banner(page), STALE);
  assert.match(page.text('presets-table'), /Presets, as of 2026-12-20/);
  assert.match(page.text('presets-table'), /STALE/);
  assert.deepStrictEqual(page.uncaught.map(String), []);
}

const WAYS = {
  'typing in another field': (page) => page.type('m-rate', '1'),
  'choosing the preset again': (page, preset) => page.choose('o-tariff-preset', preset.id),
  'doing nothing until the timer runs': (page) => page.tick(),
  'showing the page again': (page) => page.show()
};

Object.keys(WAYS).forEach((way) => {
  test('1: a preset that turns stale while the page is open is flagged: ' + way, () => {
    const { page, preset } = aging();
    page.choose('o-tariff-preset', preset.id);
    assert.strictEqual(banner(page), '');
    assert.match(page.text('o-tariff-source'), /age 1 day\./);
    page.setDay(2026, 12, 20);
    WAYS[way](page, preset);
    allDatesMoved(page);
    assert.match(page.text('o-tariff-source'), /age 19 days/);
  });
});

test('1: the new day keeps "Custom value" chosen and reaches the sensitivity strip', () => {
  const { page, preset } = aging();
  page.fill({ 'o-tps': '1000', 'o-acc': '8', 'o-price': '30000', 'o-tdp': '700', 'o-pue': '1.5', 'o-u': '0.5',
    's-tariff': String(preset.value) });
  page.choose('o-tariff-preset', preset.id);
  page.choose('o-tariff-preset', 'custom');
  assert.ok(!/Stale/.test(page.text('s-results')));
  page.setDay(2026, 12, 20);
  page.tick();
  assert.strictEqual(page.byId('o-tariff-preset').value, 'custom');
  assert.strictEqual(page.text('o-tariff-source'), 'Custom value: no source.');
  assert.match(page.text('s-results'), STALE);
  allDatesMoved(page);
});

test('1: the second preset field follows the day too', () => {
  const page = loadPage();
  const preset = page.context.PRESETS.pue.filter((p) => p.kind !== 'scenario')[0];
  preset.as_of = '2026-12-01';
  preset.shelf_life_days = 5;
  page.choose('o-pue-preset', preset.id);
  page.setDay(2026, 12, 20);
  page.tick();
  assert.match(page.text('o-pue-source'), /age 19 days/);
  assert.match(banner(page), STALE);
});

test('1: a clock set back is followed too', () => {
  const { page, preset } = aging();
  page.setDay(2026, 12, 20);
  page.choose('o-tariff-preset', preset.id);
  assert.match(banner(page), STALE);
  page.setDay(2026, 12, 3);
  page.tick();
  assert.strictEqual(banner(page), '');
  assert.match(page.text('presets-table'), /Presets, as of 2026-12-03/);
});

test('1: the timer runs at least once a minute and does nothing within a day', () => {
  const { page, preset } = aging();
  page.fill({ 'm-rate': '1', 'm-tps': '1000' });
  page.choose('o-tariff-preset', preset.id);
  assert.strictEqual(page.timers.length, 1);
  assert.ok(page.timers[0].ms >= 1000 && page.timers[0].ms <= 60000, String(page.timers[0].ms));
  const drawn = () => ['m-results', 'presets-table', 'o-tariff-source'].map((id) => page.byId(id).firstChild);
  const before = drawn();
  page.tick();
  drawn().forEach((node, i) => assert.strictEqual(node, before[i]));
  // Nor does typing redraw the dated lines, which would move focus off a link in them.
  const dated = () => drawn().slice(1);
  page.type('c-rate', '1');
  dated().forEach((node, i) => assert.strictEqual(node, before[i + 1]));
});

test('3: the fake page replaces text set through textContent, as a browser does', () => {
  const page = loadPage();
  const node = page.context.document.createElement('p');
  node.textContent = 'old';
  assert.notStrictEqual(node.firstChild, null);
  while (node.firstChild) { node.removeChild(node.firstChild); }
  assert.strictEqual(node.textContent, '');
  node.textContent = '';
  assert.strictEqual(node.firstChild, null);
  const text = page.context.document.createTextNode('a');
  text.textContent = 'b';
  assert.strictEqual(text.textContent, 'b');
  assert.strictEqual(text.firstChild, null);
});

test('3: a preset chosen after "Custom value" leaves no trace of the old line', () => {
  const page = loadPage();
  page.choose('o-tariff-preset', 'custom');
  assert.strictEqual(page.text('o-tariff-source'), 'Custom value: no source.');
  page.choose('o-tariff-preset', page.context.PRESETS.tariff[0].id);
  assert.ok(!/Custom value/.test(page.text('o-tariff-source')), page.text('o-tariff-source'));
});
