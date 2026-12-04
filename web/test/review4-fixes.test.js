'use strict';
// Code review 4 of 2026-12-02, page findings 1 to 5 (finding 6 strengthened two older tests).
// Run with `node --test` from web/.
const test = require('node:test');
const assert = require('node:assert');
const { loadPage } = require('./support/fakepage.js');
const model = require('../model.js');

const OWNED = { 'o-tps': '1000', 'o-acc': '8', 'o-price': '30000', 'o-tdp': '700', 'o-tariff': '0.0964',
  'o-pue': '1.2', 'o-u': '0.5' };
const RENTAL = { 'm-rate': '1', 'm-tps': '1000', 'c-rate': '1', 'c-tps': '1000', 'c-u': '0.5' };

function filled(values) {
  const page = loadPage();
  page.fill(values);
  assert.deepStrictEqual(page.uncaught.map(String), []);
  return page;
}

// ---- 1: a ratio too small to show says why ---------------------------------------------------

test('1: a ratio that underflows does not blame a small API price', () => {
  const page = filled({ 'm-rate': '1e-300', 'm-tps': '1000', 'api-price': '1e300' });
  const text = page.text('m-results');
  assert.ok(!/too small to compare/.test(text), text);
  assert.match(text, /rental cost .* is far below the API price you entered \(\$1\.00e\+300 [^)]*\): the ratio is too small to show/);
  assert.match(page.text('announce'), /the ratio is too small to show/);
});

// ---- 2: every failure that is shown is announced ---------------------------------------------

test('2: a failed owned break-even reaches the alert region with no other panel filled', () => {
  // A tariff of 0, so that both rows of the table fail.
  const page = filled(Object.assign({ 'api-price': '1e-320' }, OWNED, { 'o-tariff': '0' }));
  assert.match(page.text('o-results'), /cannot be calculated/);
  const said = page.text('announce');
  assert.match(said, /Break-even, powered only while producing \(p = u\), could not be calculated: .*too large or too small/);
  assert.match(said, /Break-even, powered all year \(p = 1\), could not be calculated/);
});

test('2: a cut sensitivity list is announced', () => {
  const page = filled(Object.assign({ 's-years': Array(25).fill('5').join(', ') }, OWNED));
  assert.match(page.text('announce'), /Amortization, years: only the first 20 values are used/);
});

// ---- 3: no break-even is claimed where the two never match -----------------------------------

const BE = { throughputPerAccelerator: 1000, accelerators: 8, amortizationYears: 5, tdpWatts: 700,
  tariff: 0.0964, pue: 1.2, apiPricePerMtok: 1 };

test('3: with no capital, owned hardware has no break-even: it is below the price at every u', () => {
  const be = model.ownedBreakEven(Object.assign({ unitPrice: 0, powered: 'equalsU' }, BE));
  assert.deepStrictEqual([be.utilization, be.reachable, be.belowAtEveryU], [null, false, true]);
  const free = model.ownedBreakEven(Object.assign({ unitPrice: 0, powered: 'always' }, BE, { tariff: 0 }));
  assert.deepStrictEqual([free.utilization, free.belowAtEveryU], [null, true]);
  const rented = model.committedBreakEven({ hourlyRate: 0, throughputPerAccelerator: 1000, apiPricePerMtok: 1 });
  assert.deepStrictEqual([rented.utilization, rented.reachable, rented.belowAtEveryU], [null, false, true]);
});

test('3: cases that do have a break-even, or none for the price, are unchanged', () => {
  const always = model.ownedBreakEven(Object.assign({ unitPrice: 0, powered: 'always' }, BE));
  assert.ok(always.utilization > 0 && always.belowAtEveryU === false);
  const dear = model.ownedBreakEven(Object.assign({ unitPrice: 0, powered: 'equalsU' }, BE,
    { apiPricePerMtok: 1e-9 }));
  assert.deepStrictEqual([dear.utilization, dear.belowAtEveryU], [null, false]);
});

test('3: the page does not print u < 0.001 for them', () => {
  const page = filled(Object.assign({}, OWNED, RENTAL, { 'o-price': '0', 'c-rate': '0', 'api-price': '1' }));
  assert.match(page.text('o-results'), /powered only while producing \(p = u\)none: owned hardware costs less than the API price at every u/);
  assert.match(page.text('o-results'), /powered all year \(p = 1\)u = /);
  assert.match(page.text('c-results'), /no break-even utilization against \$1\.00: .* costs less than the API price at every u/);
  assert.ok(!/u < 0\.001/.test(page.text('o-results') + page.text('c-results')));
});

// ---- 4: a stale preset value in the sensitivity strip ----------------------------------------

function presetOf(page, group, value) {
  return page.context.PRESETS[group].filter((p) => p.value === value)[0];
}

// The strip's defaults hold these preset values; the tariff and PUE typed by hand match none.
function stripPage(change) {
  const page = loadPage();
  change(page);
  page.fill(Object.assign({}, OWNED, { 'o-tariff': '0.2', 'o-pue': '1.3' }));
  assert.deepStrictEqual(page.uncaught.map(String), []);
  return page;
}

test('4: a stale preset value in the strip is warned about and announced', () => {
  for (const [group, value, title] of [['tariff', 0.0964, 'Tariff'], ['pue', 1.45, 'PUE']]) {
    const page = stripPage((p) => { presetOf(p, group, value).as_of = '2020-01-01'; });
    assert.strictEqual(page.text('stale-banner'), '', group);
    const warning = new RegExp(title + '[^:]*: Stale preset: ');
    assert.match(page.text('s-results'), warning);
    assert.match(page.text('announce'), warning);
  }
});

test('4: no warning when the value is within its shelf life or is not in the list', () => {
  const fresh = stripPage((p) => { presetOf(p, 'tariff', 0.0964).shelf_life_days = 100000; });
  assert.ok(!/Stale preset/.test(fresh.text('s-results')), fresh.text('s-results'));
  const removed = stripPage((p) => { presetOf(p, 'tariff', 0.0964).as_of = '2020-01-01'; });
  removed.type('s-tariff', '0.1, 0.2');
  assert.ok(!/Stale preset/.test(removed.text('s-results')), removed.text('s-results'));
});

test('4: a tier C preset value in the strip is warned about', () => {
  const page = stripPage((p) => { presetOf(p, 'tariff', 0.0964).tier = 'C'; });
  assert.match(page.text('s-results'), /is tier C: single, self-interested, or contested source/);
});

test('4: the strip does not call any preset current', () => {
  const page = loadPage();
  for (const id of ['s-pue-hint', 's-tariff-hint', 's-years-hint']) {
    assert.ok(!/current/i.test(page.text(id)), page.text(id));
  }
});

// ---- 5: negative zero ------------------------------------------------------------------------

test('5: a typed -0 is shown as 0 everywhere', () => {
  const page = filled(Object.assign({}, OWNED, RENTAL, { 'o-tdp': '-0', 'o-price': '-0', 'o-tariff': '-0',
    'm-rate': '-0', 'c-rate': '-0', 'api-price': '1', 's-tariff': '-0', 's-years': '5' }));
  // Each node's own text: run together, a cell that holds "-0" follows a letter or a digit.
  const ownTexts = (node) => [node.ownText].concat(...node.children.map(ownTexts));
  for (const id of ['o-results', 's-results', 'm-results', 'c-results']) {
    const texts = ownTexts(page.byId(id));
    assert.ok(texts.length > 3, id);
    for (const text of texts) {
      assert.ok(!/(^|[^0-9a-z.])-0|\$-|-\$/.test(text), id + ': ' + text);
    }
  }
  assert.ok(Object.is(model.parseValueList('-0, -0.0').values[0], 0));
});
