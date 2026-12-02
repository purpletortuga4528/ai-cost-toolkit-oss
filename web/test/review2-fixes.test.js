'use strict';
// Code review 2 of 2026-12-02, findings R2-A1-3 to R2-A1-6: numbers that were shown as zero, as
// very long digit strings, or with the wrong explanation. Run with `node --test` from web/.
const test = require('node:test');
const assert = require('node:assert');
const { loadPage } = require('./support/fakepage.js');

const OWNED = { 'o-tps': '1000', 'o-acc': '8', 'o-price': '30000', 'o-tdp': '700', 'o-tariff': '0.0964',
  'o-pue': '1.2', 'o-u': '0.5' };
const RENTAL = { 'm-rate': '1', 'm-tps': '1000', 'c-rate': '1', 'c-tps': '1000', 'c-u': '0.5' };

function pageWith(changes) {
  const page = loadPage();
  page.fill(Object.assign({}, OWNED, RENTAL, changes || {}));
  assert.deepStrictEqual(page.uncaught.map(String), []);
  return page;
}

// A long run of digits (with or without thousands separators) or a long mantissa.
const LONG_NUMBER = /(?:\d,?){19,}|\d\.\d{9,}e\+/;

// ---- R2-A1-3: a small ratio ----------------------------------------------------------------

test('R2-A1-3: a ratio below 0.01 is shown with two significant digits, not 0.00', () => {
  // Metered cost is $0.2778; against $100 that is 0.0027778 times.
  const page = pageWith({ 'api-price': '100' });
  assert.match(page.text('m-results'), /This is 0\.0028 times the API price/);
});

test('R2-A1-3: a ratio of 0.01 or more keeps two decimals, and a zero cost is 0.00', () => {
  assert.match(pageWith({ 'api-price': '1' }).text('m-results'), /This is 0\.28 times/);
  assert.match(pageWith({ 'api-price': '1', 'm-rate': '0' }).text('m-results'), /This is 0\.00 times/);
});

test('same kind: a needed utilization just above 1 is not printed as "u = 1.000, above 1"', () => {
  // Committed break-even u = cost at u = 1 over the API price = 0.2777777... / api.
  const page = pageWith({ 'api-price': '0.27775' });
  assert.ok(!/u = 1\.000/.test(page.text('c-results')), page.text('c-results'));
  assert.match(page.text('c-results'), /it would need u slightly above 1,/);
  assert.match(pageWith({ 'api-price': '0.2' }).text('c-results'), /it would need u = 1\.389, above 1,/);
});

// ---- R2-A1-4: a small count ----------------------------------------------------------------

test('R2-A1-4: a count between 0 and 1 reads "under 1", not 0', () => {
  // TDP 0.00001 W on 1 accelerator: 0.00001 / 1000 x 8760 x 0.5 = 0.0000438 kWh a year.
  const page = pageWith({ 'o-tdp': '0.00001', 'o-acc': '1' });
  assert.match(page.text('o-results'), /Energy, kWh per year\s*under 1/);
});

test('R2-A1-4: a count of exactly 0 is still 0', () => {
  assert.match(pageWith({ 'o-tdp': '0' }).text('o-results'), /Energy, kWh per year00/);
});

// ---- R2-A1-5: very large amounts -------------------------------------------------------------

test('R2-A1-5: amounts of 1e15 or more are in exponent form with three significant digits', () => {
  for (const price of ['1e19', '1e25', '1e200']) {
    const page = pageWith({ 'o-price': price });
    const text = page.text('o-results');
    assert.ok(!LONG_NUMBER.test(text), price + ': ' + text);
    assert.match(text, /\$\d\.\d\de\+\d+/, price + ': ' + text);
  }
  assert.match(pageWith({ 'm-rate': '1e22' }).text('m-results'), /\$2\.78e\+21/);
});

test('R2-A1-5: an amount below 1e15 is still written out', () => {
  // 1e15 dollars an hour at 1000 tokens a second is 2.7777...e14 dollars per million tokens.
  assert.match(pageWith({ 'm-rate': '1e15' }).text('m-results'), /\$277777777777777\.\d\d/);
});

test('same kind: huge counts, ratios, and needed utilizations are not long digit strings', () => {
  const owned = pageWith({ 'o-tps': '1e100' }).text('o-results');
  assert.ok(!LONG_NUMBER.test(owned), owned);
  assert.match(owned, /\d\.\d\de\+\d+ output tokens per year/);
  const page = pageWith({ 'api-price': '1e-17', 'm-rate': '1', 'c-rate': '1' });
  for (const id of ['m-results', 'c-results', 'o-results']) {
    assert.ok(!LONG_NUMBER.test(page.text(id)), id + ': ' + page.text(id));
  }
});

// ---- R2-A1-6: the message names the real cause -----------------------------------------------

test('R2-A1-6: a huge rental figure is not blamed on the API price', () => {
  const page = pageWith({ 'api-price': '1', 'm-rate': '1e300' });
  const text = page.text('m-results');
  assert.ok(!/API price you entered \([^)]*\) is too small/.test(text), text);
  assert.match(text, /This is 2\.78e\+299 times the API price you entered/);
});

test('R2-A1-6: when the ratio cannot be calculated, the message names the rental cost', () => {
  // Cost is 1e6 x 1e300 / (0.0001 x 3600) = 2.78e306; divided by 0.001 that is beyond a double.
  const page = pageWith({ 'api-price': '0.001', 'm-rate': '1e300', 'm-tps': '0.0001' });
  const text = page.text('m-results');
  assert.ok(!/is too small to compare/.test(text), text);
  assert.match(text, /The rental cost per million output tokens \(\$2\.78e\+306\) is too large to compare/);
});

test('R2-A1-6: a tiny API price is still named as the cause', () => {
  const page = pageWith({ 'api-price': '1e-320' });
  assert.match(page.text('m-results'), /The API price you entered \([^)]*\) is too small to compare with/);
});

test('R2-A1-6: when both figures are extreme, both are named', () => {
  const page = pageWith({ 'api-price': '1e-320', 'm-rate': '1e300' });
  assert.match(page.text('m-results'), /rental cost .* is too large and the API price .* too small to compare/);
});
