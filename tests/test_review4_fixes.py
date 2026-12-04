"""Code review 4 of 2026-12-02, command-line findings 1 and 2."""

import contextlib
import datetime
import io
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from aicost.cli import main
from aicost.core import PriceTableError, parse_price_table, schema
from aicost.core.schema import validate_rows

D = Decimal
TODAY = "2026-10-31"
RATE_KEYS = ("input_per_mtok", "output_per_mtok", "input_per_mtok_above", "output_per_mtok_above")


def row(provider="p", model="m", effective="2026-01-01", rate="1"):
    return (
        "[[price]]\n"
        f'provider = "{provider}"\nmodel = "{model}"\neffective_from = {effective}\n'
        f"input_per_mtok = {rate}\noutput_per_mtok = {rate}\n"
        f'source_url = "https://example.com/p"\nas_of = {TODAY}\ntier = "A"\n'
    )


def schedule(prices, usage):
    with tempfile.TemporaryDirectory() as directory:
        price_path = Path(directory) / "p.toml"
        price_path.write_text("schema_version = 1\n" + prices, encoding="utf-8")
        usage_path = Path(directory) / "u.csv"
        usage_path.write_text(usage, encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["schedule", str(usage_path), "--prices", str(price_path), "--today", TODAY])
    return code, out.getvalue()


HEADING = "REQUESTS NOT MATCHED TO ONE MODEL IN THE TABLE"
HEADER = "model,input_tokens,output_tokens\n"


class ScheduleNamesWhatItCouldNotCheck(unittest.TestCase):
    def test_a_model_that_is_not_in_the_table_is_named(self):
        code, out = schedule(row(), HEADER + "m,1,1\nm-001,1,1\nm-001,1,1\n")
        self.assertEqual(code, 0)
        self.assertIn("Requests: 3 read, 2 not matched to one model in the table", out)
        self.assertIn(HEADING, out)
        self.assertIn("  m-001: 2 requests, no price row for this model (first at line 3)", out)
        self.assertIn("none: no row in the price table takes effect after today", out)

    def test_it_is_named_beside_a_scheduled_change(self):
        prices = row() + row(effective="2027-01-01", rate="2")
        _, out = schedule(prices, HEADER + "m,1,1\nM,1,1\n")
        self.assertIn("2027-01-01  p / m", out)
        self.assertIn("  M: 1 request, no price row for this model (first at line 3)", out)

    def test_another_provider_name_is_not_a_match(self):
        _, out = schedule(row(), "provider,model,input_tokens,output_tokens\nP,m,1,1\n")
        self.assertIn("  P / m: 1 request, no price row for this model (first at line 2)", out)

    def test_nothing_matched_does_not_read_as_no_change(self):
        _, out = schedule(row(), HEADER + "x,1,1\n")
        self.assertIn("none checked: no request in this export matches a model in the price table.", out)
        self.assertNotIn("takes effect after today", out)

    def test_a_model_under_two_providers_is_named_and_the_double_count_said(self):
        prices = "".join(row(provider=p) + row(provider=p, effective="2027-01-01", rate="2") for p in ("a", "b"))
        _, out = schedule(prices, HEADER + "m,1,1\n")
        self.assertIn("  m: 1 request, model appears under more than one provider", out)
        self.assertIn("is counted once in each change listed above for that model", out)

    def test_a_model_whose_rows_are_all_in_the_future_was_checked(self):
        _, out = schedule(row(effective="2027-01-01"), HEADER + "m,1,1\n")
        self.assertIn("Requests: 1 read, 0 not matched to one model in the table", out)
        self.assertNotIn(HEADING, out)


class LongRatesCostLittle(unittest.TestCase):
    def raw(self, **changes):
        raw = {
            "provider": "p", "model": "m", "effective_from": datetime.date(2026, 1, 1),
            "input_per_mtok": 1, "output_per_mtok": 1, "threshold_tokens": 10,
            "boundary": "under", "applies_to": "marginal", "input_per_mtok_above": 2,
            "output_per_mtok_above": 2, "source_url": "https://example.com/p",
            "as_of": datetime.date(2026, 10, 31), "tier": "A",
        }
        raw.update(changes)
        return raw

    def test_a_very_long_integer_rate_is_refused_without_converting_it(self):
        # A hexadecimal integer in a price file may be any length, and converting a long one to
        # Decimal takes time that grows with the square of its length (seconds at this size). The
        # test watches what is converted rather than timing it, so the speed of the machine
        # decides nothing (review 6: a time limit was too close to the unguarded time).
        huge = 1 << 1_000_000
        converted = []

        class Watched(Decimal):
            def __new__(cls, value="0"):
                converted.append(value)
                return Decimal(value)
        for value, message in ((huge, "must be at most 1,000,000"), (-huge, "must be finite and not negative")):
            with self.subTest(message=message):
                converted.clear()
                with mock.patch.object(schema, "Decimal", Watched), self.assertRaises(PriceTableError) as raised:
                    validate_rows([self.raw(**dict.fromkeys(RATE_KEYS, value))], datetime.date(2026, 10, 31))
                self.assertEqual(len(converted), len(RATE_KEYS))
                # 1,000,001 needs 20 bits.
                self.assertLessEqual(max(number.bit_length() for number in converted), 20)
                self.assertEqual(len(raised.exception.problems), 4)
                for problem in raised.exception.problems:
                    self.assertIn(message, problem)

    def test_the_bounds_for_integers_are_unchanged(self):
        today = datetime.date(2026, 10, 31)
        rows = validate_rows([self.raw(input_per_mtok=1_000_000, output_per_mtok=0)], today)
        self.assertEqual((rows[0].input_per_mtok, rows[0].output_per_mtok), (D(1_000_000), D(0)))
        for value in (1_000_001, -1):
            with self.subTest(value=value), self.assertRaises(PriceTableError):
                validate_rows([self.raw(input_per_mtok=value)], today)

    def test_trailing_zeros_are_not_kept(self):
        # Every priced request multiplies the stored digits, so a million zeros made pricing crawl.
        zeros = "0" * 100_000
        rows = parse_price_table(
            "schema_version = 1\n" + row().replace("input_per_mtok = 1\n", f"input_per_mtok = 1_00.{zeros}\n")
            .replace("output_per_mtok = 1\n", f"output_per_mtok = 2.5{zeros}\n"),
            datetime.date(2026, 10, 31),
        )
        self.assertEqual((rows[0].input_per_mtok, rows[0].output_per_mtok), (D(100), D("2.5")))
        self.assertLessEqual(len(rows[0].input_per_mtok.as_tuple().digits), 3)
        self.assertLessEqual(len(rows[0].output_per_mtok.as_tuple().digits), 3)


if __name__ == "__main__":
    unittest.main()
