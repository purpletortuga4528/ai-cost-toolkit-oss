"""Two command-line behaviors changed on the owner's word (2026-12-02): a nonzero money amount
never prints as $0.0000, and a list of input-file problems stops at 100 entries."""

import contextlib
import datetime
import io
import re
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from aicost.bandcost import UsageError, parse_usage_csv, parse_usage_jsonl
from aicost.cli import _money, _signed_money, main
from aicost.core import PriceTableError, parse_price_table

D = Decimal
TODAY = "2026-10-31"
ZERO_MONEY = re.compile(r"\$0\.0000(?![0-9])")

HEADER = "model,input_tokens,output_tokens\n"


def row(model="m", effective="2026-01-01", rate="1", extra="", as_of=TODAY):
    return (
        "[[price]]\n"
        f'provider = "p"\nmodel = "{model}"\neffective_from = {effective}\n'
        f"input_per_mtok = {rate}\noutput_per_mtok = {rate}\n"
        f'source_url = "https://example.com/p"\nas_of = {as_of}\ntier = "A"\n{extra}'
    )


def table(*rows):
    return "schema_version = 1\n" + "".join(rows or (row(),))


def marginal(upper):
    return (
        'threshold_tokens = 1\nboundary = "at_or_below"\napplies_to = "marginal"\n'
        f"input_per_mtok_above = {upper}\noutput_per_mtok_above = {upper}\n"
    )


def run(command, prices, usage, *more):
    with tempfile.TemporaryDirectory() as directory:
        price_path = Path(directory) / "p.toml"
        price_path.write_text(prices, encoding="utf-8")
        usage_path = Path(directory) / "u.csv"
        usage_path.write_text(usage, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([command, str(usage_path), "--prices", str(price_path), "--today", TODAY, *more])
    return code, out.getvalue(), err.getvalue()


class TinyAmounts(unittest.TestCase):
    def test_a_nonzero_amount_under_a_hundredth_of_a_cent_has_two_significant_digits(self):
        for value, text in (
            ("0.000001", "$0.0000010"),
            ("0.000012345", "$0.000012"),
            ("0.00005", "$0.000050"),
            ("0.00006", "$0.000060"),
            ("0.0000999999", "$0.000100"),
            ("1e-12", "$0.0000000000010"),
            ("1e-19", "$0.00000000000000000010"),
            ("1e-33", "$1.0e-33"),
            ("-0.00001", "$-0.000010"),
        ):
            with self.subTest(value=value):
                self.assertEqual(_money(D(value)), text)

    def test_other_amounts_print_as_before(self):
        for value, text in (("0", "$0.0000"), ("0.0001", "$0.0001"), ("0.12345", "$0.1234"),
                            ("1234.5", "$1,234.5000"), ("-5", "$-5.0000")):
            with self.subTest(value=value):
                self.assertEqual(_money(D(value)), text)

    def test_a_signed_change(self):
        for value, text in (("0", "+$0.0000"), ("0.00001", "+$0.000010"), ("-0.00001", "-$0.000010"),
                            ("-1e-33", "-$1.0e-33"), ("2", "+$2.0000")):
            with self.subTest(value=value):
                self.assertEqual(_signed_money(D(value)), text)

    def test_every_money_line_of_report(self):
        # 2 tokens in under a marginal band: 1 at $1 and 1 at $3 per million, no output.
        # With bands 0.000004; headline 0.000002; gap 0.000002; upper-rate cost 0.000003.
        code, out, _ = run("report", table(row(extra=marginal("3"))), HEADER + "m,2,0\n")
        self.assertEqual(code, 0)
        self.assertNotRegex(out, ZERO_MONEY)
        self.assertEqual(out.count("  cost with bands:       $0.0000040"), 2)  # the row and the total
        self.assertEqual(out.count("  cost at headline rate: $0.0000020"), 2)
        self.assertEqual(out.count("  gap:                   $0.0000020"), 2)
        self.assertIn("cost at upper-band rates (those tokens plus the output of upper-band requests): $0.0000030", out)

    def test_a_negative_gap(self):
        code, out, _ = run("report", table(row(rate="3", extra=marginal("1"))), HEADER + "m,2,0\n")
        self.assertEqual(code, 0)
        self.assertIn("  gap:                   $-0.0000020", out)

    def test_reprice_now_then_and_change(self):
        prices = table(row(), row(effective="2027-01-01", rate="2"))
        code, out, _ = run("reprice", prices, HEADER + "m,10,0\n", "--on", "2027-01-01")
        self.assertEqual(code, 0)
        self.assertNotRegex(out, ZERO_MONEY)
        self.assertIn("  p / m: now $0.000010, then $0.000020, change +$0.000010 (+100.0%)", out)
        self.assertIn("  now:    $0.000010\n  then:   $0.000020\n  change: +$0.000010 (+100.0%)", out)

    def test_a_true_zero_still_prints_four_decimals(self):
        code, out, _ = run("report", table(row(rate="0")), HEADER + "m,5,5\n")
        self.assertEqual(code, 0)
        self.assertIn("  cost with bands:       $0.0000\n", out)
        self.assertIn("  gap:                   $0.0000\n", out)


def bad_lines(count):
    return HEADER + "m,x,1\n" * count


class CappedUsageProblems(unittest.TestCase):
    def problems(self, parse, text):
        with self.assertRaises(UsageError) as raised:
            parse(text)
        return raised.exception.problems

    def test_exactly_100_are_all_listed(self):
        found = self.problems(parse_usage_csv, bad_lines(100))
        self.assertEqual(len(found), 100)
        self.assertTrue(found[-1].startswith("line 101: "), found[-1])

    def test_the_101st_becomes_one_more(self):
        found = self.problems(parse_usage_csv, bad_lines(101))
        self.assertEqual(len(found), 101)
        self.assertTrue(found[99].startswith("line 101: "), found[99])
        self.assertEqual(found[100], "and 1 more problem not listed")

    def test_the_count_is_the_true_count(self):
        found = self.problems(parse_usage_csv, bad_lines(1500))
        self.assertEqual(len(found), 101)
        self.assertEqual(found[-1], "and 1,400 more problems not listed")

    def test_json_lines(self):
        found = self.problems(parse_usage_jsonl, "nonsense\n" * 250)
        self.assertEqual((len(found), found[-1]), (101, "and 150 more problems not listed"))

    def test_the_command_prints_101_lines_and_exits_1(self):
        code, out, err = run("report", table(), bad_lines(250))
        self.assertEqual((code, out), (1, ""))
        lines = err.splitlines()
        self.assertEqual(len(lines), 102)  # the heading and 101 problems
        self.assertEqual(lines[-1], "  and 150 more problems not listed")


class CappedPriceProblems(unittest.TestCase):
    def test_rows_and_top_level_problems_share_one_count(self):
        text = "".join(f"extra{i} = 1\n" for i in range(60)) + "schema_version = 2\n"
        text += '[[price]]\nprovider = "p"\n' * 40  # each lacks seven keys
        with self.assertRaises(PriceTableError) as raised:
            parse_price_table(text, datetime.date(2026, 10, 31))
        found = raised.exception.problems
        self.assertEqual(found[0], "schema_version must be 1")
        self.assertEqual(len(found), 101)
        self.assertEqual(found[-1], f"and {1 + 60 + 40 * 7 - 100:,} more problems not listed")

    def test_the_command_prints_the_cap_and_exits_1(self):
        code, out, err = run("report", table(*[row(model=f"m{i}", rate="-1") for i in range(80)]), HEADER + "m,1,1\n")
        self.assertEqual((code, out), (1, ""))
        lines = err.splitlines()
        self.assertEqual(len(lines), 102)
        self.assertEqual(lines[-1], "  and 60 more problems not listed")  # 80 rows x 2 rates

    def test_the_future_date_hint_survives_the_cap(self):
        rows = [row(model=f"m{i}", as_of="2027-01-01") for i in range(150)]
        code, _, err = run("report", table(*rows), HEADER + "m,1,1\n")
        self.assertEqual(code, 1)
        self.assertIn("  and 50 more problems not listed\n  hint: every problem above", err)

    def test_no_hint_when_only_an_unlisted_problem_is_something_else(self):
        rows = [row(model=f"m{i}", as_of="2027-01-01") for i in range(100)]
        code, _, err = run("report", table(*rows, row(model="z", rate="-1")), HEADER + "m,1,1\n")
        self.assertEqual(code, 1)
        self.assertNotIn("hint:", err)


class ProblemsAreNotAllHeld(unittest.TestCase):
    def test_the_collector_keeps_100_and_counts_the_rest(self):
        from aicost.core.problems import MAX_LISTED, Problems

        problems = Problems()
        for number in range(10_000):
            problems.append(f"problem {number}")
        self.assertEqual((MAX_LISTED, len(problems), len(problems._first)), (100, 10_000, 100))
        self.assertEqual(problems.listed()[-1], "and 9,900 more problems not listed")


if __name__ == "__main__":
    unittest.main()
