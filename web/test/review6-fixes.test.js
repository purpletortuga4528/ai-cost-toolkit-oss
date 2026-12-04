'use strict';
// Code review 6 of 2026-12-02, page findings 1 and 2. Run with `node --test` from web/.
const test = require('node:test');
const assert = require('node:assert');
const { loadPage } = require('./support/fakepage.js');

const GROUPS = [
  { group: 'tariff', select: 'o-tariff-preset', field: 'o-tariff', source: 'o-tariff-source' },
  { group: 'pue', select: 'o-pue-preset', field: 'o-pue', source: 'o-pue-source' }
];

function clean(page) { assert.deepStrictEqual(page.uncaught.map(String), []); }
function banner(page) { return page.text('stale-banner'); }

// ---- 1: a preset's number keeps the preset's warnings -----------------------------------------

test('1: choosing "Custom value" keeps the warning while the preset number stays in use', () => {
  for (const g of GROUPS) {
    for (const [change, warning] of [[{ as_of: '2020-01-01' }, /Stale preset: /], [{ tier: 'C' }, /is tier C: /]]) {
      const page = loadPage();
      // A published value: a scenario value never goes stale.
      const preset = page.context.PRESETS[g.group].filter((p) => p.kind !== 'scenario')[0];
      Object.assign(preset, change);
      page.choose(g.select, preset.id);
      assert.match(banner(page), warning, g.group);
      page.choose(g.select, 'custom');
      assert.strictEqual(page.byId(g.select).value, 'custom');
      assert.strictEqual(page.byId(g.field).value, String(preset.value));
      assert.match(banner(page), warning, g.group + ' after Custom value');
      page.type(g.field, '0.5');
      assert.strictEqual(banner(page), '', g.group + ' after another number');
      clean(page);
    }
  }
});

test('1: no warning for a preset within its shelf life, an empty field, or text', () => {
  const page = loadPage();
  const preset = page.context.PRESETS.tariff[0];
  preset.shelf_life_days = 100000;
  preset.tier = 'A';
  page.choose('o-tariff-preset', preset.id);
  page.choose('o-tariff-preset', 'custom');
  assert.strictEqual(banner(page), '');
  preset.as_of = '2020-01-01';
  preset.shelf_life_days = 1;
  for (const text of ['', 'abc', '0x1']) {
    page.type('o-tariff', text);
    assert.strictEqual(banner(page), '', JSON.stringify(text));
  }
  // The field is read as the results read it: 0x10 is not 16 there, so it is not 16 here.
  preset.value = 16;
  page.type('o-tariff', '0x10');
  assert.strictEqual(page.byId('o-tariff-preset').value, 'custom');
  assert.strictEqual(banner(page), '');
  // The same after Back, which puts the text and the choice back without an event.
  page.byId('o-tariff-preset').value = preset.id;
  page.show();
  assert.strictEqual(page.byId('o-tariff-preset').value, 'custom');
  assert.strictEqual(banner(page), '');
  page.type('o-tariff', '16.0');
  assert.match(banner(page), /Stale preset: /);
  clean(page);
});

test('1: a chosen preset is the one in use, even if another preset has the same number', () => {
  const page = loadPage();
  const [fresh, other] = page.context.PRESETS.pue.filter((p) => p.kind !== 'scenario');
  fresh.shelf_life_days = 100000;
  fresh.tier = 'A';
  Object.assign(other, { value: fresh.value, as_of: '2020-01-01', shelf_life_days: 1 });
  page.choose('o-pue-preset', fresh.id);
  assert.strictEqual(banner(page), '');
  // With no preset chosen, the number may be either one's, so both are warned about.
  page.choose('o-pue-preset', 'custom');
  assert.match(banner(page), /Stale preset: /);
  clean(page);
});

// ---- 2: the same words in another panel are announced ----------------------------------------

const RENTAL = { 'm-rate': '1', 'c-rate': '1', 'c-u': '0.5' };

function announced(page) { return page.text('announce'); }

test('2: a second panel with the same field error is announced, and both are named', () => {
  const page = loadPage();
  page.fill(Object.assign({ 'm-tps': 'abc' }, RENTAL));
  const first = announced(page);
  assert.match(first, /^Metered rental: Throughput per accelerator, tokens per second is not a number this page can hold\.$/);
  page.type('c-tps', 'abc');
  assert.notStrictEqual(announced(page), first);
  assert.match(announced(page), /Committed rental: Throughput per accelerator, tokens per second is not a number this page can hold\./);
  clean(page);
});

test('2: the same model error from two panels is announced for each', () => {
  const page = loadPage();
  page.fill({ 'm-rate': '-1', 'm-tps': '100' });
  page.fill({ 'c-rate': '-1', 'c-tps': '100', 'c-u': '0.5' });
  assert.match(announced(page), /Metered rental: Hourly rate must not be negative\./);
  assert.match(announced(page), /Committed rental: Hourly rate must not be negative\./);
  clean(page);
  const both = loadPage();
  both.fill({ 'o-tps': '1000', 'o-acc': '8', 'o-price': '30000', 'o-tdp': '700', 'o-tariff': '0.1',
    'o-pue': '1.2', 'o-u': '2' });
  both.fill({ 'c-rate': '1', 'c-tps': '100', 'c-u': '2' });
  assert.match(announced(both), /Owned hardware: Utilization u must be greater than 0 and at most 1\./);
  assert.match(announced(both), /Committed rental: Utilization u must be greater than 0 and at most 1\./);
  clean(both);
});

test('2: the strip and the break-evens are named too', () => {
  const page = loadPage();
  page.fill({ 'o-tps': '1000', 'o-acc': '8', 'o-price': '30000', 'o-tdp': '700', 'o-tariff': '0',
    'o-pue': '1.2', 'o-u': '0.5', 's-pue': 'abc', 'api-price': '1e-320' });
  page.fill({ 'c-rate': '1', 'c-tps': '100', 'c-u': '0.5' });
  assert.match(announced(page), /Owned hardware: Break-even, powered all year \(p = 1\), could not be calculated/);
  assert.match(announced(page), /Sensitivity strip: PUE: "abc" is not a number this page can hold\./);
  assert.match(announced(page), /Committed rental: Break-even could not be calculated/);
  clean(page);
});

test('2: the API price is one field, so its error is said once and names no panel', () => {
  const page = loadPage();
  page.fill({ 'm-rate': '1', 'm-tps': '100', 'c-rate': '1', 'c-tps': '100', 'c-u': '0.5', 'api-price': 'abc' });
  assert.strictEqual(announced(page), 'API price is not a number this page can hold.');
  // The other two states of that field are said on the page and are not errors.
  page.type('api-price', '0');
  assert.match(page.text('m-results'), /API price must be greater than 0 to compare\./);
  page.type('api-price', '');
  assert.match(page.text('m-results'), /Enter an API price above to see a comparison/);
  assert.strictEqual(announced(page), '');
  clean(page);
});
