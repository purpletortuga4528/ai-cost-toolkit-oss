// Self-host versus API cost model (Part 1.2).
//
// The owned-hardware arithmetic is the one printed in Brief 04, section 8.1, with u the fraction
// of the year producing tokens and p the fraction of the year powered:
//
//   tokens_per_year  = throughput_per_accelerator x accelerators x 3600 x 8760 x u
//   capital_per_year = unit_price x accelerators / amortization_years
//   energy_kWh_year  = TDP_per_accelerator x accelerators / 1000 x 8760 x p
//   cost_per_Mtok    = 1e6 x (capital_per_year + energy_kWh_year x tariff x PUE) / tokens_per_year
//
// Every owned-hardware result is a floor: it leaves out host systems, networking, storage, redundancy, space,
// cooling capital, bandwidth, license compliance, operating labor, and safety maintenance.
//
// This is a classic script, not an ES module, so a page opened from a local file can load it.
// The guard on the last lines exports the functions when Node loads it, for the tests.

var SECONDS_PER_HOUR = 3600;
var HOURS_PER_YEAR = 8760;

var OWNED_INPUT_NAMES = [
  'throughputPerAccelerator', 'accelerators', 'unitPrice', 'amortizationYears',
  'tdpWatts', 'tariff', 'pue', 'u', 'p'
];

function requireFiniteNumber(inputs, name) {
  var value = inputs[name];
  if (typeof value !== 'number' || !isFinite(value)) {
    throw new TypeError(name + ' must be a finite number');
  }
  return value;
}

// A result that is not a finite number is refused, not shown: Infinity or NaN would print as
// "$Infinity" or "$NaN", and an overflow that leaves tokens per year at Infinity would print a
// cost of $0. The page shows the RangeError's message instead.
var OUT_OF_RANGE = 'the result is too large or too small for this page to calculate; ' +
  'check the inputs for an extreme value';

function requireFiniteResult(value) {
  if (typeof value !== 'number' || !isFinite(value)) { throw new RangeError(OUT_OF_RANGE); }
  return value;
}

// A result too small for a number comes out as exactly 0, which would be shown as a cost of
// $0.0000. When what went into it is above 0 (nonzero is true), a 0 is refused instead.
function requireKept(value, nonzero) {
  if (nonzero && value === 0) { throw new RangeError(OUT_OF_RANGE); }
  return requireFiniteResult(value);
}

// Checks every input and returns the numbers. Throws TypeError for a missing or non-numeric
// input and RangeError for a number outside its range. p has no default: the paper warns that
// assuming p = u is "the most favorable assumption available and is never true", so the caller
// must choose p, and p below u is refused.
function validateOwnedInputs(inputs) {
  if (inputs === null || typeof inputs !== 'object') {
    throw new TypeError('inputs must be an object');
  }
  var v = {};
  OWNED_INPUT_NAMES.forEach(function (name) { v[name] = requireFiniteNumber(inputs, name); });

  if (v.throughputPerAccelerator <= 0) {
    throw new RangeError('throughputPerAccelerator must be greater than 0');
  }
  if (v.accelerators < 1 || Math.floor(v.accelerators) !== v.accelerators) {
    throw new RangeError('accelerators must be a whole number of at least 1');
  }
  if (v.unitPrice < 0) { throw new RangeError('unitPrice must not be negative'); }
  if (v.amortizationYears <= 0) {
    throw new RangeError('amortizationYears must be greater than 0');
  }
  if (v.tdpWatts < 0) { throw new RangeError('tdpWatts must not be negative'); }
  if (v.tariff < 0) { throw new RangeError('tariff must not be negative'); }
  if (v.pue < 1) { throw new RangeError('pue must be at least 1'); }
  if (v.u <= 0 || v.u > 1) { throw new RangeError('u must be greater than 0 and at most 1'); }
  if (v.p > 1) { throw new RangeError('p must be at most 1'); }
  if (v.p < v.u) {
    throw new RangeError('p must not be below u: a machine cannot produce tokens while unpowered');
  }
  return v;
}

// Owned-hardware cost in dollars per million output tokens, as a floor.
// inputs: throughputPerAccelerator (tokens per second), accelerators (count), unitPrice (dollars
// per accelerator), amortizationYears, tdpWatts (per accelerator), tariff (dollars per kWh),
// pue, u, p.
function ownedCost(inputs) {
  var v = validateOwnedInputs(inputs);
  var tokensPerYear = v.throughputPerAccelerator * v.accelerators *
    SECONDS_PER_HOUR * HOURS_PER_YEAR * v.u;
  if (!isFinite(tokensPerYear) || tokensPerYear <= 0) {
    throw new RangeError('tokens per year must be above 0 and small enough to calculate; ' +
      'check the throughput, the number of accelerators, and u');
  }
  var capitalPerYear = requireKept(v.unitPrice * v.accelerators / v.amortizationYears, v.unitPrice > 0);
  var energyKWhPerYear = requireKept(v.tdpWatts * v.accelerators / 1000 * HOURS_PER_YEAR * v.p,
    v.tdpWatts > 0);
  var energyCostPerYear = requireKept(energyKWhPerYear * v.tariff * v.pue,
    energyKWhPerYear > 0 && v.tariff > 0);
  return {
    label: 'floor',
    inputs: v,
    tokensPerYear: tokensPerYear,
    capitalPerYear: capitalPerYear,
    energyKWhPerYear: energyKWhPerYear,
    energyCostPerYear: energyCostPerYear,
    costPerMtok: requireKept(1e6 * (capitalPerYear + energyCostPerYear) / tokensPerYear,
      capitalPerYear > 0 || energyCostPerYear > 0)
  };
}

// The two columns of the paper's section 8.2 table for one u: p = u (never powered while idle) and
// p = 1 (powered all year). Takes the same inputs as ownedCost without p; a supplied p is an
// error, so this function cannot be used to set p below u.
function ownedCostRange(inputs) {
  if (inputs !== null && typeof inputs === 'object' && 'p' in inputs) {
    throw new TypeError('ownedCostRange chooses p itself; do not pass p');
  }
  var withP = function (p) {
    var copy = {};
    Object.keys(inputs).forEach(function (key) { copy[key] = inputs[key]; });
    copy.p = p;
    return copy;
  };
  if (inputs === null || typeof inputs !== 'object') {
    throw new TypeError('inputs must be an object');
  }
  var u = requireFiniteNumber(inputs, 'u');
  return {
    pEqualsU: ownedCost(withP(u)),
    pEqualsOne: ownedCost(withP(1))
  };
}

// ---------------------------------------------------------------------------------------------
// Rental routes (Brief 04, section 9). Hourly rates are dollars per accelerator-hour.
//
// A metered offer is billed for the hours used, so its cost per token does not depend on
// utilization. A committed offer is billed for the whole term whether used or not, so its cost
// per token scales with 1 / u like owned capital. They are separate functions on purpose: the
// paper says the two must never share a table, and that dividing an hourly rate by a duty cycle
// "treats an hourly rental as a year-long commitment". If the throughput is a saturated-batch
// benchmark figure, rental results inherit the arrival-rate problem named in sections 8.3 and
// 9.2.

function validateRentalInputs(inputs) {
  if (inputs === null || typeof inputs !== 'object') {
    throw new TypeError('inputs must be an object');
  }
  var rate = requireFiniteNumber(inputs, 'hourlyRate');
  var throughput = requireFiniteNumber(inputs, 'throughputPerAccelerator');
  if (rate < 0) { throw new RangeError('hourlyRate must not be negative'); }
  if (throughput <= 0) { throw new RangeError('throughputPerAccelerator must be greater than 0'); }
  return { hourlyRate: rate, throughputPerAccelerator: throughput };
}

function rentalCostAtFullUse(v) {
  // Tokens an hour too large for a number would make the cost come out as 0.
  var tokensPerHour = requireFiniteResult(v.throughputPerAccelerator * SECONDS_PER_HOUR);
  return requireKept(1e6 * v.hourlyRate / tokensPerHour, v.hourlyRate > 0);
}

// Metered rental, dollars per million output tokens. Takes no utilization: any u passed in the
// inputs is ignored, because metered cost does not depend on it.
function meteredCost(inputs) {
  var v = validateRentalInputs(inputs);
  return { label: 'metered', inputs: v, costPerMtok: rentalCostAtFullUse(v) };
}

// Committed rental, dollars per million output tokens, at utilization u in (0, 1].
function committedCost(inputs) {
  var v = validateRentalInputs(inputs);
  v.u = requireFiniteNumber(inputs, 'u');
  if (v.u <= 0 || v.u > 1) { throw new RangeError('u must be greater than 0 and at most 1'); }
  return { label: 'committed', inputs: v, costPerMtok: requireFiniteResult(rentalCostAtFullUse(v) / v.u) };
}

function requireApiPrice(inputs) {
  var api = requireFiniteNumber(inputs, 'apiPricePerMtok');
  if (api <= 0) { throw new RangeError('apiPricePerMtok must be greater than 0'); }
  return api;
}

// Two costs per token within this relative distance are the same one: the arithmetic rounds in
// binary, so two that are equal on paper can differ in their last digits (0.5076 dollars an hour
// at 100 tokens per second comes out a hair above 1.41 dollars per million tokens).
var ROUNDING = 1e-12;

function sameCost(cost, apiPrice) { return Math.abs(cost - apiPrice) <= ROUNDING * apiPrice; }

// Utilization at which a committed rental costs the same per token as an API price. At an hourly
// rate of 0 there is none: it costs less at every u (belowAtEveryU), so utilization is null.
// utilization above 1 is returned as computed but reachable is false: no use of the hardware
// can bring the committed cost down to the API price. Metered rental has no break-even
// utilization, because its cost does not depend on utilization.
function committedBreakEven(inputs) {
  var v = validateRentalInputs(inputs);
  var api = requireApiPrice(inputs);
  var atFullUse = rentalCostAtFullUse(v);
  var below = v.hourlyRate === 0;
  var utilization = null;
  if (!below) { utilization = sameCost(atFullUse, api) ? 1 : requireFiniteResult(atFullUse / api); }
  return { label: 'committed', utilization: utilization, reachable: !below && utilization <= 1,
    belowAtEveryU: below };
}

// Utilization at which owned hardware costs the same per million tokens as an API price. Takes
// the owned inputs without u and p, plus apiPricePerMtok and powered:
//   'always'   p = 1, powered all year:            cost(u) = (C + E) / u
//   'equalsU'  p = u, powered only while producing: cost(u) = C / u + E
// where C and E are the capital and energy costs per million tokens at u = 1. With 'equalsU'
// there is no break-even when the API price is at or below E (utilization is null). There is none
// either when the part that scales with 1 / u is 0 (C, or C + E when always powered) and the
// cost is below the API price at every u (utilization null, belowAtEveryU true). "At or below"
// and "below" are judged to within ROUNDING, as is a break-even at exactly u = 1. The
// choice of powered is required, because it is the assumption the paper says is never true
// when set to p = u. The result is a floor, like every owned-hardware result.
function ownedBreakEven(inputs) {
  if (inputs === null || typeof inputs !== 'object') {
    throw new TypeError('inputs must be an object');
  }
  if ('u' in inputs || 'p' in inputs) {
    throw new TypeError('ownedBreakEven solves for u; do not pass u or p');
  }
  var api = requireApiPrice(inputs);
  if (typeof inputs.powered !== 'string') {
    throw new TypeError("powered must be 'always' or 'equalsU'");
  }
  if (inputs.powered !== 'always' && inputs.powered !== 'equalsU') {
    throw new RangeError("powered must be 'always' or 'equalsU'");
  }
  var atFullUse = {};
  OWNED_INPUT_NAMES.forEach(function (name) { atFullUse[name] = inputs[name]; });
  atFullUse.u = 1;
  atFullUse.p = 1;
  var full = ownedCost(atFullUse);
  var capital = requireKept(1e6 * full.capitalPerYear / full.tokensPerYear, full.capitalPerYear > 0);
  var energy = requireKept(1e6 * full.energyCostPerYear / full.tokensPerYear, full.energyCostPerYear > 0);

  // The cost is scaled / u + fixed.
  var scaled = inputs.powered === 'always' ? capital + energy : capital;
  var fixed = inputs.powered === 'always' ? 0 : energy;
  // Whether the API price is above the part that does not fall with use, by more than rounding.
  var above = api - fixed > ROUNDING * api;
  var below = scaled === 0 && above;
  var utilization = null;
  if (scaled > 0 && above) {
    utilization = sameCost(scaled + fixed, api) ? 1 : requireFiniteResult(scaled / (api - fixed));
  }
  return {
    label: 'floor',
    powered: inputs.powered,
    utilization: utilization,
    reachable: utilization !== null && utilization <= 1,
    belowAtEveryU: below
  };
}

// Sensitivity strip: the owned-hardware cost, p = u and p = 1, as one input varies and the others
// are held. inputs are the owned inputs including u and without p. axis is 'pue', 'tariff', or
// 'amortizationYears'. values is a non-empty array. Each row is
// { axis, value, pEqualsU, pEqualsOne }, the last two as ownedCost results (floors). A swept
// value the model rejects throws, as ownedCostRange does.
var SENSITIVITY_AXES = ['pue', 'tariff', 'amortizationYears'];

// The most values one sensitivity list may hold. The shipped defaults have at most three; 20 rows is a
// table a person can read, and it bounds the work done on every keystroke.
var MAX_SENSITIVITY_VALUES = 20;

// What a sensitivity box accepts as a number: an optional sign, digits with an optional decimal
// point, and an optional exponent, such as 1.2, .5, 7, or 1e-3. Number() alone would also read
// 0x10 as 16, 0b11 as 3, and 0o7 as 7, which nobody means in these boxes.
var PLAIN_NUMBER = /^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/;

// A number written with a digit other than 0, such as 1e-400, that comes out as 0 was too small
// to hold. Reading it as 0 would price something that was never typed.
function lostAsZero(text, value) { return value === 0 && /[1-9]/.test(text.split(/[eE]/)[0]); }

var TOO_SMALL = 'is too small for this page to hold; write 0 or a larger number';

// Reads a comma-separated list typed or pasted into a sensitivity box. Returns
// { values, truncated } (at most `max` numbers; truncated is true when more were left out) or
// { error: text } for the first piece that is not a plain number (see PLAIN_NUMBER), or when
// there is none, or for a piece too small to hold. It stops reading after the first value past the limit, so a huge pasted list
// costs one pass and no more.
function parseValueList(text, max) {
  var limit = max === undefined ? MAX_SENSITIVITY_VALUES : max;
  var source = String(text);
  var values = [];
  var start = 0;
  while (start <= source.length) {
    var end = source.indexOf(',', start);
    if (end === -1) { end = source.length; }
    var piece = source.slice(start, end).trim();
    start = end + 1;
    if (piece === '') { continue; }
    var value = PLAIN_NUMBER.test(piece) ? Number(piece) : NaN;
    var shown = '"' + (piece.length > 30 ? piece.slice(0, 30) + '...' : piece) + '" ';
    if (!isFinite(value)) { return { error: shown + 'is not a number this page can hold' }; }
    if (lostAsZero(piece, value)) { return { error: shown + TOO_SMALL }; }
    if (values.length === limit) { return { values: values, truncated: true }; }
    values.push(value + 0); // -0 becomes 0
  }
  if (values.length === 0) { return { error: 'enter at least one value' }; }
  return { values: values, truncated: false };
}

// A comma between two runs of digits with no space, such as 0,0917 or 1,45, may be a decimal comma
// (as written in many countries), but the list reads it as two values (0 and 917, or 1 and 45).
// Returns a sentence that says so, or null. It is a warning only: the list is still read the same
// way, so a person who meant two values is not blocked.
var DECIMAL_COMMA = /(?:^|,)\s*([+-]?[0-9]+,[0-9]+)/;

function decimalCommaWarning(text) {
  var match = DECIMAL_COMMA.exec(String(text));
  if (match === null) { return null; }
  var shown = match[1].length > 30 ? match[1].slice(0, 30) + '...' : match[1];
  return '"' + shown + '" has a comma between digits and no space, so it is read as two separate ' +
    'values. If you meant a decimal comma, write a point instead (' + shown.replace(',', '.') +
    '). Separate values with a comma and a space.';
}

function sensitivityStrip(inputs, axis, values) {
  if (inputs === null || typeof inputs !== 'object') {
    throw new TypeError('inputs must be an object');
  }
  if (SENSITIVITY_AXES.indexOf(axis) === -1) {
    throw new RangeError('axis must be one of ' + SENSITIVITY_AXES.join(', '));
  }
  if (!Array.isArray(values)) { throw new TypeError('values must be an array'); }
  if (values.length === 0) { throw new RangeError('values must not be empty'); }
  if (values.length > MAX_SENSITIVITY_VALUES) {
    throw new RangeError('values must have at most ' + MAX_SENSITIVITY_VALUES + ' entries');
  }
  return values.map(function (value) {
    var copy = {};
    Object.keys(inputs).forEach(function (key) { copy[key] = inputs[key]; });
    copy[axis] = value;
    var range = ownedCostRange(copy);
    return { axis: axis, value: value, pEqualsU: range.pEqualsU, pEqualsOne: range.pEqualsOne };
  });
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    SECONDS_PER_HOUR: SECONDS_PER_HOUR,
    HOURS_PER_YEAR: HOURS_PER_YEAR,
    validateOwnedInputs: validateOwnedInputs,
    ownedCost: ownedCost,
    ownedCostRange: ownedCostRange,
    meteredCost: meteredCost,
    committedCost: committedCost,
    committedBreakEven: committedBreakEven,
    ownedBreakEven: ownedBreakEven,
    sensitivityStrip: sensitivityStrip,
    MAX_SENSITIVITY_VALUES: MAX_SENSITIVITY_VALUES,
    parseValueList: parseValueList,
    decimalCommaWarning: decimalCommaWarning
  };
}
