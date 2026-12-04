'use strict';
// Code review 9 of 2026-12-04, page finding 1 (finding 2 is in page.test.js).
const test = require('node:test');
const assert = require('node:assert');
const { loadPage } = require('./support/fakepage.js');

const OWNED = { 'o-tps': '1000', 'o-acc': '8', 'o-price': '30000', 'o-years': '5', 'o-tdp': '700',
  'o-tariff': '0.1', 'o-pue': '1.2', 'o-u': '0.5' };
const RENTAL = { 'm-rate': '1', 'm-tps': '1000', 'c-rate': '1', 'c-tps': '1000', 'c-u': '0.5' };

function shown(price, changes) {
  const page = loadPage();
  page.fill(Object.assign({ 'api-price': price }, OWNED, RENTAL, changes || {}));
  assert.deepStrictEqual(page.uncaught.map(String), []);
  return page;
}

// The break-even and ratio wordings that say the price back (the sentence for a ratio that cannot
// be shown has its own test below). An hourly rate of 0 gives the third committed wording, and a
// very high one the "not reachable" one.
function saidBack(price) {
  const texts = [];
  for (const changes of [{}, { 'c-rate': '0' }, { 'c-rate': '1000000' }]) {
    const page = shown(price, changes);
    texts.push(page.text('o-results'), page.text('m-results'), page.text('c-results'));
  }
  const all = texts.join(' ');
  return Array.from(all.matchAll(/(?:utilization against|price you entered \(|even against) ?(\$[0-9.e+-]*[0-9])/g),
    (found) => found[1]);
}

const CASES = {
  '1.405': '$1.405',
  '1.875': '$1.875',
  '1.004': '$1.004',
  '12345.678': '$12345.678',
  '0.123456': '$0.123456',
  '0.000012345': '$0.000012345',
  '1.2345e-25': '$1.2345e-25',
  // Where the usual form already says the number exactly, it is kept.
  '2': '$2.00',
  '1.5': '$1.50',
  '0.318': '$0.3180',
  '0.00001': '$0.000010',
  '1.5e-7': '$0.00000015'
};

Object.keys(CASES).forEach((price) => {
  test('1: an API price of ' + price + ' is said back as entered', () => {
    const said = saidBack(price);
    assert.ok(said.length >= 9, JSON.stringify(said));
    assert.deepStrictEqual(Array.from(new Set(said)), [CASES[price]]);
  });
});

test('1: five wordings are among those checked', () => {
  const all = [{}, { 'c-rate': '0' }, { 'c-rate': '1000000' }].map((changes) => {
    const page = shown('1.405', changes);
    return page.text('o-results') + page.text('m-results') + page.text('c-results');
  }).join(' ');
  assert.match(all, /Break-even utilization against \$1\.405 per million output tokens \(floor\)/);
  assert.match(all, /the API price you entered \(\$1\.405 per million output tokens\)/);
  assert.match(all, /There is no break-even utilization against \$1\.405:/);
  assert.match(all, /Break-even utilization against \$1\.405: u/);
  assert.match(all, /Break-even against \$1\.405 is not reachable/);
});

test('1: the sentence for a ratio that cannot be shown says the price back with a dollar sign', () => {
  const page = shown('1e-300', { 'm-rate': '1e10', 'm-tps': '1' });
  assert.match(page.text('m-results'),
    /The API price you entered \(\$1\.0e-300 per million output tokens\) is too small to compare with: the ratio is too large to show\./);
});
