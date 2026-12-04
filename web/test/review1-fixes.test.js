'use strict';
// Code review 1 of 2026-12-02, findings A1-6, A1-7, and A1-8. Each test fails on the code before
// the fix. Run with `node --test` from web/.
const test = require('node:test');
const assert = require('node:assert');
const model = require('../model.js');
const { loadPage } = require('./support/fakepage.js');

const OWNED = { 'o-tps': '1000', 'o-acc': '8', 'o-price': '30000', 'o-tdp': '700', 'o-tariff': '0.0964',
  'o-pue': '1.2', 'o-u': '0.5' };
const RENTAL = { 'm-rate': '1', 'm-tps': '1000', 'c-rate': '1', 'c-tps': '1000', 'c-u': '0.5' };

function pageWithInputs() {
  const page = loadPage();
  page.fill(Object.assign({}, OWNED, RENTAL));
  return page;
}

// ---- A1-8: only plain numbers in the sensitivity boxes ------------------------------------

test('A1-8: a list accepts plain decimal and exponent numbers', () => {
  assert.deepStrictEqual(model.parseValueList('1, 1.5, .5, 5., +2, -3, 1e3, 1E-3, 2.5e+2, 007'),
    { values: [1, 1.5, 0.5, 5, 2, -3, 1000, 0.001, 250, 7], truncated: false });
});

test('A1-8: hex, octal, binary, Infinity, separators, and half-numbers are not numbers', () => {
  for (const bad of ['0x10', '0X1F', '0b11', '0o7', 'Infinity', '-Infinity', '1_000', '1e', 'e5', '.', '+', '-',
    '1.2.3', '1e5.5', '--1', '1 2', '0x', '1e999', '١٢']) {
    assert.deepStrictEqual(model.parseValueList('1, ' + bad), { error: '"' + bad + '" is not a number this page can hold' }, bad);
  }
});

test('A1-8: a decimal comma is warned about, once, naming the piece', () => {
  const warning = model.decimalCommaWarning('0,0917');
  assert.match(warning, /^"0,0917" has a comma between digits and no space/);
  assert.match(warning, /\(0\.0917\)/);
  assert.match(model.decimalCommaWarning('1.2, 9,64, 3'), /^"9,64" /);
  assert.match(model.decimalCommaWarning(' 1,45'), /^"1,45" /);
  assert.match(model.decimalCommaWarning('1,2,3'), /^"1,2" /);
});

test('A1-8: ordinary lists draw no decimal-comma warning', () => {
  for (const fine of ['1.2, 1.44, 1.54', '1.2,1.44,1.54', '1, 2, 3', '7', '', '1e3,2e3', '.5,.6', '1.5, 2', '1,', ',1']) {
    assert.strictEqual(model.decimalCommaWarning(fine), null, JSON.stringify(fine));
  }
});

test('A1-8: the warning check is quick on a huge pasted text', () => {
  const started = Date.now();
  assert.strictEqual(model.decimalCommaWarning('1'.repeat(2000000)), null);
  assert.strictEqual(model.decimalCommaWarning(','.repeat(2000000)), null);
  assert.ok(Date.now() - started < 1000);
  assert.ok(model.decimalCommaWarning('1'.repeat(100) + ',' + '2'.repeat(100)).length < 400);
});

test('A1-8: the page shows the warning and the two values it read', () => {
  const page = pageWithInputs();
  page.type('s-tariff', '0,0917');
  assert.deepStrictEqual(page.uncaught.map(String), []);
  const text = page.text('s-results');
  assert.match(text, /Tariff, dollars per kWh: "0,0917" has a comma between digits and no space/);
  assert.match(text, /Tariff, dollars per kWh: cost per million output tokens/, 'the table is still shown');
  const tariff = page.byId('s-results').all('table').filter((t) => /^Tariff/.test(t.all('caption')[0].textContent));
  assert.strictEqual(tariff.length, 1);
  const rows = tariff[0].all('tbody')[0].all('tr');
  assert.deepStrictEqual(rows.map((row) => row.all('th')[0].textContent), ['$0', '$917']);
  page.type('s-tariff', '0.0917, 0.0964');
  assert.ok(!/decimal comma/.test(page.text('s-results')));
});

test('A1-8: the page refuses 0x10 in a box instead of reading 16', () => {
  const page = pageWithInputs();
  page.type('s-pue', '1.2, 0x10');
  assert.match(page.text('s-results'), /PUE: "0x10" is not a number this page can hold/);
});

// ---- A1-6: a small break-even utilization ----------------------------------------------------

test('A1-6: a committed break-even below 0.0005 does not print u = 0.000', () => {
  const page = pageWithInputs();
  page.type('api-price', '1000');  // u = 1e6 / (1000 x 3600 x 1000) = about 0.000278
  const text = page.text('c-results');
  assert.ok(!/u = 0\.000/.test(text), text);
  assert.match(text, /Break-even utilization against \$1000\.00: u < 0\.001\./);
});

test('A1-6: an owned break-even below 0.0005 does not print u = 0.000', () => {
  const page = pageWithInputs();
  page.type('api-price', '1000000');
  const text = page.text('o-results');
  assert.ok(!/u = 0\.000/.test(text), text);
  assert.match(text, /u < 0\.001/);
});

test('A1-6: a break-even of 0.001 or more still prints three decimals', () => {
  const page = pageWithInputs();
  page.type('api-price', '100');  // u = 1e6 / (1000 x 3600 x 100) = about 0.00278
  assert.match(page.text('c-results'), /Break-even utilization against \$100\.00: u = 0\.003\./);
});

// ---- A1-7: a very small dollar amount --------------------------------------------------------

test('A1-7: an API price of 0.00001 is not printed as $0.0000', () => {
  const page = pageWithInputs();
  page.type('api-price', '0.00001');
  assert.deepStrictEqual(page.uncaught.map(String), []);
  const text = page.text('o-results');
  assert.ok(!/against \$0\.0000 per million/.test(text), text);
  assert.match(text, /Break-even utilization against \$0\.000010 per million output tokens/);
  assert.match(page.text('c-results'), /Break-even against \$0\.000010 is not reachable/);
});

test('A1-7: amounts of 0.0001 and more keep four decimals, and zero stays $0.0000', () => {
  const page = pageWithInputs();
  page.type('api-price', '0.0001');
  assert.match(page.text('c-results'), /Break-even against \$0\.0001 is not reachable/);
  // Review 9: the price typed is said back as it is, so the rounding to four decimals is checked
  // on a worked-out cost (0.003564 an hour at 1,000 tokens per second is $0.00099).
  page.type('api-price', '0.00099');
  assert.match(page.text('c-results'), /Break-even against \$0\.00099 is not reachable/);
  page.type('m-rate', '0.003564');
  page.type('m-tps', '1000');
  assert.match(page.text('m-results'), /Cost per million output tokens\$0\.0010/);
  page.type('api-price', '0');
  assert.deepStrictEqual(page.uncaught.map(String), []);
  page.type('m-rate', '0');
  assert.match(page.text('m-results'), /Cost per million output tokens\$0\.0000/);
});

test('A1-7: an amount too small for 20 decimals prints in exponent form', () => {
  const page = pageWithInputs();
  page.type('api-price', '1e-25');
  assert.deepStrictEqual(page.uncaught.map(String), []);
  assert.match(page.text('o-results') + page.text('c-results'), /\$1\.0e-25/);
});
