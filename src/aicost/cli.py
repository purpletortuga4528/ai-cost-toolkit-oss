"""Command line: report, schedule, and reprice.

All three read a price table (TOML) and a usage export (CSV or JSON Lines). Output is plain
ASCII text on standard output: any character in a file name, provider, model, or other text
read from a file that is not printable ASCII is shown as a backslash escape. Problems with
the input files go to standard error and exit code 1: the first 100, then how many more there
are. A command-line mistake is exit code 2, and output that cannot be written (a pipe closed by
its reader, a full disk) is exit code 3. Money is rounded for display only (four decimals, or two significant digits for a nonzero
amount under $0.0001); percentages show one decimal, or two significant digits for a nonzero one
that would read 0.0. Money arithmetic is exact.
"""

from __future__ import annotations

import argparse
import datetime
import os
import sys
from decimal import Decimal
from importlib.resources import files
from pathlib import Path

from aicost.bandcost import (
    BandSpend,
    SpendReport,
    Unpriced,
    UsageError,
    UsageRecord,
    load_usage,
    spend_by_band,
)
from aicost.bandcost.lookup import AMBIGUOUS, UNPRICED, Selector
from aicost.core import (
    PriceRow,
    PriceTableError,
    PriceWarning,
    load_price_table,
    parse_price_table,
    rows_not_replaced,
    safe_text,
    stale_warnings,
    tier_warnings,
)
from aicost.core.money import money_context
from aicost.core.text import ECHO_LIMIT

BUNDLED_PRICES_NAME = "bundled seed prices (aicost/data/prices.toml)"
EXIT_INPUT_ERROR = 1
EXIT_OUTPUT_ERROR = 3  # 2 is argparse's, for a command-line mistake
# How much of an argument parser's message is shown: it may repeat any number of arguments.
_MESSAGE_LIMIT = 200

NOTE = (
    "Spend is estimated from the token counts in the export at the rates in the price table. "
    "It does not include cache pricing, batch discounts, or anything else the table does not hold."
)


# ---------------------------------------------------------------- formatting


# Under this size a nonzero amount keeps two significant digits instead of four decimals, so that
# it never prints as $0.0000. The calculator page (web/ui.js, `dollars`) does the same.
_TINY_AMOUNT = Decimal("0.0001")
_MAX_DECIMALS = 20  # beyond this, exponent form (such as 1.0e-33), as on the page


def _two_figures(value: Decimal) -> str:
    """A nonzero value with two significant digits."""
    places = 1 - value.adjusted()  # adjusted() is the exponent of the first significant digit
    return f"{value:.{places}f}" if places <= _MAX_DECIMALS else f"{value:.1e}"


def _digits(value: Decimal) -> str:
    if value == 0 or abs(value) >= _TINY_AMOUNT:
        return f"{value:,.4f}"
    return _two_figures(value)


def _percent_digits(percent: Decimal) -> str:
    text = f"{percent:.1f}"
    return _two_figures(percent) if percent and text.lstrip("-") == "0.0" else text


def _money(value: Decimal) -> str:
    return f"${_digits(value)}"


def _signed_money(value: Decimal) -> str:
    return f"{'+' if value >= 0 else '-'}${_digits(abs(value))}"


def _percent(fraction: Decimal) -> str:
    return f"{_percent_digits(fraction * 100)}%"


def _signed_percent(fraction: Decimal) -> str:
    return f"{'+' if fraction >= 0 else '-'}{_percent_digits(abs(fraction) * 100)}%"


def _rate(value: Decimal) -> str:
    whole, _, fraction = f"{value.normalize():f}".partition(".")
    return f"{whole}.{fraction.ljust(2, '0')}"


def _boundary_text(row: PriceRow) -> str:
    if row.boundary == "at_or_below":
        return "a request at exactly the threshold stays in the lower band"
    return "a request at exactly the threshold is in the upper band"


def _applies_text(row: PriceRow) -> str:
    if row.applies_to == "whole_request":
        return "the upper band prices the whole request"
    return (
        "the upper band prices only the input tokens past the lower band, and the request's output, "
        "at the upper rates"
    )


def _rates_text(row: PriceRow) -> str:
    if row.threshold_tokens is None:
        return f"input ${_rate(row.input_per_mtok)}, output ${_rate(row.output_per_mtok)}"
    return (
        f"input ${_rate(row.input_per_mtok)} / ${_rate(row.input_per_mtok_above)}, "
        f"output ${_rate(row.output_per_mtok)} / ${_rate(row.output_per_mtok_above)}"
        " (lower / upper band)"
    )


def _label(row: PriceRow) -> str:
    return f"{safe_text(row.provider)} / {safe_text(row.model)}"


def _plural(count: int, word: str) -> str:
    return f"{count:,} {word}{'' if count == 1 else 's'}"


# ---------------------------------------------------------------- matching


# A record touches a row by the same rule as price selection: the exact model, and the provider
# when the record names one. Both functions read the records once, however many rows there are.


def _relevant_rows(rows: tuple[PriceRow, ...], records: tuple[UsageRecord, ...]) -> tuple[PriceRow, ...]:
    """The rows that some record touches, in table order."""
    touched = {(record.provider, record.model) for record in records}
    return tuple(row for row in rows if (row.provider, row.model) in touched or (None, row.model) in touched)


def _usage_totals(records: tuple[UsageRecord, ...]) -> dict[tuple[str | None, str], list[int]]:
    """Requests, input tokens, and output tokens for each (provider or None, model)."""
    totals: dict[tuple[str | None, str], list[int]] = {}
    for record in records:
        total = totals.setdefault((record.provider, record.model), [0, 0, 0])
        total[0] += 1
        total[1] += record.input_tokens
        total[2] += record.output_tokens
    return totals


# ---------------------------------------------------------------- shared sections


def _print_warnings(
    rows: tuple[PriceRow, ...],
    records: tuple[UsageRecord, ...],
    today: datetime.date,
    priced_on: datetime.date | None = None,
) -> None:
    """Stale-data and tier C warnings for the price rows that touch a model in the export.

    A row replaced by `today` raises no stale warning unless it is in force on `priced_on`,
    the second date a command prices on. Tier C warnings cover every such row.
    """
    relevant = _relevant_rows(rows, records)
    current = rows_not_replaced(relevant, today, priced_on)
    warnings: list[PriceWarning] = stale_warnings(current, today) + tier_warnings(relevant)
    warnings.sort(key=lambda w: (w.provider, w.model, w.effective_from, w.kind))
    print()
    print("WARNINGS")
    if not warnings:
        print("  none")
    for warning in warnings:
        print(
            f"  - {safe_text(warning.provider)} / {safe_text(warning.model)} "
            f"(row effective {warning.effective_from}) [{warning.kind}] {safe_text(warning.message)}"
        )


def _print_unpriced(report: SpendReport, heading: str) -> None:
    if not report.unpriced:
        return
    groups: dict[tuple[str, str, str], list[int]] = {}
    for item in report.unpriced:
        key = (item.record.provider or "", item.record.model, item.reason)
        groups.setdefault(key, []).append(item.record.line)
    print()
    print(heading)
    for (provider, model, reason), lines in sorted(groups.items(), key=lambda g: (-len(g[1]), g[0])):
        who = f"{safe_text(provider)} / " if provider else ""
        print(
            f"  {who}{safe_text(model)}: {_plural(len(lines), 'request')}, {safe_text(reason)} "
            f"(first at line {min(lines)})"
        )


def _sorted_groups(report: SpendReport) -> list[BandSpend]:
    return sorted(report.groups, key=lambda g: (g.row.provider, g.row.model, g.row.effective_from))


# ---------------------------------------------------------------- report


def _print_group(group: BandSpend) -> None:
    row = group.row
    print()
    print(f"{_label(row)}  (price row effective {row.effective_from}, tier {row.tier})")
    if row.threshold_tokens is None:
        print("  band: single band, no threshold")
    else:
        print(
            f"  band: threshold {row.threshold_tokens:,} input tokens; {_boundary_text(row)}; "
            f"{_applies_text(row)}"
        )
    print(f"  rates, $ per 1M tokens: {_rates_text(row)}")
    if row.threshold_tokens is None:
        print(f"  requests: {group.requests:,}")
    else:
        print(f"  requests: {group.requests:,}, of which {group.requests_upper:,} in the upper band")
    print(f"  tokens: {group.input_tokens:,} input, {group.output_tokens:,} output")
    print(f"  cost with bands:       {_money(group.banded_cost)}")
    print(f"  cost at headline rate: {_money(group.headline_cost)}")
    print(f"  gap:                   {_money(group.gap)}")
    share = group.share_above
    if row.threshold_tokens is None:
        print("  share of spend in the upper band: n/a (single band)")
    elif share is None:
        print("  share of spend in the upper band: n/a (no spend)")
    else:
        print(f"  share of spend in the upper band: {_percent(share)}")
    if row.applies_to == "marginal":
        print(
            f"  input tokens priced at the upper rate: {group.upper_input_tokens:,}; "
            f"cost at upper-band rates (those tokens plus the output of upper-band requests): {_money(group.upper_rate_cost)}"
        )


def cmd_report(args: argparse.Namespace, rows: tuple[PriceRow, ...], records: tuple[UsageRecord, ...]) -> int:
    report = spend_by_band(records, rows, args.today)
    priced = len(records) - len(report.unpriced)
    print(f"REPORT: {safe_text(args.usage)}")
    print(f"Prices: {safe_text(args.prices_name)}, in force on {args.today}")
    print(f"Requests: {len(records):,} read, {priced:,} priced, {len(report.unpriced):,} unpriced")
    _print_warnings(rows, records, args.today)
    print()
    print("SPEND BY BAND")
    for group in _sorted_groups(report):
        _print_group(group)
    print()
    print("TOTAL (priced requests only)")
    print(f"  cost with bands:       {_money(report.banded_cost)}")
    print(f"  cost at headline rate: {_money(report.headline_cost)}")
    print(f"  gap:                   {_money(report.gap)}")
    print("  The headline rate prices every request at its lower band's rates.")
    _print_unpriced(report, "UNPRICED REQUESTS (not in any total)")
    print()
    print(f"Note: {NOTE}")
    return 0


# ---------------------------------------------------------------- schedule


def _previous_rows(rows: tuple[PriceRow, ...]) -> dict[tuple[str, str, datetime.date], PriceRow]:
    """For each row that replaces one, keyed by (provider, model, effective_from): the row of the
    same provider and model with the next earlier date."""
    latest: dict[tuple[str, str], PriceRow] = {}
    previous = {}
    for row in sorted(rows, key=lambda row: row.effective_from):
        key = (row.provider, row.model)
        if key in latest:
            previous[(*key, row.effective_from)] = latest[key]
        latest[key] = row
    return previous


def _percent_change(old: Decimal, new: Decimal) -> str:
    """The signed percent change from a non-zero `old`, or "n/a" when the arithmetic overflows."""
    try:
        return _signed_percent((new - old) / old)
    except ArithmeticError:
        return "n/a"


def _change(old: Decimal, new: Decimal) -> str:
    if old == 0:
        return "n/a" if new == 0 else "new non-zero rate"
    return _percent_change(old, new)


def _not_matched(
    rows: tuple[PriceRow, ...], records: tuple[UsageRecord, ...], today: datetime.date
) -> SpendReport:
    """The records that do not match one model in the table, on any date: `schedule` has to name
    them, or its answer reads as covering them."""
    report = SpendReport(pricing_date=today)
    select = Selector(rows, today)
    for record in records:
        reason = select(record).reason
        if reason in (UNPRICED, AMBIGUOUS):
            report.unpriced.append(Unpriced(record=record, reason=reason))
    return report


def cmd_schedule(args: argparse.Namespace, rows: tuple[PriceRow, ...], records: tuple[UsageRecord, ...]) -> int:
    not_matched = _not_matched(rows, records, args.today)
    scheduled = sorted(
        (row for row in _relevant_rows(rows, records) if row.effective_from > args.today),
        key=lambda row: (row.effective_from, row.provider, row.model),
    )
    print(f"SCHEDULE: {safe_text(args.usage)}")
    print(f"Prices: {safe_text(args.prices_name)}; today is {args.today}")
    print(f"Requests: {len(records):,} read, {len(not_matched.unpriced):,} not matched to one model in the table")
    _print_warnings(rows, records, args.today)
    print()
    print("SCHEDULED PRICE CHANGES TOUCHING MODELS IN THIS EXPORT")
    unknown = sum(item.reason == UNPRICED for item in not_matched.unpriced)
    if not scheduled:
        if unknown == len(records):
            print("  none checked: no request in this export matches a model in the price table.")
        else:
            which = "the models it could check" if not_matched.unpriced else "these models"
            print(f"  none: no row in the price table takes effect after today for {which}.")
            print("  This lists only changes recorded in the table; it does not look anything up.")
    previous = _previous_rows(rows)
    totals = _usage_totals(records)
    for row in scheduled:
        days = (row.effective_from - args.today).days
        print()
        print(f"{row.effective_from}  {_label(row)}  (in {_plural(days, 'day')})")
        before = previous.get((row.provider, row.model, row.effective_from))
        if before is None:
            print("  before: no earlier price row for this model in the table")
        else:
            print(f"  before (row effective {before.effective_from}): {_rates_text(before)}")
        print(f"  after:  {_rates_text(row)}")
        if before is not None:
            print(
                f"  change in lower-band rates: input {_change(before.input_per_mtok, row.input_per_mtok)}, "
                f"output {_change(before.output_per_mtok, row.output_per_mtok)}"
            )
            if (before.threshold_tokens, before.boundary, before.applies_to) != (
                row.threshold_tokens,
                row.boundary,
                row.applies_to,
            ):
                print("  the band rule itself changes; compare the two rows in the price table")
        unnamed = totals.get((None, row.model), [0, 0, 0])
        named = totals.get((row.provider, row.model), [0, 0, 0])
        requests, input_tokens, output_tokens = (a + b for a, b in zip(unnamed, named))
        print(
            f"  your usage for this model: {_plural(requests, 'request')}, "
            f"{input_tokens:,} input tokens, {output_tokens:,} output tokens"
        )
        print(f"  source: {safe_text(row.source_url)} (checked {row.as_of}, tier {row.tier})")
    _print_unpriced(not_matched, "REQUESTS NOT MATCHED TO ONE MODEL IN THE TABLE")
    if scheduled and any(item.reason == AMBIGUOUS for item in not_matched.unpriced):
        print(
            "  A request that names no provider, for a model under several providers, is counted once "
            "in each change listed above for that model."
        )
    print()
    print("Use 'reprice --on DATE' to see what your usage would cost on a given date.")
    return 0


# ---------------------------------------------------------------- reprice


def _totals_by_model(report: SpendReport) -> dict[tuple[str, str], Decimal]:
    totals: dict[tuple[str, str], Decimal] = {}
    for group in report.groups:
        key = (group.row.provider, group.row.model)
        totals[key] = totals.get(key, Decimal(0)) + group.banded_cost
    return totals


def _change_text(now: Decimal, then: Decimal) -> str:
    text = _signed_money(then - now)
    if now != 0:
        text += f" ({_percent_change(now, then)})"
    return text


def cmd_reprice(args: argparse.Namespace, rows: tuple[PriceRow, ...], records: tuple[UsageRecord, ...]) -> int:
    now_report = spend_by_band(records, rows, args.today)
    then_report = spend_by_band(records, rows, args.on)
    now_totals = _totals_by_model(now_report)
    then_totals = _totals_by_model(then_report)

    print(f"REPRICE: {safe_text(args.usage)}")
    print(f"Prices: {safe_text(args.prices_name)}")
    print(f"Same usage priced at the rates in force on {args.today} (now) and on {args.on} (then)")
    _print_warnings(rows, records, args.today, priced_on=args.on)
    print()
    print("COST BY MODEL, with bands")
    for key in sorted(set(now_totals) | set(then_totals)):
        now = now_totals.get(key)
        then = then_totals.get(key)
        who = f"{safe_text(key[0])} / {safe_text(key[1])}"
        if now is None or then is None:
            side = "now" if now is None else "then"
            print(f"  {who}: not priced {side}; no comparison")
        else:
            print(f"  {who}: now {_money(now)}, then {_money(then)}, change {_change_text(now, then)}")
    print()
    print("TOTAL (priced requests only)")
    print(f"  now:    {_money(now_report.banded_cost)}")
    print(f"  then:   {_money(then_report.banded_cost)}")
    print(f"  change: {_change_text(now_report.banded_cost, then_report.banded_cost)}")
    now_lines = {item.record.line for item in now_report.unpriced}
    then_lines = {item.record.line for item in then_report.unpriced}
    if now_lines != then_lines:
        print("  WARNING: some requests are priced on only one of the two dates, so these totals")
        print("  do not cover the same requests.")
    _print_unpriced(now_report, f"UNPRICED ON {args.today} (now)")
    _print_unpriced(then_report, f"UNPRICED ON {args.on} (then)")
    print()
    print(f"Note: {NOTE}")
    return 0


# ---------------------------------------------------------------- entry point


def _date(text: str) -> datetime.date:
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        shown = text if len(text) <= ECHO_LIMIT else text[:ECHO_LIMIT] + "..."
        raise argparse.ArgumentTypeError(f"not a valid date: {shown!r} (expected YYYY-MM-DD)") from None


class _Parser(argparse.ArgumentParser):
    """argparse repeats what was typed in its messages. A file name picked up by a wildcard may
    hold anything, so the message is escaped and cut like other text that is printed. The command
    parsers are made of this class too."""

    def error(self, message: str):
        super().error(safe_text(message, _MESSAGE_LIMIT))


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="aicost",
        description=(
            "Check what share of your AI API spend is in a long-context upper price band, "
            "which of your models have a scheduled price change, and what your usage would "
            "cost on a future date."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    def common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("usage", type=Path, help="usage export: .csv or .jsonl (model, input_tokens, output_tokens)")
        sub.add_argument(
            "--prices",
            type=Path,
            default=None,
            help="price table (TOML); default: the seed prices bundled with aicost",
        )
        sub.add_argument(
            "--format",
            choices=("csv", "jsonl"),
            default=None,
            help="usage file format; default: decided by the file suffix",
        )
        sub.add_argument(
            "--today",
            type=_date,
            default=None,
            metavar="YYYY-MM-DD",
            help="treat this as today's date (default: the system date)",
        )

    report = commands.add_parser("report", help="spend by band, share in each upper band, gap to headline cost")
    common(report)
    report.set_defaults(func=cmd_report)

    schedule = commands.add_parser("schedule", help="scheduled price changes that touch models in the export")
    common(schedule)
    schedule.set_defaults(func=cmd_schedule)

    reprice = commands.add_parser("reprice", help="what the same usage costs on a future date")
    common(reprice)
    reprice.add_argument("--on", type=_date, required=True, metavar="YYYY-MM-DD", help="date to price the usage on")
    reprice.set_defaults(func=cmd_reprice)
    return parser


def _load_prices(args: argparse.Namespace) -> tuple[PriceRow, ...]:
    if args.prices is not None:
        return load_price_table(args.prices, args.today)
    text = files("aicost").joinpath("data").joinpath("prices.toml").read_text(encoding="utf-8")
    return parse_price_table(text, args.today)


def main(argv: list[str] | None = None) -> int:
    try:
        try:
            return _run(argv)
        finally:
            # A failure to write must surface here, not when Python closes the stream on exit.
            # This also covers --help, which leaves through SystemExit.
            if sys.stdout is not None:  # there is none under pythonw
                sys.stdout.flush()
    except OSError as error:  # reading is handled where it happens, so this is writing
        return _output_error(error)


def _discard(stream) -> None:
    """Send what is still buffered in `stream` nowhere, or Python tries to write it again on exit,
    complains, and changes the exit code (the pattern in the signal module's note on SIGPIPE)."""
    try:
        os.dup2(os.open(os.devnull, os.O_WRONLY), stream.fileno())
    except (AttributeError, OSError, ValueError):  # no stream, or one with no file descriptor
        pass


def _output_error(error: OSError) -> int:
    _discard(sys.stdout)
    try:
        print(f"error: the output could not be written: {safe_text(error.strerror or error)}", file=sys.stderr)
    except OSError:  # standard error goes to the same place
        _discard(sys.stderr)
    return EXIT_OUTPUT_ERROR


def _run(argv: list[str] | None) -> int:
    args = build_parser().parse_args(argv)
    args.today = args.today or datetime.date.today()
    args.prices_name = str(args.prices) if args.prices is not None else BUNDLED_PRICES_NAME
    try:
        rows = _load_prices(args)
    except PriceTableError as error:
        return _input_error(args.prices_name, error.problems, _future_hint(error, args.today))
    except OSError as error:
        return _input_error(args.prices_name, [error.strerror or str(error)])
    try:
        records = load_usage(args.usage, args.format)
    except UsageError as error:
        return _input_error(args.usage, error.problems)
    except OSError as error:
        return _input_error(args.usage, [error.strerror or str(error)])
    with money_context():  # the commands add and subtract money too
        return args.func(args, rows, records)


def _future_hint(error: PriceTableError, today: datetime.date) -> list[str]:
    """Explain the one cause a user can fix at once: every problem is a price checked after the date
    in use."""
    if not error.problems or not error.only_future_dates:
        return []
    return [
        f"hint: every problem above is a price checked after {today}, the date in use.",
        "If you passed --today, use a later date; if not, check this computer's date.",
    ]


def _input_error(path: str | Path, problems: list[str], hint: list[str] | None = None) -> int:
    print(f"error: cannot use {safe_text(path)}:", file=sys.stderr)
    for problem in problems:
        print(f"  {safe_text(problem)}", file=sys.stderr)
    for line in hint or []:
        print(f"  {line}", file=sys.stderr)
    return EXIT_INPUT_ERROR


if __name__ == "__main__":
    sys.exit(main())
