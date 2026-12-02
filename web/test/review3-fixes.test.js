'use strict';
// Code review 3 of 2026-12-02, page findings 1 to 6 and the other spots of the same kinds.
// Run with `node --test` from web/. Form restoration after Back or reload is the browser's own
// behavior, which the fake page only imitates; it was also checked in real browsers (session log).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { loadPage } = require('./support/fakepage.js');
const model = require('../model.js');

const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');

const OWNED = { 'o-tps': '1000', 'o-acc': '8', 'o-price': '30000', 'o-tdp': '700', 'o-tariff': '0.0964',
  'o-pue': '1.2', 'o-u': '0.5' };
const RENTAL = { 'm-rate': '1', 'm-tps': '1000', 'c-rate': '1', 'c-tps': '1000', 'c-u': '0.5' };

function pageWith(changes) {
  const page = loadPage();
  page.fill(Object.assign({}, OWNED, RENTAL, changes || {}));
  assert.deepStrictEqual(page.uncaught.map(String), []);
  return page;
}

// ---- 1: fields restored by Back or reload ----------------------------------------------------

// What a browser does when it restores a form: it sets the values and fires no input or change.
function restore(page, values) {
  Object.keys(values).forEach((id) => { page.byId(id).value = values[id]; });
  page.show();
  assert.deepStrictEqual(page.uncaught.map(String), []);
}

test('1: restored values are calculated when the page is shown', () => {
  const page = loadPage();
  restore(page, Object.assign({ 's-pue': '1.3, 1.4' }, OWNED, RENTAL));
  assert.match(page.text('o-results'), /Cost per million output tokens/);
  assert.match(page.text('m-results'), /\$0\.2778/);
  assert.match(page.text('c-results'), /\$0\.5556/);
  assert.match(page.text('s-results'), /1\.3/);
});

test('1: a restored preset shows its source again', () => {
  const page = loadPage();
  const preset = page.context.PRESETS.tariff[0];
  restore(page, Object.assign({}, OWNED, { 'o-tariff': String(preset.value), 'o-tariff-preset': preset.id }));
  assert.ok(page.text('o-tariff-source').indexOf(preset.source_url) !== -1, page.text('o-tariff-source'));
  assert.strictEqual(page.byId('o-tariff-preset').value, preset.id);
});

test('1: a restored preset that does not fit the restored number is not claimed as its source', () => {
  const page = loadPage();
  const preset = page.context.PRESETS.tariff[0];
  restore(page, { 'o-tariff': '0.5', 'o-tariff-preset': preset.id });
  assert.strictEqual(page.byId('o-tariff-preset').value, 'custom');
  assert.strictEqual(page.text('o-tariff-source'), 'Custom value: no source.');
});

// Firefox on reload puts back the number but not the choice, which the script fills in later.
test('1: a restored preset number without its choice shows that preset, as typing it would', () => {
  const page = loadPage();
  const preset = page.context.PRESETS.tariff[0];
  restore(page, { 'o-tariff': String(preset.value), 'o-tariff-preset': 'custom' });
  assert.strictEqual(page.byId('o-tariff-preset').value, preset.id);
  assert.ok(page.text('o-tariff-source').indexOf(preset.source_url) !== -1);
});

// ---- 2: a decimal comma in a number field ----------------------------------------------------

const NUMBER_FIELDS = ['api-price', 'o-tps', 'o-acc', 'o-price', 'o-years', 'o-tdp', 'o-tariff', 'o-pue',
  'o-u', 'm-rate', 'm-tps', 'c-rate', 'c-tps', 'c-u'];

test('2: number fields are text fields, so the browser cannot silently drop a comma', () => {
  assert.ok(!/type="number"/.test(html));
  for (const id of NUMBER_FIELDS) {
    const tag = new RegExp('<input\\b[^>]*\\bid="' + id + '"[^>]*>').exec(html)[0];
    assert.match(tag, /type="text"/, id);
    assert.match(tag, /inputmode="(decimal|numeric)"/, id);
  }
});

test('2: a comma is refused with a reason, in a field and in the API price', () => {
  for (const text of ['0,5', '30,000', '0,0917']) {
    const page = pageWith({ 'm-rate': text });
    assert.match(page.text('m-results'), /is not a number; write a decimal point, not a comma/, text);
    assert.ok(!/\$/.test(page.text('m-results')), page.text('m-results'));
  }
  const page = pageWith({ 'api-price': '0,5' });
  assert.match(page.text('m-results'), /API price is not a number; write a decimal point/);
  assert.ok(!/times the API price/.test(page.text('m-results')));
});

test('2: only plain decimal and exponent numbers are read, as in the sensitivity boxes', () => {
  for (const text of ['0x10', '0b11', '1_000', 'Infinity', '1e400', '1 000']) {
    assert.match(pageWith({ 'm-rate': text }).text('m-results'), /is not a number/, text);
  }
  for (const [text, shown] of [['1e0', /\$0\.2778/], ['  1.  ', /\$0\.2778/], ['+1', /\$0\.2778/],
    ['.5', /\$0\.1389/]]) {
    assert.match(pageWith({ 'm-rate': text }).text('m-results'), shown, text);
  }
});

// ---- 3: results lost to overflow or underflow ------------------------------------------------

const BASE = { throughputPerAccelerator: 1000, accelerators: 1, unitPrice: 30000, amortizationYears: 5,
  tdpWatts: 700, tariff: 0.1, pue: 1.2, u: 0.5, p: 0.5 };
const owned = (changes) => model.ownedCost(Object.assign({}, BASE, changes));

test('3: a rental throughput too large to multiply is refused, not shown as a cost of 0', () => {
  for (const call of [model.meteredCost, (i) => model.committedCost(Object.assign({ u: 0.5 }, i))]) {
    assert.throws(() => call({ hourlyRate: 1, throughputPerAccelerator: 1e305 }), RangeError);
    assert.ok(call({ hourlyRate: 1, throughputPerAccelerator: 1e300 }).costPerMtok > 0);
  }
  const page = pageWith({ 'm-rate': '1000000', 'm-tps': '1e305', 'c-tps': '1e305', 'api-price': '1' });
  for (const id of ['m-results', 'c-results']) {
    assert.ok(!/\$0\.0000|0\.00 times|u < 0\.001/.test(page.text(id)), id + ': ' + page.text(id));
    assert.match(page.text(id), /too large or too small/, id);
  }
});

test('3: a cost or energy figure that underflows to 0 is refused', () => {
  assert.throws(() => model.meteredCost({ hourlyRate: 1e-320, throughputPerAccelerator: 1e10 }), RangeError);
  assert.throws(() => owned({ unitPrice: 1e-300, tdpWatts: 0, throughputPerAccelerator: 1e30 }), RangeError);
  assert.throws(() => owned({ unitPrice: 1e-320, amortizationYears: 1e10 }), RangeError);
  assert.throws(() => owned({ tdpWatts: 1e-323 }), RangeError);
  assert.throws(() => owned({ tdpWatts: 1e-300, tariff: 1e-300 }), RangeError);
});

test('3: figures that are truly 0 are still 0', () => {
  assert.strictEqual(model.meteredCost({ hourlyRate: 0, throughputPerAccelerator: 1000 }).costPerMtok, 0);
  assert.strictEqual(owned({ unitPrice: 0, tdpWatts: 0 }).costPerMtok, 0);
  assert.strictEqual(owned({ tariff: 0 }).energyCostPerYear, 0);
  assert.strictEqual(owned({ tdpWatts: 0 }).energyKWhPerYear, 0);
});

test('3: a ratio that underflows is not shown as 0.00 times', () => {
  const page = pageWith({ 'm-rate': '1e-300', 'api-price': '1e300' });
  const text = page.text('m-results');
  assert.ok(!/0\.00 times/.test(text), text);
  assert.match(text, /too small to show/);
});

// ---- 4: the stale warning --------------------------------------------------------------------

function stalePage() {
  const page = pageWith();
  const preset = page.context.PRESETS.tariff[0];
  preset.shelf_life_days = 1;
  preset.as_of = '2020-01-01';
  page.choose('o-tariff-preset', preset.id);
  return { page, preset };
}

test('4: typing elsewhere does not rebuild an unchanged stale warning', () => {
  const { page } = stalePage();
  const banner = page.byId('stale-banner');
  const box = banner.firstChild;
  assert.match(box.textContent, /Stale preset/);
  page.type('c-u', '0.6');
  page.type('c-u', '0.7');
  assert.strictEqual(banner.firstChild, box);
  page.type('o-tariff', '0.2'); // a custom value: the warning goes
  assert.strictEqual(banner.textContent, '');
});

// ---- 5: errors are announced -----------------------------------------------------------------

function announced(page) { return page.text('announce'); }

test('5: the page has one alert region, present from the start', () => {
  assert.match(html, /<div id="announce" class="visually-hidden" role="alert"><\/div>/);
  assert.strictEqual(announced(loadPage()), '');
});

test('5: every kind of error and warning reaches the alert region', () => {
  assert.match(announced(pageWith({ 'm-rate': 'abc' })), /Hourly rate.* is not a number/);
  assert.match(announced(pageWith({ 's-pue': '1.2, abc' })), /PUE: "abc" is not a number/);
  assert.match(announced(pageWith({ 's-tariff': '0,09' })), /decimal comma/);
  assert.match(announced(pageWith({ 'api-price': '1e-320' })), /Break-even could not be calculated/);
  assert.match(announced(pageWith({ 'o-pue': '0.5' })), /PUE must be at least 1/);
  assert.match(announced(pageWith({ 'api-price': 'x' })), /API price is not a number/);
  assert.match(announced(pageWith({ 's-years': '-1' })), /Amortization/);
});

test('5: an unchanged message is not announced again, and a fixed error is cleared', () => {
  const page = pageWith({ 'm-rate': 'abc' });
  const region = page.byId('announce');
  let writes = 0;
  let text = region.textContent;
  Object.defineProperty(region, 'textContent', { get: () => text, set: (v) => { writes += 1; text = v; } });
  page.type('c-u', '0.6');
  page.type('c-u', '0.7');
  assert.strictEqual(writes, 0);
  page.type('m-rate', '1');
  assert.strictEqual(writes, 1);
  assert.strictEqual(text, '');
});

// ---- 6: tier C -------------------------------------------------------------------------------

test('6: a tier C preset is shown with a warning', () => {
  const page = pageWith();
  const preset = page.context.PRESETS.tariff[0];
  preset.tier = 'C';
  page.show(); // draws the preset table again
  page.choose('o-tariff-preset', preset.id);
  const warning = /single, self-interested or contested source; treat with care/;
  assert.match(page.text('o-tariff-source'), warning);
  assert.match(page.text('stale-banner'), warning);
  assert.match(page.text('presets-table'), /C \(treat with care\)/);
});

test('6: tier A presets carry no such warning', () => {
  const page = pageWith();
  page.choose('o-tariff-preset', page.context.PRESETS.tariff[0].id);
  assert.ok(!/treat with care/.test(page.text('o-tariff-source') + page.text('stale-banner') +
    page.text('presets-table')));
});

// ---- 7: zero stays $0.0000 -------------------------------------------------------------------

test('7: an amount of exactly zero prints $0.0000', () => {
  const page = pageWith({ 'm-rate': '0', 'api-price': '1' });
  assert.match(page.text('m-results'), /Cost per million output tokens\$0\.0000/);
});
