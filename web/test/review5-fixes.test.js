'use strict';
// Code review 5 of 2026-12-02, page findings 1, 2, and 4 (finding 3 strengthened an older test).
// Run with `node --test` from web/.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { loadPage } = require('./support/fakepage.js');
const model = require('../model.js');

const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');

function filled(values) {
  const page = loadPage();
  page.fill(values);
  assert.deepStrictEqual(page.uncaught.map(String), []);
  return page;
}

// ---- 1: no keyboard that cannot type what the page asks for ----------------------------------

test('1: no field asks for a keypad that may lack the space, the point, or the letter e', () => {
  const inputs = html.match(/<input\b[^>]*>/g);
  assert.strictEqual(inputs.length, 17);
  for (const tag of inputs) {
    // The accelerator count is a whole number, which a digits-only keypad can type.
    if (/id="o-acc"/.test(tag)) { assert.match(tag, /inputmode="numeric"/); continue; }
    assert.ok(!/inputmode=/.test(tag), tag);
  }
});

// ---- 2: two costs that are equal are not reported as unequal ---------------------------------

test('2: the reported case: an API price equal to the full-use cost is reached at u = 1', () => {
  const page = filled({ 'c-rate': '0.5076', 'c-tps': '100', 'c-u': '1', 'api-price': '1.41' });
  assert.match(page.text('c-results'), /Break-even utilization against \$1\.41: u = 1\.000\./);
});

test('2: committed rental, exactly equal prices over a sweep', () => {
  const wrong = [];
  for (let tps = 100; tps <= 5000; tps += 100) {
    for (let cents = 1; cents <= 200; cents += 1) {
      const rate = (cents * tps * 36) / 1e6;
      const be = model.committedBreakEven({ hourlyRate: rate, throughputPerAccelerator: tps,
        apiPricePerMtok: cents / 100 });
      if (!be.reachable || be.utilization !== 1) { wrong.push([tps, cents, be.utilization]); }
    }
  }
  assert.deepStrictEqual(wrong.slice(0, 5), []);
});

// With one accelerator at 1000 tokens per second, a year makes 31536 million tokens.
const MTOK = 31536;
const BE = { throughputPerAccelerator: 1000, accelerators: 1, amortizationYears: 1, tdpWatts: 0,
  tariff: 0, pue: 1 };

test('2: owned hardware, exactly equal prices over a sweep, with and without energy', () => {
  const wrong = [];
  // 1000 W all year at $0.10 and PUE 1.5 is $1314 a year.
  for (const energy of [{ extra: {}, dollars: 0 }, { extra: { tdpWatts: 1000, tariff: 0.1, pue: 1.5 }, dollars: 1314 }]) {
    for (let cents = 5; cents <= 1000; cents += 1) {
      const unitPrice = (cents * MTOK) / 100 - energy.dollars;
      for (const powered of ['always', 'equalsU']) {
        const be = model.ownedBreakEven(Object.assign({}, BE, energy.extra,
          { unitPrice, apiPricePerMtok: cents / 100, powered }));
        if (!be.reachable || be.utilization !== 1) { wrong.push([cents, powered, be.utilization]); }
      }
    }
  }
  assert.deepStrictEqual(wrong.slice(0, 5), []);
});

test('2: a real difference is still seen, on both sides of u = 1', () => {
  for (const [factor, reachable] of [[1 + 1e-9, true], [1 - 1e-9, false]]) {
    const rented = model.committedBreakEven({ hourlyRate: 0.36, throughputPerAccelerator: 100,
      apiPricePerMtok: factor });
    const owned = model.ownedBreakEven(Object.assign({}, BE, { unitPrice: MTOK, apiPricePerMtok: factor,
      powered: 'always' }));
    for (const be of [rented, owned]) {
      assert.strictEqual(be.reachable, reachable, String(factor));
      assert.ok(be.utilization !== 1 && Math.abs(be.utilization - 1 / factor) < 1e-12, String(be.utilization));
    }
  }
});

test('2: an API price equal to the energy cost has no break-even, however it rounds', () => {
  const wrong = [];
  // Energy only per token: 1000 W at the tariff, PUE 1.5, so cents/100 per Mtok needs this tariff.
  for (let cents = 1; cents <= 500; cents += 1) {
    const tariff = (cents * MTOK) / 100 / (8760 * 1.5);
    for (const unitPrice of [0, 1000]) {
      const be = model.ownedBreakEven(Object.assign({}, BE, { tdpWatts: 1000, tariff, pue: 1.5, unitPrice,
        apiPricePerMtok: cents / 100, powered: 'equalsU' }));
      if (be.utilization !== null || be.reachable || be.belowAtEveryU) { wrong.push([cents, unitPrice, be]); }
    }
  }
  assert.deepStrictEqual(wrong.slice(0, 3), []);
});

// ---- 4: a nonzero number too small to hold is refused, not read as 0 -------------------------

const TOO_SMALL = /is too small for this page to hold; write 0 or a larger number/;

test('4: in a field and in the API price', () => {
  for (const text of ['1e-400', '-1e-400', '0.' + '0'.repeat(400) + '1', '+.5E-999']) {
    const page = filled({ 'm-rate': text, 'm-tps': '1000', 'api-price': '1' });
    assert.match(page.text('m-results'), TOO_SMALL, text);
    assert.ok(!/\$/.test(page.text('m-results')), page.text('m-results'));
    assert.match(page.text('announce'), TOO_SMALL);
  }
  const page = filled({ 'm-rate': '1', 'm-tps': '1000', 'api-price': '1e-400' });
  assert.match(page.text('m-results'), /API price is too small for this page to hold/);
  assert.ok(!/greater than 0/.test(page.text('m-results')));
});

test('4: in a sensitivity list', () => {
  const read = model.parseValueList('0.1, 1e-400');
  assert.match(read.error, /^"1e-400" is too small for this page to hold/);
  assert.match(model.parseValueList('-.1e-400').error, TOO_SMALL);
});

test('4: a zero however it is written, and a small number that can be held, are still read', () => {
  assert.deepStrictEqual(model.parseValueList('0, -0, 0.000, .0, 0e-400, 0.0E999, 1e-300').values,
    [0, 0, 0, 0, 0, 0, 1e-300]);
  for (const text of ['0', '0e5', '0.00', '-0.0e-999']) {
    const page = filled({ 'm-rate': text, 'm-tps': '1000' });
    assert.match(page.text('m-results'), /\$0\.0000/, text);
  }
});
