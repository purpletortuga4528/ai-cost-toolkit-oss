'use strict';
// Static checks on index.html, display.css, and the scripts the page loads, run with
// `node --test` from web/.
//   - Contrast: the page takes every color from tokens defined in display.css for four
//     combinations (light or dark, standard or high contrast). Each combination is checked with
//     the formulas in the WCAG 2.2 glossary (relative luminance and contrast ratio). Standard:
//     text 4.5:1 (SC 1.4.3), borders, focus outlines, and the pressed state 3:1 (SC 1.4.11).
//     High contrast: text 7:1 (SC 1.4.6, Level AAA), non-text 3:1 (SC 1.4.11 has no enhanced
//     level). Neither the page's style block nor display.css may hold a color outside the token
//     blocks, so a new color cannot be added without a check. The check lists what is allowed;
//     a property it does not know is reported for a person to look at.
//   - Labels: every input and select has a visible <label for>, and every aria-describedby
//     points at an element that exists. The display-option buttons are in labeled groups.
//   - Privacy: the page loads nothing from another origin, and the scripts use no network,
//     dynamic-code, or HTML-insertion API. Only display.js may use localStorage, and only for
//     the key "display-options".
// These checks do not replace testing with a screen reader or a keyboard walk-through.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');

const WEB = path.join(__dirname, '..');
const html = fs.readFileSync(path.join(WEB, 'index.html'), 'utf8');
const displayCss = fs.readFileSync(path.join(WEB, 'display.css'), 'utf8');
const inlineStyle = (/<style>([\s\S]*?)<\/style>/.exec(html) || [null, ''])[1];

function channel(value8) {
  const s = value8 / 255;
  return s <= 0.04045 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
}
function luminance(hex) {
  const n = parseInt(hex.slice(1), 16);
  return 0.2126 * channel((n >> 16) & 255) + 0.7152 * channel((n >> 8) & 255) + 0.0722 * channel(n & 255);
}
function contrast(a, b) {
  const la = luminance(a);
  const lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

test('contrast formula: black on white is 21:1 and a color on itself is 1:1', () => {
  assert.ok(Math.abs(contrast('#000000', '#ffffff') - 21) < 1e-9);
  assert.ok(Math.abs(contrast('#777777', '#777777') - 1) < 1e-9);
});

// ---- the four palettes in display.css ------------------------------------------------------

const TOKENS = ['bg', 'fg', 'muted', 'link', 'border', 'focus', 'panel', 'field-bg', 'field-border',
  'notice-border', 'warn-bg', 'warn-fg', 'warn-border', 'error-bg', 'error-fg', 'error-border',
  'pressed-bg', 'pressed-fg'];

function stripComments(css) { return css.replace(/\/\*[\s\S]*?\*\//g, ''); }

// Splits CSS into top-level blocks and the body of the dark media block.
function parseCss(css) {
  let text = stripComments(css);
  let media = '';
  const start = text.indexOf('@media (prefers-color-scheme: dark)');
  if (start !== -1) {
    const open = text.indexOf('{', start);
    let depth = 0;
    let end = open;
    for (; end < text.length; end += 1) {
      if (text[end] === '{') { depth += 1; }
      if (text[end] === '}') { depth -= 1; if (depth === 0) { break; } }
    }
    media = text.slice(open + 1, end);
    text = text.slice(0, start) + text.slice(end + 1);
  }
  return { top: blocks(text), media: blocks(media) };
}
function blocks(text) {
  const out = [];
  const re = /([^{}]+)\{([^{}]*)\}/g;
  let m;
  while ((m = re.exec(text)) !== null) {
    out.push({ selector: m[1].replace(/\s+/g, ' ').trim(), body: m[2] });
  }
  return out;
}
function tokensOf(body) {
  const map = {};
  const re = /--([a-z-]+)\s*:\s*([^;]+)(?:;|$)/g;
  let m;
  while ((m = re.exec(body)) !== null) { map[m[1]] = m[2].trim(); }
  return map;
}
function palette(list, selector) {
  // A selector may also appear in a block that only sets color-scheme; count the token blocks.
  const found = list.filter((b) => b.selector === selector && Object.keys(tokensOf(b.body)).length > 0);
  assert.strictEqual(found.length, 1, 'expected exactly one token block for ' + selector + ', found ' + found.length);
  return tokensOf(found[0].body);
}

const parsed = parseCss(displayCss);
const PALETTES = {
  'light standard': palette(parsed.top, ':root'),
  'light high': palette(parsed.top, ':root[data-contrast="high"]'),
  'dark standard': palette(parsed.top, ':root[data-theme="dark"]'),
  'dark high': palette(parsed.top, ':root[data-theme="dark"][data-contrast="high"]')
};

test('each of the four combinations defines every token as a six-digit hex color', () => {
  for (const name of Object.keys(PALETTES)) {
    for (const token of TOKENS) {
      assert.match(PALETTES[name][token] || '', /^#[0-9a-fA-F]{6}$/, name + ' --' + token);
    }
    const extra = Object.keys(PALETTES[name]).filter((t) => TOKENS.indexOf(t) === -1);
    assert.deepStrictEqual(extra, [], name + ' defines unchecked tokens: ' + extra.join(', '));
  }
});

test('the system-dark rules repeat the two dark palettes and skip an explicit light choice', () => {
  const darkStandard = palette(parsed.media, ':root:not([data-theme="light"])');
  const darkHigh = palette(parsed.media, ':root:not([data-theme="light"])[data-contrast="high"]');
  assert.deepStrictEqual(darkStandard, PALETTES['dark standard']);
  assert.deepStrictEqual(darkHigh, PALETTES['dark high']);
});

// [foreground token, background token, kind, what it is]. Kind t is text, n is non-text.
const PAIRS = [
  ['fg', 'bg', 't', 'body text'],
  ['fg', 'panel', 't', 'text in the notice, table headings, buttons, and code'],
  ['muted', 'bg', 't', 'muted and hint text'],
  ['muted', 'panel', 't', 'muted text in the notice'],
  ['link', 'bg', 't', 'links'],
  ['link', 'panel', 't', 'links on a panel'],
  ['fg', 'field-bg', 't', 'text in fields'],
  ['warn-fg', 'warn-bg', 't', 'warning text'],
  ['error-fg', 'error-bg', 't', 'error text'],
  ['pressed-fg', 'pressed-bg', 't', 'text on a pressed display-option button'],
  ['field-border', 'bg', 'n', 'input borders'],
  ['border', 'bg', 'n', 'section and table borders'],
  ['border', 'panel', 'n', 'table borders on a panel'],
  ['notice-border', 'panel', 'n', 'notice border'],
  ['fg', 'bg', 'n', 'button border'],
  ['warn-border', 'bg', 'n', 'warning border'],
  ['error-border', 'bg', 'n', 'error border'],
  ['focus', 'bg', 'n', 'focus outline'],
  ['focus', 'panel', 'n', 'focus outline on a panel'],
  ['pressed-bg', 'bg', 'n', 'pressed button against the page'],
  ['pressed-bg', 'panel', 'n', 'pressed button against an unpressed one']
];

test('every color pair meets its WCAG ratio in all four combinations', () => {
  for (const name of Object.keys(PALETTES)) {
    const high = name.indexOf('high') !== -1;
    const minimum = { t: high ? 7 : 4.5, n: 3 };
    for (const [fg, bg, kind, what] of PAIRS) {
      const ratio = contrast(PALETTES[name][fg], PALETTES[name][bg]);
      assert.ok(ratio >= minimum[kind], name + ', ' + what + ': ' + PALETTES[name][fg] + ' on ' +
        PALETTES[name][bg] + ' is ' + ratio.toFixed(2) + ':1, needs ' + minimum[kind]);
    }
  }
});

test('the light and dark palettes really differ, and high contrast differs from standard', () => {
  assert.notStrictEqual(PALETTES['light standard'].bg, PALETTES['dark standard'].bg);
  assert.notStrictEqual(PALETTES['light standard'].fg, PALETTES['light high'].fg);
  assert.notStrictEqual(PALETTES['dark standard'].fg, PALETTES['dark high'].fg);
  assert.ok(luminance(PALETTES['light standard'].bg) > 0.5);
  assert.ok(luminance(PALETTES['dark standard'].bg) < 0.1);
  assert.ok(luminance(PALETTES['light high'].bg) > 0.5);
  assert.ok(luminance(PALETTES['dark high'].bg) < 0.1);
});

// The color check lists what is allowed, so that anything new fails and a person looks at it.
// Properties that cannot paint a color:
const NO_COLOR = new Set(['align-items', 'border-collapse', 'border-radius', 'border-style', 'border-width',
  'box-sizing', 'clip-path', 'cursor', 'display', 'flex-direction', 'flex-wrap', 'font', 'font-display',
  'font-family', 'font-size', 'font-variant-numeric', 'font-weight', 'gap', 'grid-template-columns', 'height',
  'margin', 'margin-top', 'max-width', 'min-width', 'outline-offset', 'outline-width', 'overflow',
  'overflow-wrap', 'overflow-x', 'padding', 'position', 'src', 'text-align', 'vertical-align', 'white-space',
  'width']);
// Properties whose value may hold only var(--token), lengths, and a line style:
const PAINTS = new Set(['color', 'background', 'border', 'border-color', 'outline']);
// The only places a token may be given a value in display.css: [inside the dark media block?, selector].
const TOKEN_BLOCKS = [
  ':root', ':root[data-contrast="high"]', ':root[data-theme="dark"]',
  ':root[data-theme="dark"][data-contrast="high"]',
  '@media (prefers-color-scheme: dark) :root:not([data-theme="light"])',
  '@media (prefers-color-scheme: dark) :root:not([data-theme="light"])[data-contrast="high"]'
];

// Every declaration with the selectors and at-rules around it. A piece that is not understood is
// returned too, so that it is reported.
function declarations(css) {
  const found = [];
  const around = [];
  let piece = '';
  for (const char of stripComments(css)) {
    if (char === '{') {
      around.push(piece.replace(/\s+/g, ' ').trim());
      piece = '';
    } else if (char === ';' || char === '}') {
      const text = piece.trim();
      const colon = text.indexOf(':');
      if (text !== '') {
        found.push({ where: around.join(' '), property: colon < 0 ? '' : text.slice(0, colon).trim().toLowerCase(),
          value: colon < 0 ? text : text.slice(colon + 1).trim() });
      }
      piece = '';
      if (char === '}') { around.pop(); }
    } else {
      piece += char;
    }
  }
  if (piece.trim() !== '' || around.length) { found.push({ where: 'end', property: '', value: piece.trim() }); }
  return found;
}

function colorProblems(css, tokenBlocks) {
  return declarations(css).filter(({ where, property, value }) => {
    if (property.startsWith('--')) {
      return !(tokenBlocks.indexOf(where) !== -1 && TOKENS.indexOf(property.slice(2)) !== -1 &&
        /^#[0-9a-fA-F]{6}$/.test(value));
    }
    if (property === 'color-scheme') { return !/^(light|dark|light dark)$/.test(value); }
    if (NO_COLOR.has(property)) { return false; }
    if (!PAINTS.has(property)) { return true; }
    const left = value.replace(/var\(--[a-z-]+\)/g, ' ').replace(/(^|\s)(\d*\.?\d+(px|rem|em)|0|solid|double)(?=\s|$)/g, ' ');
    return left.trim() !== '';
  }).map((d) => d.where + ' { ' + d.property + ': ' + d.value + ' }');
}

test('the page CSS holds no literal color: every color comes from a token', () => {
  assert.strictEqual((html.match(/<style\b/gi) || []).length, 1, 'one style block, the one checked');
  assert.ok(inlineStyle.length > 0, 'index.html has an inline style block');
  assert.ok(declarations(inlineStyle).length > 50, 'the style block was read');
  assert.deepStrictEqual(colorProblems(inlineStyle, []), []);
  assert.ok(declarations(displayCss).length > 100, 'display.css was read');
  assert.deepStrictEqual(colorProblems(displayCss, TOKEN_BLOCKS), []);
});

test('the color check reports a literal color wherever a style rule could hold one', () => {
  const bad = ['.floor { font-weight: 700; color: crimson; }', 'a { color: #ffff00; }', 'a { color: #ffff00 }',
    'a { COLOR: Red; }', 'p { border: 1px solid tomato; }', 'p { background: url(x.png); }',
    'p { color: var(--fg, red); }', 'p { color: rgb(0 0 0); }', 'p { color: CanvasText; }',
    'p { box-shadow: 0 0 2px yellow; }', 'p { accent-color: var(--fg); }', 'p { color: var(--fg) !important; }',
    'body { --fg: #ffff00; }', ':root { --extra: #ffff00; }', ':root { --fg: yellow; }',
    ':root:not([data-theme="light"]) { --fg: #ffff00; }', '@media print { :root { --fg: #ffff00; } }',
    ':root { color-scheme: only light; }', 'a { color: red; & b { margin: 0; } }', '@import "x.css";',
    'a { color: var(--fg); } b { color: red'];
  for (const css of bad) { assert.ok(colorProblems(css, TOKEN_BLOCKS).length > 0, css); }
  assert.ok(colorProblems(':root { --fg: #ffff00; }', []).length > 0, 'no token block in the page style');
  const good = ':root { --fg: #000000; color-scheme: light dark } p { color: var(--fg); border: 1px solid ' +
    'var(--border); margin: 0 }';
  assert.deepStrictEqual(colorProblems(good, TOKEN_BLOCKS), []);
});

// Colors can also be set outside a style sheet. SVG and image files are not looked for here; the
// page may load none (checked below).
function markupColorProblems(markup) {
  return markup.match(/<[a-z][^>]*\s(style|color|bgcolor|text|link|alink|vlink)\s*=|<font\b|<svg\b/gi) || [];
}
const SCRIPT_STYLE = /\.style\b|\[['"]style['"]\]|cssText|insertRule|setAttribute\(\s*['"](style|color|bgcolor)['"]|\.(bgColor|fgColor)\b/;

test('no color is set by an attribute or by a script', () => {
  assert.deepStrictEqual(markupColorProblems(html), []);
  for (const bad of ['<p style="color:red">', '<body bgcolor="red">', '<font color=red>', '<svg>']) {
    assert.ok(markupColorProblems(bad).length > 0, bad);
  }
  for (const file of ['ui.js', 'display.js', 'model.js', 'presets.js']) {
    assert.ok(!SCRIPT_STYLE.test(fs.readFileSync(path.join(WEB, file), 'utf8')), file);
  }
  for (const bad of ['a.style.color = x', "a['style']", 'a.cssText = x', "a.setAttribute('style', x)"]) {
    assert.ok(SCRIPT_STYLE.test(bad), bad);
  }
});

test('every var(--token) in the page CSS and display.css is a defined token', () => {
  const all = stripComments(inlineStyle) + stripComments(displayCss);
  const used = new Set((all.match(/var\(--([a-z-]+)\)/g) || []).map((s) => s.slice(6, -1)));
  assert.ok(used.size >= 10, 'expected the page to use tokens, found ' + used.size);
  for (const token of used) { assert.ok(TOKENS.indexOf(token) !== -1, '--' + token + ' is not a checked token'); }
});

test('focus: a visible outline from the focus token, never removed', () => {
  const css = stripComments(displayCss) + stripComments(inlineStyle);
  assert.match(css, /:focus-visible\s*\{[^}]*outline:\s*3px solid var\(--focus\)/);
  assert.ok(!/outline\s*:\s*(none|0)\b/.test(css), 'an outline is removed');
});

test('the pressed state of a display-option button is shown by color pair and weight', () => {
  const css = stripComments(inlineStyle);
  const rule = /\[aria-pressed="true"\]\s*\{([^}]*)\}/.exec(css);
  assert.ok(rule, 'no [aria-pressed="true"] rule');
  assert.match(rule[1], /var\(--pressed-bg\)/);
  assert.match(rule[1], /var\(--pressed-fg\)/);
  assert.match(rule[1], /font-weight:\s*700/);
});

// ---- high contrast adds structure, not only color (session 18) ------------------------------
// Standard light is already very high in contrast, so a color-only change cannot be seen. High
// contrast therefore also changes structure: thicker borders, no gray panel fill, a thicker focus
// ring. The rules sit in the page's inline style under :root[data-contrast="high"] (no data-theme,
// so they apply to light and dark alike) and take every color from the tokens.
const HC = ':root[data-contrast="high"]';
// The inline style without its @media blocks (nested braces), and the @media blocks alone.
const mediaBlocks = stripComments(inlineStyle).match(/@media[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}/g) || [];
const flatStyle = mediaBlocks.reduce((s, m) => s.replace(m, ''), stripComments(inlineStyle));
const flatRules = blocks(flatStyle).map((b) => ({ selectors: b.selector.split(',').map((s) => s.replace(/\s+/g, ' ').trim()), body: b.body }));
function declaration(body, property) {
  const m = new RegExp('(?:^|[;\\s])' + property + '\\s*:\\s*([^;]+)').exec(body);
  return m ? m[1].trim() : null;
}
// The value a high-contrast rule gives `property` to `target` (a selector without the prefix).
function highValue(target, property) {
  const rule = flatRules.filter((r) => r.selectors.indexOf(HC + ' ' + target) !== -1 && declaration(r.body, property) !== null)[0];
  return rule ? declaration(rule.body, property) : null;
}
// The value a standard rule (no :root prefix) gives `property` to `target`.
function standardValue(target, property) {
  const rule = flatRules.filter((r) => r.selectors.indexOf(target) !== -1 && declaration(r.body, property) !== null)[0];
  return rule ? declaration(rule.body, property) : null;
}

test('high contrast: sections, notice, table cells, fields, and buttons get 2px borders; standard stays 1px', () => {
  for (const target of ['section', 'th', 'td', 'button', '.field input', '.field select']) {
    assert.strictEqual(highValue(target, 'border-width'), '2px', 'high contrast border on ' + target);
  }
  // Standard contrast is unchanged: the 1px borders that were there before.
  assert.match(standardValue('section', 'border'), /^1px solid var\(--border\)$/);
  assert.match(standardValue('td', 'border'), /^1px solid var\(--border\)$/);
  assert.match(standardValue('button', 'border'), /^1px solid var\(--fg\)$/);
  assert.match(standardValue('.field input', 'border'), /^1px solid var\(--field-border\)$/);
});

test('high contrast: warnings and errors keep a heavier border than sections (3px against 2px)', () => {
  assert.strictEqual(highValue('.warn', 'border-width'), '3px');
  assert.strictEqual(highValue('.error', 'border-width'), '3px');
  assert.match(standardValue('.warn', 'border'), /^2px solid var\(--warn-border\)$/);
  assert.match(standardValue('.error', 'border'), /^2px solid var\(--error-border\)$/);
});

test('high contrast: the notice, table headings, and unpressed buttons use the page background, not the gray panel fill', () => {
  for (const target of ['.notice', 'th', 'button:not([aria-pressed="true"])']) {
    assert.strictEqual(highValue(target, 'background'), 'var(--bg)', target);
  }
  // Standard contrast keeps the panel fill.
  assert.strictEqual(standardValue('.notice', 'background'), 'var(--panel)');
  assert.strictEqual(standardValue('th', 'background'), 'var(--panel)');
  assert.strictEqual(standardValue('button', 'background'), 'var(--panel)');
});

test('high contrast: a pressed button keeps its inverse fill (no high rule recolors it)', () => {
  const recolors = flatRules.filter((r) => r.selectors.some((s) => s.indexOf(HC) === 0 && /(^|\s)button$/.test(s)) &&
    declaration(r.body, 'background') !== null);
  assert.deepStrictEqual(recolors, [], 'a high-contrast rule sets the background of every button, pressed ones included');
});

test('high contrast: the focus ring is thicker than the standard 3px', () => {
  const width = highValue(':focus-visible', 'outline-width');
  assert.match(width || '', /^\d+px$/, 'no outline-width in high contrast');
  assert.ok(parseInt(width, 10) >= 4, 'focus ring is ' + width);
  assert.match(highValue(':focus-visible', 'outline-offset') || '', /^\d+px$/);
});

test('high contrast: every structure rule is under data-contrast and none names a theme', () => {
  const high = flatRules.filter((r) => r.selectors.some((s) => s.indexOf('data-contrast') !== -1));
  assert.ok(high.length >= 4, 'expected the high-contrast structure rules, found ' + high.length);
  for (const r of high) {
    for (const s of r.selectors) {
      assert.ok(s.indexOf(HC + ' ') === 0, 'selector does not start with ' + HC + ': ' + s);
      assert.ok(s.indexOf('data-theme') === -1, 'a theme in a high-contrast structure rule: ' + s);
    }
  }
});

test('high contrast: the pressed border in forced-colors mode stays double and 4px', () => {
  const forced = mediaBlocks.filter((m) => /forced-colors:\s*active/.test(m)).join('\n');
  assert.match(forced, /\[aria-pressed="true"\]\s*\{[^}]*border-style:\s*double;\s*border-width:\s*4px/);
  assert.match(forced, new RegExp(HC.replace(/[[\]"]/g, '\\$&') + '\\s*\\[aria-pressed="true"\\]\\s*\\{[^}]*border-width:\\s*4px'),
    'the 2px high-contrast button border would override the forced-colors border');
});

test('links are never turned off: no rule removes the underline', () => {
  const css = stripComments(inlineStyle) + stripComments(displayCss);
  assert.ok(!/text-decoration(-line)?\s*:\s*none/.test(css), 'a rule removes an underline');
});

test('the page declares a language and a title, and scales on small screens', () => {
  assert.match(html, /<html lang="en">/);
  assert.match(html, /<title>[^<]+<\/title>/);
  assert.match(html, /<meta name="viewport" content="width=device-width, initial-scale=1">/);
});

test('every id is unique', () => {
  const ids = (html.match(/\bid="([^"]+)"/g) || []).map((m) => m.slice(4, -1));
  assert.strictEqual(new Set(ids).size, ids.length, 'duplicate ids: ' +
    ids.filter((id, i) => ids.indexOf(id) !== i).join(', '));
});

test('every input and select has a visible label that points at it', () => {
  const controls = [];
  const re = /<(input|select)\b[^>]*\bid="([^"]+)"[^>]*>/g;
  let m;
  while ((m = re.exec(html)) !== null) {
    if (/type="hidden"/.test(m[0])) { continue; }
    controls.push(m[2]);
  }
  assert.ok(controls.length >= 15, 'expected the page fields, found ' + controls.length);
  for (const id of controls) {
    const label = new RegExp('<label\\b[^>]*\\bfor="' + id + '"[^>]*>([\\s\\S]*?)</label>').exec(html);
    assert.ok(label, 'no <label for="' + id + '">');
    assert.ok(label[1].replace(/<[^>]+>/g, '').trim().length > 0, 'empty label for ' + id);
  }
});

test('every aria-describedby points at an element that exists', () => {
  const ids = new Set((html.match(/\bid="([^"]+)"/g) || []).map((s) => s.slice(4, -1)));
  const re = /aria-describedby="([^"]+)"/g;
  let m;
  while ((m = re.exec(html)) !== null) {
    for (const target of m[1].split(/\s+/)) { assert.ok(ids.has(target), 'missing #' + target); }
  }
  // And the other way round: no hint or source line is left that no field points at.
  const pointedAt = new Set(Array.from(html.matchAll(/<(?:input|select)\b[^>]*aria-describedby="([^"]+)"/g))
    .flatMap((found) => found[1].split(/\s+/)));
  const lines = Array.from(ids).filter((id) => /-(hint|source)$/.test(id));
  assert.ok(lines.length >= 15, 'expected the hint and source lines, found ' + lines.length);
  for (const id of lines) { assert.ok(pointedAt.has(id), 'no field is described by #' + id); }
  // Every field with such a line points at it, the preset lists included.
  for (const [tag, id] of Array.from(html.matchAll(/<(?:input|select)\b[^>]*\bid="([^"]+)"[^>]*>/g), (f) => [f[0], f[1]])) {
    for (const suffix of ['-hint', '-source']) {
      const line = id.replace(/-preset$/, '') + suffix;
      if (ids.has(line)) { assert.match(tag, new RegExp('aria-describedby="[^"]*\\b' + line + '\\b'), id); }
    }
  }
});

test('every section is named by its heading', () => {
  const sections = Array.from(html.matchAll(/<section\b([^>]*)>([\s\S]*?)<\/section>/g));
  assert.strictEqual(sections.length, (html.match(/<section\b/g) || []).length, 'a section inside a section');
  assert.ok(sections.length >= 9, 'expected the page sections, found ' + sections.length);
  for (const [, attributes, body] of sections) {
    const named = /\saria-labelledby="([^"]+)"/.exec(attributes);
    assert.ok(named, 'a section with no name: <section' + attributes + '>');
    assert.match(body, new RegExp('<h2 id="' + named[1] + '"[^>]*>\\s*[^<\\s]'),
      'no heading with text #' + named[1] + ' inside its section');
  }
});

test('the display options are three labeled button groups with the allowed values', () => {
  const expected = { theme: ['system', 'light', 'dark'], contrast: ['standard', 'high'], font: ['standard', 'atkinson'] };
  const groups = html.match(/<div\b[^>]*role="group"[^>]*aria-label="[^"]+"[^>]*>/g) || [];
  assert.ok(groups.length >= 3, 'expected three labeled groups, found ' + groups.length);
  const buttons = html.match(/<button\b[^>]*data-display-option="[^"]*"[^>]*>/g) || [];
  assert.strictEqual(buttons.length, 7);
  const seen = {};
  for (const b of buttons) {
    assert.match(b, /type="button"/, 'a display button without type="button"');
    const option = /data-display-option="([^"]*)"/.exec(b)[1];
    const value = /data-value="([^"]*)"/.exec(b)[1];
    assert.ok(expected[option] && expected[option].indexOf(value) !== -1, 'bad option ' + option + '=' + value);
    seen[option] = (seen[option] || []).concat(value);
  }
  assert.deepStrictEqual(seen, expected);
  const text = html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
  assert.match(text, /Atkinson Hyperlegible Next/);
});

test('the page loads only its own stylesheet and scripts, from relative paths', () => {
  assert.deepStrictEqual(html.match(/<link\b[^>]*>/gi), ['<link rel="stylesheet" href="display.css">']);
  assert.ok(!/<img\b|<iframe\b|<object\b|<embed\b|<video\b|<audio\b/i.test(html));
  const scripts = html.match(/<script\b[^>]*>/g) || [];
  assert.deepStrictEqual(scripts, ['<script src="display.js">', '<script src="model.js">',
    '<script src="presets.js">', '<script src="ui.js">']);
  assert.ok(!/@import|url\(/i.test(html), 'no CSS imports or url() in the page');
});

test('display.css loads one font from a local relative path and nothing else from outside', () => {
  const css = stripComments(displayCss);
  assert.ok(!/@import|https?:|\/\//.test(css), 'an import or an absolute address in display.css');
  const urls = css.match(/url\(([^)]*)\)/g) || [];
  assert.strictEqual(urls.length, 1);
  const target = /url\(["']?([^"')]+)["']?\)/.exec(urls[0])[1];
  assert.ok(!/^[a-z]+:|^\//i.test(target), 'the font path must be relative: ' + target);
  assert.ok(fs.existsSync(path.join(WEB, decodeURIComponent(target))), 'the font file is missing: ' + target);
  assert.match(target, /%5Bwght%5D/, 'the brackets in the file name are percent-encoded');
});

test('the font and its license are the files NOTICE.txt describes, byte for byte', () => {
  const notice = fs.readFileSync(path.join(WEB, 'NOTICE.txt'), 'utf8');
  const files = { 'fonts/AtkinsonHyperlegibleNext[wght].woff2': 48188, 'fonts/OFL.txt': 4431 };
  for (const name of Object.keys(files)) {
    let bytes = fs.readFileSync(path.join(WEB, name));
    // A Windows checkout with core.autocrlf turns the license's line endings into CRLF; the
    // hash in NOTICE.txt is of the LF form, as the project publishes it. The font is binary.
    if (name.endsWith('.txt')) { bytes = Buffer.from(bytes.toString('latin1').replace(/\r\n/g, '\n'), 'latin1'); }
    assert.strictEqual(bytes.length, files[name], name + ' size');
    const sum = crypto.createHash('sha256').update(bytes).digest('hex');
    assert.ok(notice.indexOf(sum) !== -1, name + ' hash ' + sum + ' is not in NOTICE.txt');
  }
  assert.match(notice, /keeps its own license/);
});

const NET_AND_DYNAMIC = ['fetch(', 'XMLHttpRequest', 'sendBeacon', 'WebSocket', 'EventSource',
  'sessionStorage', 'indexedDB', 'document.cookie', 'innerHTML', 'outerHTML', 'insertAdjacentHTML',
  'document.write', 'eval(', 'new Function', 'importScripts', 'import(', 'navigator.'];

test('the page scripts use no network, storage, dynamic-code, or HTML-insertion API', () => {
  for (const file of ['model.js', 'presets.js', 'ui.js']) {
    const source = fs.readFileSync(path.join(WEB, file), 'utf8');
    for (const word of NET_AND_DYNAMIC.concat(['localStorage'])) {
      assert.ok(source.indexOf(word) === -1, file + ' uses ' + word);
    }
  }
});

test('display.js uses no network or dynamic-code API and stores only the key "display-options"', () => {
  const source = fs.readFileSync(path.join(WEB, 'display.js'), 'utf8');
  for (const word of NET_AND_DYNAMIC) {
    assert.ok(source.indexOf(word) === -1, 'display.js uses ' + word);
  }
  const keys = source.match(/var KEY = '([^']*)';/g) || [];
  assert.deepStrictEqual(keys, ["var KEY = 'display-options';"]);
  const uses = source.match(/localStorage[^;]*/g) || [];
  assert.strictEqual(uses.length, 2, 'expected one read and one write of localStorage');
  for (const use of uses) {
    assert.match(use, /^localStorage\.(getItem\(KEY\)|setItem\(KEY, JSON\.stringify\(chosen\)\))/, 'unexpected use: ' + use);
  }
});

test('the scripts are classic scripts, not ES modules', () => {
  for (const file of ['display.js', 'model.js', 'presets.js', 'ui.js']) {
    const source = fs.readFileSync(path.join(WEB, file), 'utf8');
    assert.ok(!/^\s*(import|export)\s/m.test(source), file + ' has an import or export statement');
  }
  assert.ok(!/type="module"/.test(html));
});

test('the page states the floor and lists every item Brief 04 section 8.4 names as excluded', () => {
  const text = html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
  assert.match(text, /every owned-hardware result is a floor/i);
  for (const item of ['host systems', 'networking', 'storage', 'redundancy', 'space', 'cooling capital',
    'bandwidth', 'license compliance', 'operating labor', 'safety maintenance']) {
    assert.ok(text.indexOf(item) !== -1, 'notice is missing: ' + item);
  }
  assert.match(text, /capability equivalence/i);
  assert.match(text, /not a recommendation/i);
});

test('the privacy line says the page stores only the display choices', () => {
  const text = html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
  assert.ok(text.indexOf('stores only your display choices (theme, contrast, font) in this browser. ' +
    'Nothing leaves the page.') !== -1, 'the privacy line is missing');
  assert.ok(!/stores nothing/i.test(text), 'the old "stores nothing" line is still there');
  assert.match(text, /makes no network request/i);
});

test('metered and committed rental are separate sections, never one table', () => {
  assert.match(html, /<section aria-labelledby="metered-title">/);
  assert.match(html, /<section aria-labelledby="committed-title">/);
  assert.ok(html.indexOf('id="m-results"') !== -1 && html.indexOf('id="c-results"') !== -1);
});
