# Changelog
All notable changes are listed here, newest first. Versions follow semantic versioning;
dates are YYYY-MM-DD. The layout follows the common "Keep a Changelog" convention.

## [Unreleased]
### Changed
- Calculator page (`web/`, not in a release): some messages were reworded, and counts of one
  read "1 day" and "1 year".
- Calculator page (`web/`, not in a release): the number fields and lists no longer ask a phone
  for a decimal keypad, which may not be able to type a point, a space, or an `e`. The
  accelerator count still asks for a number keypad.
- Calculator page (`web/`, not in a release): a preset's value in the sensitivity strip carries
  that preset's stale or tier C warning; the strip's note no longer calls a preset "current";
  where a cost is below the API price at every utilization, the page says so instead of printing
  `u < 0.001`.
- Calculator page (`web/`, not in a release): the number fields are text fields that accept plain
  decimal and exponent numbers, the same as the sensitivity boxes. A comma is refused with a
  reason. Panel errors and warnings are announced through one alert region, only when they change. A
  tier C preset carries a warning.

### Fixed
- Calculator page (`web/`, not in a release): the API price you enter was said back rounded (1.405
  as $1.41); it is now shown as entered.
- Calculator page (`web/`, not in a release): a page left open kept the day it was loaded, so a
  preset that turned stale afterwards was not flagged. It now follows the date, within about a
  minute when nothing is typed.
- Calculator page (`web/`, not in a release): choosing "Custom value" while a preset's number stayed
  in the field dropped the preset's stale or tier C warning; an error with the same words as one
  in another panel was not announced (announcements now name the panel); a preset list could
  select a preset for text such as `0x10` that the results refuse.
- Calculator page (`web/`, not in a release): an API price exactly equal to the cost at full use,
  or to the energy cost, could be judged unequal through rounding; a nonzero number too small to
  hold, such as `1e-400`, was read as 0 and is now refused.
- Calculator page (`web/`, not in a release): a ratio too small to show no longer blames a small
  API price; a failed owned break-even and a cut sensitivity list are announced; a typed `-0` is
  no longer shown as `-0`.
- Calculator page (`web/`, not in a release): after Back or reload, the results now match the
  restored fields (they used to treat them as empty); a comma typed in a number field is no
  longer dropped (`0,5` became 5); a result too large or too small for the page is refused instead of reading
  $0.0000 or 0.00 times; the stale warning is no longer rebuilt on every keystroke.
- Calculator page (`web/`, not in a release): a ratio under 0.01 is no longer shown as 0.00, a
  count between 0 and 1 reads "under 1", figures of a quadrillion or more (counts from a
  quintillion) are shown in exponent form, a needed utilization just above 1 no longer reads
  "u = 1.000, above 1", and a huge rental cost is no longer reported as an API price that is
  too small.
- Calculator page (`web/`, not in a release): a break-even utilization under 0.001 reads
  `u < 0.001` instead of `u = 0.000`; a dollar amount under $0.0001 is no longer shown as
  $0.0000; the sensitivity boxes accept only plain decimal and exponent numbers (`0x10` is no
  longer read as 16) and warn when a comma between digits with no space may be a decimal comma
  (`0,0917` reads as two values).
- Calculator page (`web/`): the display options now store only the choices the reader made. A
  reader whose system asks for more contrast who clicked Dark used to have high contrast saved
  too, and later changes to the system setting were ignored (`display.js` copied from the shared
  template, SHA-256 starting 5ac8d6ea0d9d).
- Calculator page (`web/`, not in a release): a comment in the `display.js` copy was corrected to
  say that only the choices the reader picked are stored. Its code is unchanged, and the file's
  hash no longer matches the one in the entry above.

## [0.1.3] - 2026-12-04
Upgrade from 0.1.0 to 0.1.2: with some damaged input files those versions give wrong totals
without any error (see Fixed).

### Changed
- `aicost schedule` prints how many requests were read and names those it cannot match to one
  model in the table, as `report` does. When the table holds no row for any request in the
  export, it says nothing was checked.
- A nonzero percentage that would read `0.0%` is printed with two significant digits.
- The package metadata names both licenses it ships, `Apache-2.0 AND CC-BY-4.0` (code, and the
  seed prices); it named Apache-2.0 only.
- A price table with more than 200 dots on one line is refused before it is parsed, as is one over
  2,000,000 bytes or with more than 50,000 dots in all: a file of many long dotted keys needed
  about 1,400 times its size in memory.
- A nonzero money amount under $0.0001 is printed with two significant digits (for example
  `$0.000012`, or `$1.0e-33` beyond 20 decimals), so only a true
  zero reads `$0.0000`. Amounts under $0.00005 used to print as `$0.0000`.
- The problems in a price table or usage file are listed up to 100, followed by one line such as
  `and 40 more problems not listed`. All of them used to be printed and held in memory. Exit
  codes are unchanged.
- Wording: `report` counts requests, and gives the share of spend, "in the upper band" rather
  than "above the threshold" (on an `under` row a request exactly at the threshold is in the
  upper band and not above it), and its lines for a `marginal` row say that the output of an
  upper-band request is priced at the upper rate too. The command-line help and the package
  description speak of the upper band too. Some other messages were reworded, and counts of
  one read "1 day".

### Fixed
- When the program reading the output stopped early (`aicost report big.csv | head -1`), or a disk
  filled, the command ended with a traceback and exit code 1. It now prints one line and exits
  with the new code 3.
- A command-line error repeated what was typed as it stood, control characters included, at any
  length. It is now escaped and cut.
- A TOML error could repeat a whole key from the price file, of any length. It now quotes at most
  80 characters and keeps the line and column.
- A large price table made the commands slow: matching took time that grew as rows times records.
- Seed data tests failed on a computer whose date was before the newest price check.
- `aicost schedule` left out models that are not in the price table without saying so, and could
  answer "none" for them.
- A price table with a very long hexadecimal, octal, or binary rate, or a rate written with a very
  large number of trailing zeros, made the command run for minutes.
- An unmatched quote that opened a CSV value silently took the following rows into that value,
  so they were left out of every total with exit code 0. Such a file is now refused, as is text
  after a closing quote. A quote inside a value that does not open with one is still read as
  text. The message for a refused file, and for a value over 131,072 characters, says what to
  look for.
- A JSON line that gave `model`, `input_tokens`, `output_tokens`, or `provider` twice kept the
  last value without notice. It is now a problem.
- A price row with only some of the band keys now reports the problems in the keys it has, and a
  row with other problems is still reported when it duplicates another row.
- A price file with a very long dotted key made the command stall for seconds to minutes.
- One test failed when the checkout folder's path was not ASCII.
- A `source_url` that cannot be parsed (for example `https://[::1`) ended every command in a
  traceback. So did a `threshold_tokens`, `provider`, or `model` written as an integer of
  thousands of digits, and a `provider` made of thousands of dotted keys. Each is now a reported
  problem. `threshold_tokens` may be at most 1,000,000,000,000,000.
- Money was calculated with 28 significant digits, so a rate with very many digits could be
  rounded without notice. It is now exact, and a rate may have at most 28 significant digits.
- A zero rate written as `-0.0` printed as `$-0.00`.
- A CSV header with a required column repeated tens of thousands of times took many seconds to
  refuse.
- A rate may be 0 or at least 0.000001 dollars per million tokens (it was any finite number
  from 0 to 1,000,000). A rate such as `1e-999999` used to pass validation and then made
  `schedule` fail with a traceback after printing about a megabyte, or made `report` print a
  rate of a million digits. The percent change in `schedule` and `reprice` now prints `n/a`
  if its arithmetic overflows.
- `schema_version` must be the whole number 1; `true`, `1.0`, and `1.00` used to be accepted.
- A repeated column or a column with a blank name in a CSV header no longer rejects the file
  unless the repeated column is `model`, `input_tokens`, `output_tokens`, or `provider`; other
  columns are ignored, as the README says.
- A problem in a CSV record that spans several lines (a quoted field with a line break) is
  reported at the line the record starts on, not the line it ends on.
- A price row whose `provider` or `model` has a space or other whitespace at the start or end
  is reported as a problem. Usage values are trimmed, so such a row never matched and every
  request for it was listed as unpriced with no hint why.

## [0.1.2] - 2026-12-01
### Changed
- A price row that a later row for the same provider and model has replaced by the date in use
  no longer raises a stale warning. In `reprice`, the row that prices the `--on` date still
  warns when it is stale.
- The closed `gpt-5.6-sol` row (effective 2026-10-31) now has a 30-day shelf life (14 days in
  0.1.0, 3650 days in 0.1.1). Its rates and its 2026-11-16 as-of date are unchanged.

## [0.1.1] - 2026-12-01
### Changed
- Seed prices re-read at the providers' pages on 2026-12-01. `gpt-5.6-sol` has a new row
  effective 2026-12-01: 5.00 / 30.00 US dollars per million tokens up to 272,000 input tokens,
  and 10.00 / 45.00 above. No other seeded rate, threshold, or band rule changed.
- The earlier `gpt-5.6-sol` promotional row keeps its 2026-11-16 as-of date, because the pages
  no longer show its price, and its shelf life is long enough that it raises no stale warning.

## [0.1.0] - 2026-11-16
### Added
- `aicost report`: spend by band, share of spend above each threshold, and the gap to
  headline-rate cost.
- `aicost schedule`: scheduled price changes that touch models in a usage export.
- `aicost reprice --on DATE`: the same usage priced under the rates in force on a given date.
- Usage reader for CSV and JSON Lines exports (`model`, `input_tokens`, `output_tokens`, and
  an optional `provider`).
- Price table format with a boundary rule (`at_or_below` or `under`), a per-row
  `applies_to` setting (`whole_request` or `marginal`), source URL, as-of date, tier, and
  shelf life, plus a validator that reports every problem in a file.
- Stale-data and tier C warnings.
- Seed prices for 19 models from three providers (Google, Anthropic, and OpenAI), each read
  from the provider's own page on 2026-11-16 (see the README for the list, and for the two
  Gemini Pro rows, tier B, whose whole-request rule comes from Google's Vertex AI page).
  `gemini-2.5-pro` carries dated steps to Gemini 3.8 Flash rates on 2026-12-01 and 2027-01-01
  (the second is inferred, tier B).
- Unpriced requests are listed once per provider, model, and reason, with a count and the first
  line number.
- A token count may be at most 1,000,000,000,000,000 and a rate at most 1,000,000 dollars per
  million tokens; larger values are reported as problems.
- A usage or price file that cannot be read (not valid UTF-8, or a number or nesting too large
  to read) is a reported problem with exit code 1, never a crash. A price table may start with a
  byte order mark.
- Text taken from files (file names, providers, and models) is printed with non-ASCII
  characters escaped.
- A hint when every problem in a price table is a row checked after the date in use, for
  example with an early `--today` or a wrong computer date.
- Command line only. No network calls.

Note, 2026-12-04: in 0.1.0 to 0.1.2 some bad input files gave wrong totals with no error. An
unmatched quote that opens a CSV value, even in a column the tool ignores, can leave requests
out of every total, and a JSON line that gives `model`, `input_tokens`, `output_tokens`, or
`provider` twice uses the last value. Some other bad files still ended in a traceback, and not
every problem in a file was reported. See 0.1.3, Fixed.
