"""Regression tests for code review 2 (2026-12-02), findings R2-A1-1 and R2-A1-2 and the other
spots of the same kinds found while fixing them. Each test class says what used to happen."""

import contextlib
import datetime
import io
import tempfile
import time
import unittest
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

from aicost.bandcost import UsageError, parse_usage_csv, price_request, spend_by_band
from aicost.cli import main
from aicost.core import PriceTableError, parse_price_table
from aicost.core.schema import validate_rows

TODAY = datetime.date(2026, 10, 31)

ROW = {
    "provider": '"p"',
    "model": '"m"',
    "effective_from": "2026-01-01",
    "input_per_mtok": "1",
    "output_per_mtok": "1",
    "source_url": '"https://example.com/p"',
    "as_of": "2026-10-31",
    "tier": '"A"',
}
HUGE_HEX = "0x" + "f" * 5000  # TOML reads it; Python refuses to print an integer this long


def table(extra="", **changes):
    """A one-row price table as TOML text. Values are TOML source; None leaves a key out."""
    row = dict(ROW, **changes)
    lines = "".join(f"{key} = {value}\n" for key, value in row.items() if value is not None)
    return "schema_version = 1\n[[price]]\n" + lines + extra


def banded(threshold="100", **changes):
    band = (
        f'threshold_tokens = {threshold}\nboundary = "under"\napplies_to = "marginal"\n'
        "input_per_mtok_above = 1\noutput_per_mtok_above = 1\n"
    )
    return table(band, **changes)


class Case(unittest.TestCase):
    def problems(self, text):
        with self.assertRaises(PriceTableError) as raised:
            parse_price_table(text, TODAY)
        return raised.exception.problems

    def refused_by_the_command(self, text, fragment):
        with tempfile.TemporaryDirectory() as directory:
            prices = Path(directory) / "p.toml"
            prices.write_text(text, encoding="utf-8")
            usage = Path(directory) / "u.csv"
            usage.write_text("model,input_tokens,output_tokens\nm,1000,1\n", encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(["report", str(usage), "--prices", str(prices), "--today", str(TODAY)])
        self.assertEqual((code, out.getvalue()), (1, ""))
        self.assertTrue(err.getvalue().startswith("error: cannot use "), err.getvalue())
        self.assertIn(fragment, err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())


class BadSourceUrl(Case):
    """R2-A1-1: urlsplit raised ValueError and the command ended in a traceback."""

    def test_a_url_urlsplit_cannot_read_is_a_problem_naming_the_row(self):
        for url in ("https://[::1", "https://::1]/p", "https://a\\uFF03@example.com"):
            with self.subTest(url=url):
                text = table(source_url=f'"{url}"')
                found = self.problems(text)
                self.assertEqual(found, ["row 1 (p/m): source_url is not a valid URL"])
                self.refused_by_the_command(text, "row 1 (p/m): source_url is not a valid URL")


class ValuesThatCannotBePrinted(Case):
    """Same kind as R2-A1-1: a value in the price table ended the command in a traceback."""

    def test_an_enormous_threshold(self):
        # Passed validation, then `f"{threshold:,}"` raised ValueError while printing the report.
        text = banded(threshold=HUGE_HEX)
        self.assertEqual(self.problems(text), ["row 1 (p/m): threshold_tokens must be at most 1,000,000,000,000,000"])
        self.refused_by_the_command(text, "threshold_tokens must be at most")

    def test_the_largest_threshold_is_accepted_and_one_more_is_not(self):
        parse_price_table(banded(threshold=str(10**15)), TODAY)
        self.assertEqual(len(self.problems(banded(threshold=str(10**15 + 1)))), 1)

    def test_a_provider_or_model_that_is_an_enormous_integer(self):
        for name in ("provider", "model"):
            with self.subTest(name=name):
                text = table(**{name: HUGE_HEX})
                self.assertTrue(any(f"{name} must be a non-empty string" in p for p in self.problems(text)))
                self.refused_by_the_command(text, f"{name} must be a non-empty string")

    def test_a_provider_that_is_a_very_deeply_nested_table(self):
        # Dotted keys nest tables without recursion in the TOML reader; printing one recursed. A
        # file can now nest only 200 deep (review 3), so the deeper case is built directly.
        text = table("provider" + ".a" * 200 + " = 1\n", provider=None)
        self.assertTrue(any("provider must be a non-empty string" in p for p in self.problems(text)))
        self.refused_by_the_command(text, "row 1 (<dict>/m): provider must be a non-empty string")
        nested = {}
        for _ in range(100_000):
            nested = {"a": nested}
        with self.assertRaises(PriceTableError) as raised:
            validate_rows([{"provider": nested, "model": "m"}], TODAY)
        self.assertIn("row 1 (<dict>/m): provider must be a non-empty string", raised.exception.problems)


class ExactMoney(Case):
    """R2-A1-2: Decimal's default 28 digits rounded products and sums silently."""

    LONG = "123456.7890123456789012345678"  # 28 significant digits

    def test_one_request_is_priced_exactly(self):
        (row,) = parse_price_table(table(input_per_mtok=self.LONG, output_per_mtok="0"), TODAY)
        cost = price_request(row, 999_999_999_999_999, 0)
        exact = Fraction(999_999_999_999_999) * Fraction(self.LONG) / 1_000_000
        self.assertEqual(Fraction(cost.total), exact)
        self.assertEqual(Fraction(cost.headline_cost), exact)

    def test_totals_across_rows_and_the_gap_are_exact(self):
        tiny = "0.000001234567890123456789012345678"
        text = banded(threshold="1", input_per_mtok="1000000", output_per_mtok="0") + (
            "[[price]]\n" + "".join(
                f"{k} = {v}\n"
                for k, v in dict(ROW, model='"n"', input_per_mtok=tiny, output_per_mtok="0").items()
            )
        )
        rows = parse_price_table(text, TODAY)
        usage = f"model,input_tokens,output_tokens\nm,{10**15},0\nm,1,0\nn,7,0\n"
        report = spend_by_band(parse_usage_csv(usage), rows, TODAY)
        # m: marginal "under" threshold 1, so every token from the first is upper, at $1 per 1M:
        # (10^15 + 1) / 10^6 banded, and (10^15 + 1) at $1,000,000 per 1M headline.
        banded_exact = Fraction(10**15 + 1, 10**6) + 7 * Fraction(tiny) / 10**6
        headline_exact = Fraction(10**15 + 1) + 7 * Fraction(tiny) / 10**6
        self.assertEqual(Fraction(report.banded_cost), banded_exact)
        self.assertEqual(Fraction(report.headline_cost), headline_exact)
        self.assertEqual(Fraction(report.gap), banded_exact - headline_exact)
        for group in report.groups:
            self.assertEqual(Fraction(group.gap), Fraction(group.banded_cost) - Fraction(group.headline_cost))

    def test_more_than_28_significant_digits_is_refused(self):
        too_long = "1." + "0" * 27 + "1"  # 29 significant digits
        for name in ("input_per_mtok", "output_per_mtok"):
            with self.subTest(name=name):
                self.assertEqual(
                    self.problems(table(**{name: too_long})),
                    [f"row 1 (p/m): {name} must have at most 28 significant digits"],
                )
        for name in ("input_per_mtok_above", "output_per_mtok_above"):
            with self.subTest(name=name):
                text = banded().replace(f"{name} = 1\n", f"{name} = {too_long}\n")
                self.assertEqual(self.problems(text), [f"row 1 (p/m): {name} must have at most 28 significant digits"])

    def test_trailing_zeros_are_not_significant_digits(self):
        (row,) = parse_price_table(table(input_per_mtok="1.5" + "0" * 60), TODAY)
        self.assertEqual(row.input_per_mtok, Decimal("1.5"))

    def test_a_zero_rate_has_no_sign_and_no_exponent(self):
        # -0.0 used to print as "$-0.00".
        for zero in ("-0.0", "0e999999999999", "0e-999999999999"):
            with self.subTest(zero=zero):
                (row,) = parse_price_table(table(input_per_mtok=zero), TODAY)
                self.assertEqual(str(row.input_per_mtok), "0")


class RepeatedColumnsAreCountedOnce(unittest.TestCase):
    """The duplicate-column check counted the whole header once for every repeated name."""

    def test_a_header_with_tens_of_thousands_of_repeats_is_refused_quickly(self):
        text = "model,input_tokens,output_tokens" + ",model" * 30_000 + "\nm,1,1\n"
        started = time.perf_counter()
        with self.assertRaises(UsageError) as raised:
            parse_usage_csv(text)
        self.assertLess(time.perf_counter() - started, 2.0)
        self.assertEqual(raised.exception.problems, ["header: duplicate column 'model'"])


if __name__ == "__main__":
    unittest.main()
