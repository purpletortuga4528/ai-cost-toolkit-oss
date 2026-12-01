import datetime
import unittest
from decimal import Decimal

from aicost.core import rows_not_replaced, stale_warnings
from aicost.core.schema import validate_rows

TODAY = datetime.date(2026, 10, 31)


def dated_rows(*specs):
    """One valid row per (provider, model, effective_from) triple, in the order given."""
    return validate_rows(
        [
            {
                "provider": provider, "model": model, "effective_from": effective_from,
                "input_per_mtok": Decimal(1), "output_per_mtok": Decimal(1),
                "source_url": "https://example.com/a", "as_of": TODAY, "tier": "A",
            }
            for provider, model, effective_from in specs
        ],
        TODAY,
    )


def day(month, number=1):
    return datetime.date(2026, month, number)


def rows_with(**changes):
    raw = {
        "provider": "example-provider",
        "model": "example-model",
        "effective_from": datetime.date(2026, 1, 1),
        "input_per_mtok": Decimal(1),
        "output_per_mtok": Decimal(2),
        "source_url": "https://example.com/pricing",
        "as_of": datetime.date(2026, 10, 31),
        "tier": "A",
    }
    raw.update(changes)
    return validate_rows([raw], TODAY)


class StaleRule(unittest.TestCase):
    def test_fresh_row_has_no_warning(self):
        self.assertEqual(stale_warnings(rows_with(), TODAY), [])

    def test_exactly_at_default_shelf_life_is_not_stale(self):
        as_of = TODAY - datetime.timedelta(days=30)
        self.assertEqual(stale_warnings(rows_with(as_of=as_of), TODAY), [])

    def test_one_day_past_default_shelf_life_is_stale(self):
        as_of = TODAY - datetime.timedelta(days=31)
        (warning,) = stale_warnings(rows_with(as_of=as_of), TODAY)
        self.assertEqual(warning.kind, "stale")
        self.assertIn("31 days old", warning.message)
        self.assertIn("https://example.com/pricing", warning.message)

    def test_row_shelf_life_overrides_default(self):
        as_of = TODAY - datetime.timedelta(days=15)
        self.assertEqual(stale_warnings(rows_with(as_of=as_of), TODAY), [])
        self.assertEqual(len(stale_warnings(rows_with(as_of=as_of, shelf_life_days=14), TODAY)), 1)
        at_limit = TODAY - datetime.timedelta(days=14)
        self.assertEqual(stale_warnings(rows_with(as_of=at_limit, shelf_life_days=14), TODAY), [])

    def test_result_depends_on_the_date_passed_in(self):
        rows = rows_with()
        self.assertEqual(stale_warnings(rows, TODAY + datetime.timedelta(days=30)), [])
        self.assertEqual(len(stale_warnings(rows, TODAY + datetime.timedelta(days=31))), 1)

    def test_only_stale_rows_are_reported(self):
        old = datetime.date(2026, 1, 1)
        rows = validate_rows(
            [
                {
                    "provider": "p", "model": "old", "effective_from": old,
                    "input_per_mtok": Decimal(1), "output_per_mtok": Decimal(1),
                    "source_url": "https://example.com/a", "as_of": old, "tier": "A",
                },
                {
                    "provider": "p", "model": "new", "effective_from": old,
                    "input_per_mtok": Decimal(1), "output_per_mtok": Decimal(1),
                    "source_url": "https://example.com/b", "as_of": TODAY, "tier": "A",
                },
            ],
            TODAY,
        )
        self.assertEqual([w.model for w in stale_warnings(rows, TODAY)], ["old"])


class ReplacedRows(unittest.TestCase):
    """A row is replaced on a date when a later row of the same provider and model has an
    effective_from on or before that date. A replaced row is left out of the stale check,
    unless it is the row in force on `priced_on`."""

    def dates(self, rows):
        return [row.effective_from for row in rows]

    def three(self):
        return dated_rows(("p", "m", day(1)), ("p", "m", day(3)), ("p", "m", day(5)))

    def test_only_the_row_in_force_and_later_rows_are_kept(self):
        self.assertEqual(self.dates(rows_not_replaced(self.three(), day(4))), [day(3), day(5)])

    def test_the_day_the_later_row_takes_effect(self):
        rows = dated_rows(("p", "m", day(1)), ("p", "m", day(3)))
        self.assertEqual(self.dates(rows_not_replaced(rows, day(2, 28))), [day(1), day(3)])
        self.assertEqual(self.dates(rows_not_replaced(rows, day(3))), [day(3)])

    def test_nothing_is_replaced_before_any_row_takes_effect(self):
        rows = dated_rows(("p", "m", day(3)), ("p", "m", day(5)))
        self.assertEqual(self.dates(rows_not_replaced(rows, day(1))), [day(3), day(5)])

    def test_another_provider_or_model_does_not_replace_a_row(self):
        rows = dated_rows(("p", "m", day(1)), ("q", "m", day(3)), ("p", "n", day(3)))
        self.assertEqual(rows_not_replaced(rows, day(4)), rows)

    def test_the_order_of_the_table_does_not_matter_and_is_kept(self):
        rows = dated_rows(("p", "m", day(5)), ("p", "m", day(1)), ("p", "m", day(3)))
        self.assertEqual(self.dates(rows_not_replaced(rows, day(4))), [day(5), day(3)])

    def test_the_older_row_is_dropped_when_the_newer_row_in_force_is_listed_first(self):
        rows = dated_rows(("p", "m", day(3)), ("p", "m", day(1)))
        later = TODAY + datetime.timedelta(days=31)
        self.assertEqual(self.dates(rows_not_replaced(rows, day(4))), [day(3)])
        self.assertEqual(
            [w.effective_from for w in stale_warnings(rows_not_replaced(rows, later), later)], [day(3)]
        )

    def test_the_replaced_row_that_prices_the_other_date_is_kept(self):
        # On 2026-02-01 the January row is in force, so it stays; March and May stay as before.
        kept = rows_not_replaced(self.three(), day(6), priced_on=day(2))
        self.assertEqual(self.dates(kept), [day(1), day(5)])
        # On 2026-04-01 the March row is in force; the January row prices neither date.
        kept = rows_not_replaced(self.three(), day(6), priced_on=day(4))
        self.assertEqual(self.dates(kept), [day(3), day(5)])

    def test_a_later_other_date_brings_no_replaced_row_back(self):
        kept = rows_not_replaced(self.three(), day(4), priced_on=day(6))
        self.assertEqual(self.dates(kept), [day(3), day(5)])

    def test_another_date_before_every_row_brings_none_back(self):
        rows = dated_rows(("p", "m", day(3)), ("p", "m", day(5)))
        self.assertEqual(self.dates(rows_not_replaced(rows, day(6), priced_on=day(1))), [day(5)])

    def test_a_replaced_row_past_its_shelf_life_raises_no_stale_warning(self):
        rows = dated_rows(("p", "m", day(1)), ("p", "m", day(3)))
        later = TODAY + datetime.timedelta(days=31)
        self.assertEqual(len(stale_warnings(rows, later)), 2)
        self.assertEqual(
            [w.effective_from for w in stale_warnings(rows_not_replaced(rows, later), later)], [day(3)]
        )


if __name__ == "__main__":
    unittest.main()
