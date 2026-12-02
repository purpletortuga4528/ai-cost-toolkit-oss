# Changelog
All notable changes are listed here, newest first. Versions follow semantic versioning;
dates are YYYY-MM-DD. The layout follows the common "Keep a Changelog" convention.

## [Unreleased]
### Fixed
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
- Calculator page (`web/`, not in a release): a break-even utilization under 0.001 reads
  `u < 0.001` instead of `u = 0.000`; a dollar amount under $0.0001 is no longer shown as
  $0.0000; the sensitivity boxes accept only plain decimal and exponent numbers (`0x10` is no
  longer read as 16) and warn when a comma between digits with no space may be a decimal comma
  (`0,0917` reads as two values).
- Calculator page (`web/`): the display options now store only the choices the reader made. A
  reader whose system asks for more contrast who clicked Dark used to have high contrast saved
  too, and later changes to the system setting were ignored (`display.js` copied from the shared
  template, SHA-256 starting 5ac8d6ea0d9d).

### Changed
- A price row that a later row for the same provider and model has replaced by the date in use
  no longer raises a stale warning. In `reprice`, the row that prices the `--on` date still
  warns when it is stale.
- The closed `gpt-5.6-sol` row (effective 2026-10-31) has a 30-day shelf life again instead of
  3650 days. Its rates and its 2026-11-16 as-of date are unchanged.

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
