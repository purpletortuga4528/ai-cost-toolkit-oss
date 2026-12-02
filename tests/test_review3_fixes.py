"""Regression tests for code review 3 (2026-12-02), command-line findings M1 and L1 to L3, the other
spots of the same kinds, and percentages that printed as zero. Each class says what used to happen."""

import contextlib
import datetime
import io
import tempfile
import time
import tomllib
import unittest
from decimal import Decimal
from pathlib import Path

from aicost.bandcost import UsageError, parse_usage_csv, parse_usage_jsonl
from aicost.cli import _percent, _signed_percent, main
from aicost.core import PriceTableError, parse_price_table
from aicost.core.schema import validate_rows

REPO = Path(__file__).resolve().parents[1]
TODAY = datetime.date(2026, 10, 31)
HEADER = "model,input_tokens,output_tokens,note\n"


def row(model="m", effective="2026-01-01", rate="1", extra=""):
    return (
        "[[price]]\n"
        f'provider = "p"\nmodel = "{model}"\neffective_from = {effective}\n'
        f"input_per_mtok = {rate}\noutput_per_mtok = {rate}\n"
        f'source_url = "https://example.com/p"\nas_of = 2026-10-31\ntier = "A"\n{extra}'
    )


def table(*rows):
    return "schema_version = 1\n" + "".join(rows or (row(),))


def run(command, prices, usage, *more):
    with tempfile.TemporaryDirectory() as directory:
        price_path = Path(directory) / "p.toml"
        price_path.write_text(prices, encoding="utf-8")
        usage_path = Path(directory) / "u.csv"
        usage_path.write_text(usage, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([command, str(usage_path), "--prices", str(price_path), "--today", str(TODAY), *more])
    return code, out.getvalue(), err.getvalue()


class StrayQuotes(unittest.TestCase):
    """M1: an unmatched quote swallowed the rows after it, with no error and exit code 0."""

    def problems(self, parse, text):
        with self.assertRaises(UsageError) as raised:
            parse(text)
        return raised.exception.problems

    def test_one_stray_quote_is_refused_at_the_line_it_starts_on(self):
        text = HEADER + 'm,100,1,ok\nm,100,1,"5 inch\nm,300000,10000,x\nm,300000,10000,y\n'
        (problem,) = self.problems(parse_usage_csv, text)
        self.assertTrue(problem.startswith("line 3: not valid CSV"), problem)
        self.assertIn("unmatched quote", problem)

    def test_two_stray_quotes_do_not_swallow_the_rows_between(self):
        text = HEADER + 'm,100,1,"a\nm,300000,10000,x\nm,100,1,"b\nm,1,1,z\n'
        (problem,) = self.problems(parse_usage_csv, text)
        self.assertTrue(problem.startswith("line 2: not valid CSV"), problem)

    def test_text_after_a_closing_quote_is_refused(self):
        (problem,) = self.problems(parse_usage_csv, HEADER + 'm,1,1,"a" b\n')
        self.assertTrue(problem.startswith("line 2: not valid CSV"), problem)

    def test_a_stray_quote_in_the_header_names_line_1(self):
        text = 'model,input_tokens,output_tokens,"note\nm,1,1,x\nm,1,1,y\n'
        (problem,) = self.problems(parse_usage_csv, text)
        self.assertTrue(problem.startswith("line 1: not valid CSV"), problem)

    def test_proper_quoting_is_still_read(self):
        text = HEADER + 'm,1,1,"two\nlines"\nm,2,2,"a ""b"" , c"\nm,3,3,5" wide\n"m",4,4,""\n'
        self.assertEqual([r.input_tokens for r in parse_usage_csv(text)], [1, 2, 3, 4])

    def test_a_repeated_name_in_a_json_line_is_refused_not_dropped(self):
        # The same kind of silent loss: json keeps the last of two values with one name.
        for name, value in (("model", '"m"'), ("input_tokens", "5"), ("output_tokens", "5"),
                            ("provider", '"p"')):
            with self.subTest(name=name):
                line = ('{"model": "m", "input_tokens": 300000, "output_tokens": 1, "provider": "p", '
                        f'"{name}": {value}}}\n')
                self.assertEqual(self.problems(parse_usage_jsonl, line), [f"line 1: repeated key '{name}'"])

    def test_repeated_extra_keys_and_nested_objects_are_still_ignored(self):
        line = ('{"model": "m", "input_tokens": 1, "output_tokens": 2, "tag": 1, "tag": 2, '
                '"meta": {"model": 1, "model": 2}}\n')
        (record,) = parse_usage_jsonl(line)
        self.assertEqual((record.input_tokens, record.output_tokens), (1, 2))


class LongCsvValues(unittest.TestCase):
    """L1: a value over the CSV reader's field limit refused the file; no document said so."""

    def test_the_message_says_what_to_look_for(self):
        with self.assertRaises(UsageError) as raised:
            parse_usage_csv(HEADER + "m,1,1," + "x" * 140_000 + "\n")
        (problem,) = raised.exception.problems
        self.assertIn("131,072", problem)
        self.assertIn("JSON Lines", problem)

    def test_the_readme_states_the_limit(self):
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        self.assertIn("131,072 characters", readme)


class PartlyGivenBandKeys(unittest.TestCase):
    """L2: with some band keys missing, the ones given were not checked at all."""

    def problems(self, text):
        with self.assertRaises(PriceTableError) as raised:
            parse_price_table(text, TODAY)
        return raised.exception.problems

    def test_the_given_values_are_checked_too(self):
        found = self.problems(table(row(extra='threshold_tokens = -5\nboundary = "bogus"\n')))
        text = "\n".join(found)
        self.assertEqual(len(found), 3, text)
        self.assertIn("band keys go together", text)
        self.assertIn("threshold_tokens must be a positive integer", text)
        self.assertIn("boundary must be one of", text)

    def test_each_of_the_other_band_keys(self):
        extra = 'applies_to = "x"\ninput_per_mtok_above = -1\noutput_per_mtok_above = "2"\n'
        text = "\n".join(self.problems(table(row(extra=extra))))
        for fragment in ("applies_to must be one of", "input_per_mtok_above must be finite",
                         "output_per_mtok_above must be a number"):
            self.assertIn(fragment, text)

    def test_a_row_with_other_problems_is_still_checked_for_being_a_duplicate(self):
        found = self.problems(table(row(), row(rate="-1")))
        self.assertIn("row 2 (p/m): duplicates row 1 (same provider, model, and effective_from)", found)

    def test_a_duplicate_of_a_row_with_problems_is_reported(self):
        found = self.problems(table(row(rate="-1"), row()))
        self.assertIn("row 2 (p/m): duplicates row 1 (same provider, model, and effective_from)", found)

    def test_the_duplicate_label_is_cut_like_other_labels(self):
        found = self.problems(table(row(model="x" * 500), row(model="x" * 500)))
        self.assertLess(len(found[-1]), 200, found[-1])


class LongDottedKeys(unittest.TestCase):
    """L3: tomllib takes quadratic time on a long dotted key; 80 KB took 10 seconds."""

    def refused(self, text):
        started = time.perf_counter()
        with self.assertRaises(PriceTableError) as raised:
            parse_price_table(text, TODAY)
        self.assertLess(time.perf_counter() - started, 1.0)
        (problem,) = raised.exception.problems
        return problem

    def test_a_long_key_header_or_inline_key_is_refused_before_it_is_read(self):
        long = ".a" * 40_000
        for text in (f"x{long} = 1\n", f"[x{long}]\n", f"x = {{a{long} = 1}}\n"):
            with self.subTest(start=text[:6]):
                problem = self.refused("schema_version = 1\n" + text)
                self.assertTrue(problem.startswith("line 2: more than 200 dots"), problem)

    def test_windows_line_ends_count_the_same(self):
        problem = self.refused("schema_version = 1\r\n\r\nx" + ".a" * 300 + " = 1\r\n")
        self.assertTrue(problem.startswith("line 3: "), problem)

    def test_200_dots_on_a_line_are_read_and_201_are_not(self):
        accepted = table(row(extra='notes = "' + "." * 200 + '"\n'))
        self.assertEqual(len(parse_price_table(accepted, TODAY)), 1)
        problem = self.refused(table(row(extra='notes = "' + "." * 201 + '"\n')))
        self.assertIn("more than 200 dots", problem)

    def test_a_deeply_nested_provider_is_still_named_by_type(self):
        nested = {}
        for _ in range(100_000):
            nested = {"a": nested}
        raw = tomllib.loads(row(), parse_float=Decimal)["price"][0]
        raw["provider"] = nested
        with self.assertRaises(PriceTableError) as raised:
            validate_rows([raw], TODAY)
        self.assertIn("row 1 (<dict>/m): provider must be a non-empty string", raised.exception.problems)


class TinyPercentages(unittest.TestCase):
    """Nonzero percentages printed as 0.0%, +0.0%, or -0.0%."""

    def test_the_formats(self):
        for fraction, plain, signed in (
            ("0", "0.0%", "+0.0%"),
            ("0.0004", "0.040%", "+0.040%"),
            ("0.000001234", "0.00012%", "+0.00012%"),
            ("1e-30", "1.0e-28%", "+1.0e-28%"),
            ("0.0005", "0.050%", "+0.050%"),
            ("0.0006", "0.1%", "+0.1%"),
            ("0.75", "75.0%", "+75.0%"),
        ):
            with self.subTest(fraction=fraction):
                self.assertEqual(_percent(Decimal(fraction)), plain)
                self.assertEqual(_signed_percent(Decimal(fraction)), signed)
        self.assertEqual(_signed_percent(Decimal("-0.000001234")), "-0.00012%")
        self.assertEqual(_signed_percent(Decimal("-0.25")), "-25.0%")

    def test_share_above_a_threshold(self):
        band = ('threshold_tokens = 1000\nboundary = "at_or_below"\napplies_to = "whole_request"\n'
                "input_per_mtok_above = 1\noutput_per_mtok_above = 1\n")
        usage = "model,input_tokens,output_tokens\nm,1001,0\nm,0,10000000000\n"
        code, out, _ = run("report", table(row(extra=band)), usage)
        self.assertEqual(code, 0)
        self.assertIn("share of spend above the threshold: 0.000010%", out)

    def test_schedule_and_reprice_changes(self):
        usage = "model,input_tokens,output_tokens\nm,10,0\n"
        for new, sign in (("1000.000001", "+"), ("999.999999", "-")):
            with self.subTest(new=new):
                prices = table(row(rate="1000"), row(effective="2027-01-01", rate=new))
                _, out, _ = run("schedule", prices, usage)
                self.assertIn(f"input {sign}0.00000010%, output {sign}0.00000010%", out)
                _, out, _ = run("reprice", prices, usage, "--on", "2027-01-01")
                self.assertEqual(out.count(f"({sign}0.00000010%)"), 2, out)


if __name__ == "__main__":
    unittest.main()
