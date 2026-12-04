"""Code review 5 of 2026-12-02, command-line findings 1 to 3."""

import argparse
import contextlib
import datetime
import io
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

from aicost import cli
from aicost.bandcost import UsageRecord, lookup, spend_by_band
from aicost.core import PriceRow, PriceTableError, loader, parse_price_table

D = Decimal
TODAY = datetime.date(2026, 10, 31)


def problems_of(text):
    try:
        parse_price_table(text, TODAY)
    except PriceTableError as error:
        return error.problems
    raise AssertionError("the table was accepted")


class TomlErrorsAreCut(unittest.TestCase):
    def test_a_long_key_in_a_toml_error_is_cut_and_the_place_kept(self):
        cases = {
            "table": "[{0}]\n[{0}]\n",
            "inline key": "t = {{ {0} = 1, {0} = 2 }}\n",
        }
        for name, shape in cases.items():
            for key in ('"' + "k" * 100_000 + '"', '"' + "語" * 100_000 + '"'):
                with self.subTest(name, ascii=key.isascii()):
                    [problem] = problems_of(shape.format(key))
                    self.assertTrue(problem.startswith("not valid TOML: "), problem[:200])
                    self.assertTrue(problem.isascii())
                    # At most 80 characters quoted (each at most 10 once escaped), and the place.
                    self.assertLess(len(problem), 900)
                    if key.isascii():
                        self.assertLess(len(problem), 150)
                    self.assertRegex(problem, r"\.\.\. \(at line \d+, column \d+\)$")

    def test_a_short_toml_error_is_unchanged(self):
        self.assertEqual(problems_of("a = \n"), ["not valid TOML: Invalid value (at line 1, column 5)"])
        self.assertEqual(problems_of('a = "x'), ["not valid TOML: Unterminated string (at end of document)"])


    def test_a_message_in_another_shape_is_still_cut(self):
        # Python 3.12 always ends the message with the place. The cut must not depend on it.
        self.assertEqual(loader._toml_message(ValueError("k" * 500)), "k" * 80 + "...")
        self.assertEqual(loader._toml_message(ValueError("a (at " + "k" * 500)), "a (at " + "k" * 80 + "...")


def price_row(model="m", provider="p", effective=datetime.date(2026, 1, 1), rate=1):
    return PriceRow(
        provider=provider, model=model, effective_from=effective, input_per_mtok=D(rate),
        output_per_mtok=D(rate), threshold_tokens=None, boundary=None, applies_to=None,
        input_per_mtok_above=None, output_per_mtok_above=None, source_url="https://example.com/p",
        as_of=TODAY, tier="A", shelf_life_days=30, notes="",
    )


def usage(model="m", provider=None, line=2):
    return UsageRecord(line=line, provider=provider, model=model, input_tokens=1, output_tokens=1)


class Counted(tuple):
    """A tuple that counts how often it is read through."""

    reads = 0

    def __iter__(self):
        self.reads += 1
        return super().__iter__()


class MatchingDoesNotGrowAsRowsTimesRecords(unittest.TestCase):
    ROWS = 60
    RECORDS = 60

    def tables(self):
        later = datetime.date(2027, 1, 1)
        rows = [price_row()]
        # Many future rows for one model, and many models: both made the work rows times records.
        rows += [price_row(effective=later + datetime.timedelta(days=n), rate=2) for n in range(self.ROWS)]
        rows += [price_row(model=f"other{n}") for n in range(self.ROWS)]
        records = [usage(line=n + 2) for n in range(self.RECORDS)]
        records += [usage(model=f"other{n}", provider="p", line=n + 100) for n in range(self.RECORDS)]
        return Counted(rows), Counted(records)

    def test_each_command_reads_rows_and_records_a_fixed_number_of_times(self):
        for command in ("cmd_report", "cmd_schedule", "cmd_reprice"):
            with self.subTest(command=command):
                rows, records = self.tables()
                args = argparse.Namespace(
                    usage=Path("u.csv"), prices_name="p.toml", today=TODAY, on=datetime.date(2027, 6, 1))
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(getattr(cli, command)(args, rows, records), 0)
                self.assertLess(rows.reads, 20)
                self.assertLess(records.reads, 20)

    def test_a_provider_and_model_are_worked_out_once(self):
        rows = (price_row(), price_row(model="n"))
        records = tuple(usage() for _ in range(50)) + tuple(usage("n", "p") for _ in range(50))
        records += (usage("x"), usage("x"))
        with mock.patch.object(lookup, "select_row", wraps=lookup.select_row) as spy:
            report = spend_by_band(records, rows, TODAY)
        self.assertEqual(spy.call_count, 3)
        self.assertEqual([group.requests for group in report.groups], [50, 50])
        self.assertEqual(len(report.unpriced), 2)
        # Only the rows of that provider and model are searched.
        self.assertEqual([len(call.args[0]) for call in spy.call_args_list], [1, 1, 0])

    def test_matching_is_the_same_as_before(self):
        rows = (
            price_row(provider="a"), price_row(provider="b"),
            price_row(provider="a", effective=datetime.date(2027, 1, 1), rate=2),
            price_row(model="solo", effective=datetime.date(2027, 1, 1)),
        )
        records = (usage(), usage(provider="a"), usage(provider="b"), usage(provider="c"), usage("M"),
                   usage("solo"), usage("solo", "p"), usage("solo", "a"))
        select = lookup.Selector(rows, TODAY)
        for record in records + records:
            with self.subTest(provider=record.provider, model=record.model):
                self.assertEqual(select(record), lookup.select_row(rows, record, TODAY))
        self.assertEqual(cli._relevant_rows(rows, records), rows)
        self.assertEqual(cli._relevant_rows(rows, (usage(provider="b"),)), (rows[1],))
        self.assertEqual(cli._relevant_rows(rows, (usage(provider="c"),)), ())
        self.assertEqual(cli._relevant_rows(rows, (usage(),)), rows[:3])

    def schedule_output(self, rows, records):
        args = argparse.Namespace(usage=Path("u.csv"), prices_name="p.toml", today=TODAY)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.cmd_schedule(args, rows, records)
        return out.getvalue()

    def test_schedule_notes_about_a_change_appear_only_with_that_change(self):
        later = datetime.date(2027, 1, 1)
        two = (price_row(provider="a"), price_row(provider="b"))
        # Two providers and no scheduled change: nothing is "listed above" to count twice.
        self.assertNotIn("once in each change", self.schedule_output(two, (usage(),)))
        same_rule = (price_row(), price_row(effective=later, rate=2))
        self.assertNotIn("band rule itself changes", self.schedule_output(same_rule, (usage(),)))
        banded = PriceRow(
            provider="p", model="m", effective_from=later, input_per_mtok=D(1), output_per_mtok=D(1),
            threshold_tokens=10, boundary="under", applies_to="marginal", input_per_mtok_above=D(2),
            output_per_mtok_above=D(2), source_url="https://example.com/p", as_of=TODAY, tier="A",
            shelf_life_days=30, notes="",
        )
        self.assertIn("band rule itself changes", self.schedule_output((price_row(), banded), (usage(),)))

    def test_schedule_totals_and_the_row_before(self):
        rows = (
            price_row(provider="a", effective=datetime.date(2027, 3, 1), rate=4),
            price_row(provider="a", rate=1),
            price_row(provider="a", effective=datetime.date(2027, 1, 1), rate=2),
            price_row(provider="b", effective=datetime.date(2027, 2, 1), rate=8),
        )
        records = (
            UsageRecord(line=2, provider=None, model="m", input_tokens=3, output_tokens=5),
            UsageRecord(line=3, provider="a", model="m", input_tokens=7, output_tokens=11),
            UsageRecord(line=4, provider="b", model="m", input_tokens=13, output_tokens=17),
        )
        blocks = self.schedule_output(rows, records).split("\n\n")
        january, february, march = [next(b for b in blocks if b.startswith(date)) for date in
                                    ("2027-01-01", "2027-02-01", "2027-03-01")]
        self.assertIn("before (row effective 2026-01-01): input $1.00", january)
        self.assertIn("before: no earlier price row", february)
        self.assertIn("before (row effective 2027-01-01): input $2.00", march)
        for block in (january, march):
            self.assertIn("2 requests, 10 input tokens, 16 output tokens", block)
        self.assertIn("2 requests, 16 input tokens, 22 output tokens", february)


class SeedTestsDoNotDependOnTheSystemDate(unittest.TestCase):
    def test_the_seed_data_tests_pass_with_a_clock_set_years_back(self):
        import test_seed_data

        class Past(datetime.date):
            @classmethod
            def today(cls):
                return datetime.date(2000, 1, 1)

        suite = unittest.defaultTestLoader.loadTestsFromModule(test_seed_data)
        result = unittest.TestResult()
        with mock.patch.object(loader, "datetime", mock.Mock(date=Past)):
            suite.run(result)
        self.assertGreater(result.testsRun, 10)
        self.assertEqual([str(test) for test, _ in result.errors + result.failures], [])


if __name__ == "__main__":
    unittest.main()
