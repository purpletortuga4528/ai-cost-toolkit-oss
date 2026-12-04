// Page behavior for index.html (Part 1.2). A classic script: it uses the functions that model.js
// and presets.js define as globals. It builds all output with textContent and never inserts
// text as HTML. It makes no network request.
(function () {
  'use strict';

  var TODAY = todayIso();
  // Wording as in the command line's tier C warning.
  var TIER_C_WARNING = 'single, self-interested, or contested source; treat with care';

  function todayIso() {
    var now = new Date();
    var month = String(now.getMonth() + 1);
    var day = String(now.getDate());
    return now.getFullYear() + '-' + (month.length < 2 ? '0' : '') + month + '-' +
      (day.length < 2 ? '0' : '') + day;
  }

  function byId(id) { return document.getElementById(id); }

  function el(tag, text, className) {
    var node = document.createElement(tag);
    if (text !== undefined && text !== null) { node.textContent = text; }
    if (className) { node.className = className; }
    return node;
  }

  function clear(node) {
    while (node.firstChild) { node.removeChild(node.firstChild); }
  }

  // ---- number formatting -------------------------------------------------------------------

  // From these sizes up a figure is shown in exponent form with three significant digits (such as
  // 2.78e+21). Written out in full, as toLocaleString does, and toFixed below 1e21, it would be a
  // long string that reads as precision the figures do not have.
  var BIG_AMOUNT = 1e15;  // one quadrillion: dollars, ratios, and utilizations
  var BIG_COUNT = 1e18;   // tokens and kWh, which reach 1e15 for a large fleet

  // Two decimals from $1, four below it. Four decimals would round a nonzero amount under $0.0001
  // to one figure or to zero, so it gets two significant digits instead (0.000010), or exponent
  // form when that needs more than 20 decimals.
  function dollars(value) {
    var size = Math.abs(value);
    if (size >= BIG_AMOUNT) { return '$' + value.toExponential(2); }
    if (size >= 1) { return '$' + value.toFixed(2); }
    if (size >= 0.0001 || size === 0) { return '$' + value.toFixed(4); }
    var digits = 1 - Math.floor(Math.log10(size));
    return digits <= 20 ? '$' + value.toFixed(digits) : '$' + value.toExponential(1);
  }

  // A price the user typed is said back as the number it was read as, never rounded: in the usual
  // form where that says it exactly, and with every digit otherwise.
  function enteredPrice(value) {
    var usual = dollars(value);
    return Number(usual.slice(1)) === value ? usual : '$' + value;
  }

  function plain(value, digits) {
    return Math.abs(value) >= BIG_AMOUNT ? value.toExponential(2) : value.toFixed(digits);
  }

  // 'u = 0.123', or 'u < 0.001' for a smaller utilization, which three decimals would round to one
  // figure or to zero (and u = 0 is not a valid input).
  function utilizationText(value) {
    return value < 0.001 ? 'u < 0.001' : 'u = ' + plain(value, 3);
  }

  // A needed utilization above 1. Just above it, three decimals would print "1.000, above 1".
  function neededAboveOne(value) {
    return Number(value.toFixed(3)) > 1 ? 'u = ' + plain(value, 3) + ', above 1' : 'u slightly above 1';
  }

  // A count (tokens, kWh) as a whole number. A count between 0 and 1 would round to 0 or 1.
  function grouped(value) {
    if (Math.abs(value) >= BIG_COUNT) { return value.toExponential(2); }
    if (value > 0 && value < 1) { return 'under 1'; }
    return Math.round(value).toLocaleString('en-US');
  }

  // ---- messages that are read out ----------------------------------------------------------

  // The result panels are not live regions, because they change on every keystroke. Their errors
  // and warnings are collected here and written to one alert region (#announce) only when the set
  // of them changes, so a message is not read out again for each keystroke.
  var messages = [];
  // The panel being drawn. Its name goes before each message: three fields share the label
  // "Throughput per accelerator", and without it the same words from a second panel would be taken
  // for the message already there, and not read out.
  var panel = '';
  var PANEL_NAMES = {
    'o-results': 'Owned hardware', 'm-results': 'Metered rental', 'c-results': 'Committed rental'
  };

  // shared is for a field that is not any one panel's (the API price): said once, with no name.
  function note(text, shared) {
    var said = shared || panel === '' ? text : panel + ': ' + text;
    if (messages.indexOf(said) === -1) { messages.push(said); }
  }

  function announce() {
    var region = byId('announce');
    var text = messages.join(' ');
    if (region.textContent !== text) { region.textContent = text; }
  }

  // A box of class 'error' or 'warn' holding one paragraph, which is also announced.
  function messageBox(className, text, shared) {
    var box = el('div', null, className);
    box.appendChild(el('p', text));
    note(text, shared);
    return box;
  }

  // ---- reading fields ----------------------------------------------------------------------

  // Returns { value } for a valid number, { missing: true } for an empty field, and
  // { error: text } for text that is not a number or is too small to hold.
  function readNumber(id) {
    // The fields are text fields: a number field drops a comma in some browsers and languages,
    // which turns 0,5 into 5. The same plain numbers are accepted as in the sensitivity boxes.
    var text = byId(id).value.trim();
    if (text === '') { return { missing: true }; }
    // Adding 0 turns a typed -0 into 0, which would otherwise be shown as -0.
    var value = PLAIN_NUMBER.test(text) ? Number(text) + 0 : NaN;
    if (!isFinite(value)) {
      return {
        error: text.indexOf(',') === -1 ? 'is not a number this page can hold'
          : 'is not a number; write a decimal point, not a comma, and no thousands separators'
      };
    }
    if (lostAsZero(text, value)) { return { error: TOO_SMALL }; }
    return { value: value };
  }

  function labelText(id) {
    var label = document.querySelector('label[for="' + id + '"]');
    return label ? label.textContent : id;
  }

  // Reads a map of { modelName: fieldId }. Returns { values } when every field is a number, or
  // { missing, errors } listing the empty fields and the bad ones.
  function collect(fields) {
    var values = {};
    var missing = [];
    var errors = [];
    Object.keys(fields).forEach(function (name) {
      var result = readNumber(fields[name]);
      if (result.missing) { missing.push(labelText(fields[name])); }
      else if (result.error) { errors.push(labelText(fields[name]) + ' ' + result.error); }
      else { values[name] = result.value; }
    });
    if (missing.length === 0 && errors.length === 0) { return { values: values }; }
    return { missing: missing, errors: errors };
  }

  function showNeeds(container, collected) {
    clear(container);
    if (collected.errors.length > 0) {
      var errorBox = el('div', null, 'error');
      errorBox.appendChild(el('p', 'Check these fields:'));
      var errorList = el('ul', null, 'plain');
      collected.errors.forEach(function (text) {
        errorList.appendChild(el('li', text));
        note(text + '.');
      });
      errorBox.appendChild(errorList);
      container.appendChild(errorBox);
    }
    if (collected.missing.length > 0) {
      var box = el('p', 'Enter a value for: ' + collected.missing.join('; ') + '.', 'muted');
      container.appendChild(box);
    }
  }

  var NAMES = {
    throughputPerAccelerator: 'Throughput per accelerator', accelerators: 'Accelerators',
    unitPrice: 'Unit price', amortizationYears: 'Amortization period', tdpWatts: 'TDP',
    tariff: 'Tariff', pue: 'PUE', u: 'Utilization u', p: 'p', hourlyRate: 'Hourly rate',
    apiPricePerMtok: 'API price'
  };

  // The model's messages start with an input name such as "pue" or "u". Show the field's name
  // instead.
  function friendly(message) {
    var first = message.split(' ')[0];
    if (Object.prototype.hasOwnProperty.call(NAMES, first)) {
      return NAMES[first] + message.slice(first.length);
    }
    return message.charAt(0).toUpperCase() + message.slice(1);
  }

  function showError(container, message) {
    clear(container);
    container.appendChild(messageBox('error', friendly(message) + '.'));
  }

  // A problem in one part of a panel (a break-even that cannot be calculated): shown inside the
  // panel, next to the parts that did work.
  function showPartProblem(container, what, error) {
    container.appendChild(messageBox('error', what + ' could not be calculated: ' + error.message + '.'));
  }

  // Runs one panel's render. If it throws, the panel shows the error (as an alert) and the
  // panels after it still render, so none is left showing numbers from an earlier input.
  // `alsoClear` names panels that depend on this one and must not keep old content.
  function safely(id, render, alsoClear) {
    panel = PANEL_NAMES[id] || '';
    try {
      render();
    } catch (error) {
      showError(byId(id), error.message);
      (alsoClear || []).forEach(function (other) { clear(byId(other)); });
    }
  }

  // The metered cost as a multiple of the API price, as text, or null when the multiple is beyond
  // what a number can hold. Below 0.01 two decimals would round it to one figure or to zero, so it
  // keeps two significant digits.
  function ratioText(cost, api) {
    var ratio = cost / api;
    if (!isFinite(ratio)) { return null; }
    if (ratio === 0 && cost > 0) { return null; }  // too small for a number, not zero
    if (ratio > 0 && ratio < 0.01) { return ratio.toPrecision(2); }
    return plain(ratio, 2);
  }

  // Why a ratio cannot be shown: the rental cost is huge, the API price is tiny, or both, or the
  // cost is so far below the price that the ratio comes out as 0.
  function noRatioReason(cost, api) {
    var entered = 'API price you entered (' + enteredPrice(api) + ' per million output tokens)';
    var rental = 'rental cost per million output tokens (' + dollars(cost) + ')';
    var hugeCost = cost >= BIG_AMOUNT;
    var tinyPrice = api < 1e-6;
    if (cost / api === 0) {
      return 'The ' + rental + ' is far below the ' + entered;
    }
    if (hugeCost && tinyPrice) {
      return 'The ' + rental + ' is too large and the ' + entered + ' too small to compare';
    }
    if (hugeCost) {
      return 'The ' + rental + ' is too large to compare with the API price';
    }
    return 'The ' + entered + ' is too small to compare with';
  }

  function apiPrice() {
    var result = readNumber('api-price');
    if (result.value !== undefined && result.value > 0) { return result.value; }
    return null;
  }

  function apiPriceNote(container) {
    var result = readNumber('api-price');
    if (result.error) {
      container.appendChild(messageBox('error', 'API price ' + result.error + '.', true));
    } else if (result.value !== undefined && result.value <= 0) {
      container.appendChild(el('p', 'API price must be greater than 0 to compare.', 'muted'));
    } else if (result.missing) {
      container.appendChild(el('p', 'Enter an API price above to see a comparison and break-even.', 'muted'));
    }
  }

  // ---- tables ------------------------------------------------------------------------------

  function table(caption, headings, rows, numericFrom) {
    var wrap = el('div', null, 'scroll');
    var t = document.createElement('table');
    t.appendChild(el('caption', caption));
    var head = document.createElement('thead');
    var headRow = document.createElement('tr');
    headings.forEach(function (text, index) {
      var th = el('th', text, index >= numericFrom ? 'num' : '');
      th.setAttribute('scope', 'col');
      headRow.appendChild(th);
    });
    head.appendChild(headRow);
    t.appendChild(head);
    var body = document.createElement('tbody');
    rows.forEach(function (row) {
      var tr = document.createElement('tr');
      row.forEach(function (cell, index) {
        var td;
        if (index === 0) {
          td = el('th', cell);
          td.setAttribute('scope', 'row');
        } else {
          td = el('td', cell, index >= numericFrom ? 'num' : '');
        }
        tr.appendChild(td);
      });
      body.appendChild(tr);
    });
    t.appendChild(body);
    wrap.appendChild(t);
    return wrap;
  }

  // ---- presets -----------------------------------------------------------------------------

  var CUSTOM = 'custom';

  function dayCount(count) { return count + (count === 1 ? ' day' : ' days'); }

  function presetById(group, id) {
    for (var i = 0; i < PRESETS[group].length; i += 1) {
      if (PRESETS[group][i].id === id) { return PRESETS[group][i]; }
    }
    return null;
  }

  function describePreset(preset) {
    var status = presetStatus(preset, TODAY);
    var parts = [preset.kind === 'scenario' ? 'Scenario value' : 'Published value',
      'tier ' + preset.tier, 'as of ' + preset.as_of];
    if (status.scenario) {
      parts.push('no stale clock');
    } else {
      parts.push('shelf life ' + dayCount(status.shelfLifeDays) + ', age ' + dayCount(status.ageDays));
    }
    return parts.join(', ') + '.';
  }

  function fillPresetSelect(selectId, group) {
    var select = byId(selectId);
    clear(select);
    var custom = el('option', 'Custom value');
    custom.value = CUSTOM;
    select.appendChild(custom);
    PRESETS[group].forEach(function (preset) {
      var option = el('option', preset.label + ' (' + preset.value + ')');
      option.value = preset.id;
      select.appendChild(option);
    });
  }

  // One function per preset field that draws the line under it again, leaving the choice as it is.
  var sourceLines = [];

  // Wires one preset select to its number field. Choosing a preset fills the field; typing in
  // the field selects the preset with that number, or Custom. The source line under the field
  // describes the selected preset and its source, and warns when it is tier C. Stale warnings go
  // in the banner.
  function wirePreset(group, selectId, inputId, sourceId, onChange) {
    var select = byId(selectId);
    var input = byId(inputId);
    var source = byId(sourceId);

    function showSource() {
      clear(source);
      var preset = presetById(group, select.value);
      if (!preset) {
        source.textContent = 'Custom value: no source.';
        return;
      }
      source.appendChild(document.createTextNode(describePreset(preset) + ' Source: '));
      var link = el('a', preset.source_url);
      link.href = preset.source_url;
      link.rel = 'noopener noreferrer';
      source.appendChild(link);
      source.appendChild(document.createTextNode('. ' + preset.note));
      if (preset.tier === 'C') {
        source.appendChild(el('strong', ' Warning: tier C, a ' + TIER_C_WARNING + '.'));
      }
    }

    // The field is read as the results read it (undefined when empty or not a plain number).
    function matching() {
      var typed = readNumber(inputId).value;
      var matched = null;
      PRESETS[group].forEach(function (preset) {
        if (typed === preset.value) { matched = preset; }
      });
      return matched;
    }

    // After Back or reload the browser puts back the number, and sometimes the choice, without any
    // event. A choice that fits the number stays; otherwise the number decides, as when typing.
    function restored() {
      var chosen = presetById(group, select.value);
      if (!chosen || readNumber(inputId).value !== chosen.value) {
        var matched = matching();
        select.value = matched ? matched.id : CUSTOM;
      }
      showSource();
    }

    select.addEventListener('change', function () {
      var preset = presetById(group, select.value);
      if (preset) { input.value = String(preset.value); }
      showSource();
      onChange();
    });
    input.addEventListener('input', function () {
      var matched = matching();
      select.value = matched ? matched.id : CUSTOM;
      showSource();
      onChange();
    });
    showSource();
    sourceLines.push(showSource);
    return restored;
  }

  // The presets whose values the two fields use: the one chosen in the list, or, with "Custom value"
  // chosen, any preset whose number the field still holds. The number is what the results are
  // worked out from, so its warnings stay with it (as in the sensitivity strip).
  function presetsInUse() {
    var inUse = [];
    [['tariff', 'o-tariff-preset', 'o-tariff'], ['pue', 'o-pue-preset', 'o-pue']].forEach(function (ids) {
      var chosen = presetById(ids[0], byId(ids[1]).value);
      if (chosen) { inUse.push(chosen); return; }
      var typed = readNumber(ids[2]).value;  // undefined when empty or not a number
      inUse = inUse.concat(PRESETS[ids[0]].filter(function (preset) { return preset.value === typed; }));
    });
    return inUse;
  }

  // What to warn about a preset whose value is in use: in a field, or in the sensitivity strip.
  function presetWarnings(preset) {
    var warnings = [];
    var status = presetStatus(preset, TODAY);
    if (status.stale) {
      warnings.push('Stale preset: "' + preset.label + '" was read on ' + preset.as_of +
        ', ' + dayCount(status.ageDays) + ' ago, and its shelf life is ' +
        dayCount(status.shelfLifeDays) + '. Check the source before relying on it.');
    }
    if (status.future) {
      warnings.push('Preset "' + preset.label + '" has an as-of date after ' +
        'today (' + preset.as_of + '). Check this computer\'s date and the preset.');
    }
    if (preset.tier === 'C') {
      warnings.push('Preset "' + preset.label + '" is tier C: ' + TIER_C_WARNING + '.');
    }
    return warnings;
  }

  // The banner is a live region, so it is rebuilt only when what it says changes (review 3).
  function renderStaleBanner() {
    var banner = byId('stale-banner');
    var warnings = [];
    presetsInUse().forEach(function (preset) {
      warnings = warnings.concat(presetWarnings(preset));
    });
    if (banner.textContent === warnings.join('')) { return; }
    clear(banner);
    warnings.forEach(function (text) {
      var box = el('div', null, 'warn');
      box.appendChild(el('p', text));
      banner.appendChild(box);
    });
  }

  function renderPresetTable() {
    var rows = [];
    Object.keys(PRESETS).forEach(function (group) {
      PRESETS[group].forEach(function (preset) {
        var status = presetStatus(preset, TODAY);
        var state = status.scenario ? 'Scenario, no stale clock' : (status.stale ? 'STALE' : 'Within shelf life');
        rows.push([group === 'tariff' ? 'Tariff' : 'PUE', preset.label, String(preset.value),
          preset.tier === 'C' ? 'C (treat with care)' : preset.tier, preset.as_of, status.scenario ? 'none' : dayCount(status.shelfLifeDays),
          state, preset.source_url]);
      });
    });
    var holder = byId('presets-table');
    clear(holder);
    var wrap = table('Presets, as of ' + TODAY,
      ['Kind', 'Preset', 'Value', 'Tier', 'As of', 'Shelf life', 'State', 'Source'], rows, 99);
    // Make each source cell a link.
    var cells = wrap.querySelectorAll('tbody tr');
    for (var i = 0; i < cells.length; i += 1) {
      var last = cells[i].lastChild;
      var url = last.textContent;
      clear(last);
      var link = el('a', url);
      link.href = url;
      link.rel = 'noopener noreferrer';
      last.appendChild(link);
    }
    holder.appendChild(wrap);
  }

  // ---- owned hardware ----------------------------------------------------------------------

  var OWNED_FIELDS = {
    throughputPerAccelerator: 'o-tps', accelerators: 'o-acc', unitPrice: 'o-price',
    amortizationYears: 'o-years', tdpWatts: 'o-tdp', tariff: 'o-tariff', pue: 'o-pue', u: 'o-u'
  };

  function renderOwned() {
    var out = byId('o-results');
    var sens = byId('s-results');
    var collected = collect(OWNED_FIELDS);
    if (!collected.values) {
      showNeeds(out, collected);
      clear(sens);
      return;
    }
    var inputs = collected.values;
    var range;
    try {
      range = ownedCostRange(inputs);
    } catch (error) {
      showError(out, error.message);
      clear(sens);
      return;
    }
    clear(out);
    var floorNote = el('p', 'Floor: ', 'floor');
    floorNote.appendChild(document.createTextNode(
      'these figures leave out the items listed under "Read this first".'));
    out.appendChild(floorNote);
    var lowU = range.pEqualsU;
    var highP = range.pEqualsOne;
    out.appendChild(table('Cost per million output tokens, owned hardware (floor)',
      ['Quantity', 'p = u (powered only while producing)', 'p = 1 (powered all year)'],
      [['Cost per million output tokens', dollars(lowU.costPerMtok), dollars(highP.costPerMtok)],
       ['Energy cost per year', dollars(lowU.energyCostPerYear), dollars(highP.energyCostPerYear)],
       ['Energy, kWh per year', grouped(lowU.energyKWhPerYear), grouped(highP.energyKWhPerYear)]],
      1));
    out.appendChild(el('p', 'Common to both: ' + grouped(lowU.tokensPerYear) + ' output tokens per ' +
      'year at u = ' + inputs.u + ', and capital of ' + dollars(lowU.capitalPerYear) + ' per year over ' +
      inputs.amortizationYears + (inputs.amortizationYears === 1 ? ' year' : ' years') +
      '. The floor for a real deployment sits between the two columns, because p is between u ' +
      'and 1.', 'muted'));

    var api = apiPrice();
    if (api !== null) {
      var rows = [];
      [['powered only while producing (p = u)', 'equalsU'], ['powered all year (p = 1)', 'always']]
        .forEach(function (pair) {
          var be;
          var text;
          try {
            be = ownedBreakEven(Object.assign({ apiPricePerMtok: api, powered: pair[1] }, withoutUtilization(inputs)));
          } catch (error) {
            rows.push([pair[0], 'cannot be calculated: ' + error.message]);
            note('Break-even, ' + pair[0] + ', could not be calculated: ' + error.message + '.');
            return;
          }
          if (be.belowAtEveryU) {
            text = 'none: owned hardware costs less than the API price at every u';
          } else if (be.utilization === null) {
            text = 'none: the API price is at or below the energy cost per token';
          } else if (be.reachable) {
            text = utilizationText(be.utilization);
          } else {
            text = 'not reachable: would need ' + neededAboveOne(be.utilization);
          }
          rows.push([pair[0], text]);
        });
      out.appendChild(table('Break-even utilization against ' + enteredPrice(api) + ' per million output tokens (floor)',
        ['Assumption', 'Owned hardware matches the API price at'], rows, 99));
    } else {
      apiPriceNote(out);
    }
    renderSensitivity(inputs);
  }

  function withoutUtilization(inputs) {
    var copy = {};
    Object.keys(inputs).forEach(function (key) { if (key !== 'u') { copy[key] = inputs[key]; } });
    return copy;
  }

  // ---- sensitivity strip -------------------------------------------------------------------

  var STRIP_AXES = [
    { axis: 'pue', input: 's-pue', hint: 's-pue-hint', title: 'PUE', format: function (v) { return String(v); } },
    { axis: 'tariff', input: 's-tariff', hint: 's-tariff-hint', title: 'Tariff, dollars per kWh', format: function (v) { return '$' + v; } },
    { axis: 'amortizationYears', input: 's-years', hint: 's-years-hint', title: 'Amortization, years', format: function (v) { return String(v); } }
  ];

  function renderSensitivity(inputs) {
    var out = byId('s-results');
    clear(out);
    panel = 'Sensitivity strip';
    STRIP_AXES.forEach(function (axis) {
      var parsed = parseValueList(byId(axis.input).value);
      var comma = decimalCommaWarning(byId(axis.input).value);
      if (comma !== null) { out.appendChild(messageBox('warn', axis.title + ': ' + comma)); }
      if (parsed.error) {
        out.appendChild(messageBox('error', axis.title + ': ' + parsed.error + '.'));
        return;
      }
      // A listed value that is a preset's carries that preset's warnings, selected or not.
      (PRESETS[axis.axis] || []).forEach(function (preset) {
        if (parsed.values.indexOf(preset.value) === -1) { return; }
        presetWarnings(preset).forEach(function (text) {
          out.appendChild(messageBox('warn', axis.title + ': ' + text));
        });
      });
      try {
        var rows = sensitivityStrip(inputs, axis.axis, parsed.values).map(function (row) {
          return [axis.format(row.value), dollars(row.pEqualsU.costPerMtok), dollars(row.pEqualsOne.costPerMtok)];
        });
        out.appendChild(table(axis.title + ': cost per million output tokens (floor)',
          [axis.title, 'p = u', 'p = 1'], rows, 1));
        if (parsed.truncated) {
          var cut = axis.title + ': only the first ' + MAX_SENSITIVITY_VALUES +
            ' values are used; the rest of the list is ignored.';
          note(cut);
          out.appendChild(el('p', cut, 'muted'));
        }
      } catch (error) {
        out.appendChild(messageBox('error', axis.title + ': ' + friendly(error.message) + '.'));
      }
    });
  }

  function fillStripDefaults() {
    STRIP_AXES.forEach(function (axis) {
      byId(axis.input).value = SENSITIVITY_DEFAULTS[axis.axis].values.join(', ');
      byId(axis.hint).textContent = SENSITIVITY_DEFAULTS[axis.axis].note;
    });
  }

  // ---- rental ------------------------------------------------------------------------------

  var SATURATED_NOTE = 'If the throughput is a saturated-batch benchmark figure, a real request ' +
    'pattern costs more per token than this.';

  function renderMetered() {
    var out = byId('m-results');
    var collected = collect({ hourlyRate: 'm-rate', throughputPerAccelerator: 'm-tps' });
    if (!collected.values) { showNeeds(out, collected); return; }
    var result;
    try {
      result = meteredCost(collected.values);
    } catch (error) {
      showError(out, error.message);
      return;
    }
    clear(out);
    out.appendChild(table('Metered rental',
      ['Quantity', 'Value'],
      [['Cost per million output tokens', dollars(result.costPerMtok)],
       ['Depends on utilization?', 'No']], 1));
    var api = apiPrice();
    if (api !== null) {
      var times = ratioText(result.costPerMtok, api);
      if (times === null) {
        var size = result.costPerMtok / api === 0 ? 'small' : 'large';
        var reason = noRatioReason(result.costPerMtok, api) + ': the ratio is too ' + size + ' to show.';
        note(reason);
        out.appendChild(el('p', reason + ' A metered rental has no break-even utilization.'));
      } else {
        out.appendChild(el('p', 'This is ' + times + ' times the API price you entered (' +
          enteredPrice(api) + ' per million output tokens). A metered rental has no break-even utilization.'));
      }
    } else {
      apiPriceNote(out);
    }
    out.appendChild(el('p', SATURATED_NOTE, 'muted'));
  }

  function renderCommitted() {
    var out = byId('c-results');
    var collected = collect({ hourlyRate: 'c-rate', throughputPerAccelerator: 'c-tps', u: 'c-u' });
    if (!collected.values) { showNeeds(out, collected); return; }
    var result;
    try {
      result = committedCost(collected.values);
    } catch (error) {
      showError(out, error.message);
      return;
    }
    clear(out);
    out.appendChild(table('Committed rental',
      ['Quantity', 'Value'],
      [['Cost per million output tokens at u = ' + collected.values.u, dollars(result.costPerMtok)],
       ['Cost at u = 1 (fully used)', dollars(meteredCost(collected.values).costPerMtok)]], 1));
    var api = apiPrice();
    if (api !== null) {
      var be = null;
      try {
        be = committedBreakEven({
          hourlyRate: collected.values.hourlyRate,
          throughputPerAccelerator: collected.values.throughputPerAccelerator,
          apiPricePerMtok: api
        });
      } catch (error) {
        showPartProblem(out, 'Break-even', error);
      }
      if (be !== null) {
        var text;
        if (be.belowAtEveryU) {
          text = 'There is no break-even utilization against ' + enteredPrice(api) +
            ': at an hourly rate of 0 the committed rental costs less than the API price at every u.';
        } else if (be.reachable) {
          text = 'Break-even utilization against ' + enteredPrice(api) + ': ' + utilizationText(be.utilization) + '.';
        } else {
          text = 'Break-even against ' + enteredPrice(api) + ' is not reachable: it would need ' +
            neededAboveOne(be.utilization) + ', so a fully used committed rental still costs more than the API price.';
        }
        out.appendChild(el('p', text));
      }
    } else {
      apiPriceNote(out);
    }
    out.appendChild(el('p', SATURATED_NOTE, 'muted'));
  }

  // ---- start-up ----------------------------------------------------------------------------

  // The page can stay open past midnight, and a preset's age is counted from today. The lines under
  // the fields and the preset table are drawn again here; renderAll draws the banner and the strip.
  function followTheDay() {
    var today = todayIso();
    if (today === TODAY) { return; }
    TODAY = today;
    sourceLines.forEach(function (draw) { draw(); });
    renderPresetTable();
  }

  function renderAll() {
    followTheDay();
    messages = [];
    safely('stale-banner', renderStaleBanner);
    safely('o-results', renderOwned, ['s-results']);
    safely('m-results', renderMetered);
    safely('c-results', renderCommitted);
    announce();
  }

  function init() {
    fillPresetSelect('o-tariff-preset', 'tariff');
    fillPresetSelect('o-pue-preset', 'pue');
    var restored = [
      wirePreset('tariff', 'o-tariff-preset', 'o-tariff', 'o-tariff-source', renderAll),
      wirePreset('pue', 'o-pue-preset', 'o-pue', 'o-pue-source', renderAll)
    ];
    fillStripDefaults();
    renderPresetTable();

    ['api-price', 'o-tps', 'o-acc', 'o-price', 'o-years', 'o-tdp', 'o-u', 's-pue', 's-tariff', 's-years',
      'm-rate', 'm-tps', 'c-rate', 'c-tps', 'c-u'].forEach(function (id) {
      byId(id).addEventListener('input', renderAll);
    });
    renderAll();

    // A page left alone is checked once a minute.
    window.setInterval(function () {
      if (todayIso() !== TODAY) { renderAll(); }
    }, 60000);

    // Back and reload put field values back after this script has run, with no input event, so
    // draw again whenever the page is shown. A page kept in memory may also be from another day.
    window.addEventListener('pageshow', function () {
      restored.forEach(function (update) { update(); });
      renderPresetTable();
      renderAll();
    });
  }

  init();
}());
