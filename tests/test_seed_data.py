"""Every shipped seed price must carry a source URL, an as-of date, and a tier.

The validator already requires all three (and applies_to on every banded row), so loading
src/aicost/data/prices.toml is most of the test. A missing or invalid file fails: it is not skipped.
"""

import datetime
import tomllib
import unittest
from decimal import Decimal
from importlib.resources import files
from pathlib import Path

from aicost.bandcost import price_request
from aicost.core import load_price_table, rows_not_replaced, stale_warnings, tier_warnings

SEED = Path(__file__).resolve().parents[1] / "src" / "aicost" / "data" / "prices.toml"
# The day the seed rows were last re-read at their providers' own pages (data refresh,
# 2026-12-01). Update this when the seed prices are re-checked.
CHECKED = datetime.date(2026, 12, 1)
# The closed gpt-5.6-sol promotional row: its rates left OpenAI's pages, so it keeps the day
# they were last read. The 2026-12-01 row replaces it.
CLOSED_ROW = ("openai", "gpt-5.6-sol", datetime.date(2026, 10, 31))
CLOSED_ROW_LAST_READ = datetime.date(2026, 11, 16)


def is_closed(row):
    return (row.provider, row.model, row.effective_from) == CLOSED_ROW


class SeedData(unittest.TestCase):
    def test_seed_file_exists(self):
        self.assertTrue(SEED.is_file(), f"{SEED} is missing")

    def test_seed_prices_validate(self):
        rows = load_price_table(SEED, CHECKED)
        self.assertTrue(rows)

    def test_every_row_has_provenance(self):
        for row in load_price_table(SEED, CHECKED):
            with self.subTest(row=(row.provider, row.model, row.effective_from)):
                self.assertTrue(row.source_url.startswith("https://"))
                self.assertLessEqual(row.as_of, CHECKED)
                self.assertIn(row.tier, ("A", "B", "C"))
                self.assertGreater(row.shelf_life_days, 0)

    def test_nothing_is_stale_on_the_day_it_was_checked(self):
        """Replaced rows are left out, as the commands leave them out: a provider may no longer
        show a replaced rate, so such a row cannot always be re-read."""
        rows = rows_not_replaced(load_price_table(SEED, CHECKED), CHECKED)
        self.assertEqual(stale_warnings(rows, CHECKED), [])

    def test_every_banded_row_records_how_the_band_applies(self):
        for row in load_price_table(SEED, CHECKED):
            if row.threshold_tokens is not None:
                with self.subTest(row=(row.provider, row.model)):
                    self.assertIn(row.applies_to, ("whole_request", "marginal"))
                    self.assertIn(row.boundary, ("at_or_below", "under"))

    def test_the_january_1_2027_gemini_flash_change_is_recorded(self):
        rows = [r for r in load_price_table(SEED, CHECKED) if r.model == "gemini-3.8-flash"]
        self.assertEqual(sorted(r.effective_from for r in rows)[-1], datetime.date(2027, 1, 1))

    def _row(self, provider, model, effective_from=None):
        rows = [r for r in load_price_table(SEED, CHECKED) if (r.provider, r.model) == (provider, model)]
        if effective_from is not None:
            rows = [r for r in rows if r.effective_from == effective_from]
        self.assertEqual(len(rows), 1, f"expected one row for {provider} {model} {effective_from}")
        return rows[0]

    def test_every_row_was_read_on_the_check_day(self):
        """Except the closed promotional row, which keeps the day its rates were last read."""
        for row in load_price_table(SEED, CHECKED):
            with self.subTest(row=(row.provider, row.model, row.effective_from)):
                self.assertEqual(row.as_of, CLOSED_ROW_LAST_READ if is_closed(row) else CHECKED)

    def test_google_rows_cite_the_current_pricing_urls(self):
        """Google's pricing page moved to aistudio.google.com and the Vertex page to
        cloud.google.com/model-garden/pricing; no row or note may point at the old addresses."""
        old = ("https://ai.google.dev/gemini-api/docs/pricing",
               "https://cloud.google.com/vertex-ai/generative-ai/pricing")  # fmt: skip
        google = [r for r in load_price_table(SEED, CHECKED) if r.provider == "google"]
        self.assertEqual(len(google), 10)
        for row in google:
            with self.subTest(row=(row.model, row.effective_from)):
                self.assertEqual(row.source_url, "https://aistudio.google.com/docs/pricing")
                for address in old:
                    self.assertNotIn(address, row.notes or "")
        text = SEED.read_text(encoding="utf-8")
        for address in old:
            self.assertNotIn(address, text)
        self.assertIn("https://cloud.google.com/model-garden/pricing", text)

    def test_gemini_2_5_pro_moves_to_flash_rates_on_2026_12_01(self):
        """Google's pages: from 2026-12-01 requests to gemini-2.5-pro route to gemini-3.8-flash
        and are billed at its rates (0.75 and 3.75 through 2026-12-31, then 1.50 and 7.50,
        single band). The 2027 step is inferred from Flash's own page.

        Hand computed at 300,000 in and 1,000 out (no band after the move):
        2026-12-01: 300000*0.75/1e6 + 1000*3.75/1e6 = 0.225 + 0.00375 = 0.22875.
        2027-01-01: 300000*1.5/1e6 + 1000*7.5/1e6 = 0.45 + 0.0075 = 0.4575.
        """
        rows = sorted(
            (r for r in load_price_table(SEED, CHECKED) if r.model == "gemini-2.5-pro"),
            key=lambda r: r.effective_from,
        )
        self.assertEqual(
            [r.effective_from for r in rows],
            [datetime.date(2026, 10, 31), datetime.date(2026, 12, 1), datetime.date(2027, 1, 1)],
        )
        current, december, january = rows
        self.assertEqual(current.threshold_tokens, 200_000)
        for row in (december, january):
            self.assertIsNone(row.threshold_tokens)
            self.assertIsNone(row.applies_to)
            self.assertEqual(row.as_of, CHECKED)
        self.assertEqual((december.input_per_mtok, december.output_per_mtok), (Decimal("0.75"), Decimal("3.75")))
        self.assertEqual((january.input_per_mtok, january.output_per_mtok), (Decimal("1.50"), Decimal("7.50")))
        self.assertEqual(price_request(december, 300_000, 1_000).total, Decimal("0.22875"))
        self.assertEqual(price_request(january, 300_000, 1_000).total, Decimal("0.4575"))
        self.assertIn("inferred", january.notes.lower())
        for row in (december, january):
            self.assertIn("gemini-3.8-flash", row.notes)

    def test_gemini_2_5_pro_step_matches_the_flash_rows(self):
        """The two new rows mirror the gemini-3.8-flash rows from the same dates."""
        flash = {r.effective_from: r for r in load_price_table(SEED, CHECKED) if r.model == "gemini-3.8-flash"}
        for day in (datetime.date(2026, 12, 1), datetime.date(2027, 1, 1)):
            pro = self._row("google", "gemini-2.5-pro", day)
            # Flash has no row on 2026-12-01; its 2026-10-31 row (0.75 and 3.75) is in force then.
            reference = flash.get(day) or flash[datetime.date(2026, 10, 31)]
            self.assertEqual((pro.input_per_mtok, pro.output_per_mtok),
                             (reference.input_per_mtok, reference.output_per_mtok))  # fmt: skip

    def _sol_rows(self):
        rows = sorted(
            (r for r in load_price_table(SEED, CHECKED) if r.model == "gpt-5.6-sol"),
            key=lambda r: r.effective_from,
        )
        self.assertEqual(
            [r.effective_from for r in rows], [datetime.date(2026, 10, 31), datetime.date(2026, 12, 1)]
        )
        return rows

    def test_gpt_5_6_sol_has_the_closed_promo_row_and_the_new_row(self):
        """OpenAI's pages said (read 2026-11-16) the promotional price ran until 2026-11-30.
        Read on 2026-12-01 they show 5 and 30 and no promotion note, with no start date, so the
        new row takes the day after the stated end of the promotion."""
        old, new = self._sol_rows()
        self.assertEqual(
            (old.input_per_mtok, old.output_per_mtok, old.input_per_mtok_above, old.output_per_mtok_above),
            (Decimal("4"), Decimal("20"), Decimal("8"), Decimal("30")),
        )
        self.assertEqual(
            (new.input_per_mtok, new.output_per_mtok, new.input_per_mtok_above, new.output_per_mtok_above),
            (Decimal("5"), Decimal("30"), Decimal("10"), Decimal("45")),
        )
        self.assertEqual((new.as_of, new.tier), (CHECKED, "A"))
        self.assertEqual(old.as_of, CLOSED_ROW_LAST_READ)
        self.assertIn("Closed promotional row", old.notes)
        self.assertIn("November 30, 2026", old.notes)
        # The earlier reading ("at least through November 21") may be quoted as history only.
        self.assertNotIn("is available at least through November 21", old.notes)
        self.assertIn("day after the stated end of the promotion", new.notes)

    def test_new_gpt_5_6_sol_row_at_and_just_above_the_threshold(self):
        """Hand computed, input $5 and output $30 below, $10 and $45 above, per million.

        272,000 in and 1,000 out: 272000*5/1e6 + 1000*30/1e6 = 1.36 + 0.03 = 1.39.
        272,001 in and 1,000 out (whole request, upper rates): 272001*10/1e6 + 1000*45/1e6
        = 2.72001 + 0.045 = 2.76501.
        """
        new = self._sol_rows()[1]
        self.assertEqual(price_request(new, 272_000, 1_000).total, Decimal("1.39"))
        self.assertEqual(price_request(new, 272_001, 1_000).total, Decimal("2.76501"))

    def test_the_replaced_promo_row_is_left_out_of_the_stale_check(self):
        old, new = self._sol_rows()
        for day in (CHECKED, datetime.date(2027, 1, 4)):
            with self.subTest(day=day):
                self.assertEqual(rows_not_replaced((old, new), day), (new,))

    def test_the_promo_row_still_goes_stale_when_it_prices_an_earlier_date(self):
        """reprice --on a date before 2026-12-01 prices with the closed row. It was last read on
        2026-11-16, so with 30 days of shelf life the warning starts on 2026-12-17."""
        rows = tuple(self._sol_rows())
        last_promo_day = datetime.date(2026, 11, 30)
        for today, expected in ((datetime.date(2026, 12, 16), []), (datetime.date(2026, 12, 17), [rows[0]])):
            with self.subTest(today=today):
                kept = rows_not_replaced(rows, today, priced_on=last_promo_day)
                self.assertEqual(
                    [w.effective_from for w in stale_warnings(kept, today)],
                    [row.effective_from for row in expected],
                )

    def test_the_rows_replaced_by_2027_01_04(self):
        """Five Google rows and the closed gpt-5.6-sol row have a later row in force by then."""
        rows = load_price_table(SEED, CHECKED)
        kept = rows_not_replaced(rows, datetime.date(2027, 1, 4))
        replaced = sorted((r.provider, r.model, r.effective_from) for r in rows if r not in kept)
        self.assertEqual(
            replaced,
            [
                ("google", "gemini-2.5-pro", datetime.date(2026, 10, 31)),
                ("google", "gemini-2.5-pro", datetime.date(2026, 12, 1)),
                ("google", "gemini-3.6-flash", datetime.date(2026, 10, 31)),
                ("google", "gemini-3.8-flash", datetime.date(2026, 10, 31)),
                ("google", "gemini-4-argon", datetime.date(2026, 10, 31)),
                CLOSED_ROW,
            ],
        )

    def test_the_new_gpt_5_6_sol_row_goes_stale_after_30_days(self):
        new = self._sol_rows()[1]
        self.assertEqual(stale_warnings((new,), datetime.date(2026, 12, 31)), [])
        self.assertEqual(len(stale_warnings((new,), datetime.date(2027, 1, 1))), 1)

    def test_every_row_has_the_30_day_shelf_life(self):
        for row in load_price_table(SEED, CHECKED):
            with self.subTest(row=(row.provider, row.model, row.effective_from)):
                self.assertEqual(row.shelf_life_days, 30)

    def test_the_closed_promo_row_note_says_why_it_is_quiet(self):
        old = self._sol_rows()[0]
        self.assertIn("The row effective 2026-12-01 replaces this one", old.notes)
        self.assertNotIn("3650", old.notes)

    def test_openai_rows_follow_the_pages_272k_whole_request_rule(self):
        models = (
            "gpt-6-astra", "gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-luna", "gpt-5.6-sol",
            "gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.5", "gpt-5.4",
        )  # fmt: skip
        for model in models:
            rows = [r for r in load_price_table(SEED, CHECKED) if (r.provider, r.model) == ("openai", model)]
            self.assertEqual(len(rows), 2 if model == "gpt-5.6-sol" else 1, model)
            for row in rows:
                with self.subTest(model=model, effective_from=row.effective_from):
                    self.assertEqual(row.threshold_tokens, 272_000)
                    self.assertEqual(row.boundary, "at_or_below")
                    self.assertEqual(row.applies_to, "whole_request")
                    # The model pages say 2x input and 1.5x output above the threshold.
                    self.assertEqual(row.input_per_mtok_above, row.input_per_mtok * 2)
                    self.assertEqual(row.output_per_mtok_above, row.output_per_mtok * Decimal("1.5"))
                    self.assertIn("272", row.notes)

    def test_gpt_5_5_at_and_just_above_the_threshold(self):
        """Hand computed, input $5 and output $30 below, $10 and $45 above, per million.

        272,000 in and 1,000 out: 272000*5/1e6 + 1000*30/1e6 = 1.36 + 0.03 = 1.39.
        272,001 in and 1,000 out (whole request, upper rates): 272001*10/1e6 + 1000*45/1e6
        = 2.72001 + 0.045 = 2.76501.
        """
        row = self._row("openai", "gpt-5.5")
        self.assertEqual(price_request(row, 272_000, 1_000).total, Decimal("1.39"))
        self.assertEqual(price_request(row, 272_001, 1_000).total, Decimal("2.76501"))

    def test_gemini_pro_rows_at_and_just_above_200k(self):
        """Hand computed for gemini-3.1-pro-preview ($2 and $12 below, $4 and $18 above).

        200,000 in and 1,000 out: 200000*2/1e6 + 1000*12/1e6 = 0.4 + 0.012 = 0.412.
        200,001 in and 1,000 out: 200001*4/1e6 + 1000*18/1e6 = 0.800004 + 0.018 = 0.818004.
        gemini-2.5-pro ($1.25 and $10 below, $2.50 and $15 above), same token counts:
        0.25 + 0.01 = 0.26 and 200001*2.5/1e6 + 0.015 = 0.5000025 + 0.015 = 0.5150025.
        """
        pro31 = self._row("google", "gemini-3.1-pro-preview")
        pro25 = self._row("google", "gemini-2.5-pro", datetime.date(2026, 10, 31))
        for row in (pro31, pro25):
            self.assertEqual((row.threshold_tokens, row.boundary), (200_000, "at_or_below"))
            self.assertEqual(row.applies_to, "whole_request")
            self.assertIn("Vertex", row.notes)
        self.assertEqual(price_request(pro31, 200_000, 1_000).total, Decimal("0.412"))
        self.assertEqual(price_request(pro31, 200_001, 1_000).total, Decimal("0.818004"))
        self.assertEqual(price_request(pro25, 200_000, 1_000).total, Decimal("0.26"))
        self.assertEqual(price_request(pro25, 200_001, 1_000).total, Decimal("0.5150025"))

    def test_gemini_pro_rows_are_tier_b_and_raise_no_warning(self):
        """Tier B: the whole-request rule comes from the Vertex AI page, not the Gemini API page.
        Only tier C produces a warning, so these rows warn about nothing on the check day.
        The two banded rows are the ones that rest on the Vertex page; the later single-band
        gemini-2.5-pro rows are tested separately."""
        rows = [
            self._row("google", "gemini-3.1-pro-preview"),
            self._row("google", "gemini-2.5-pro", datetime.date(2026, 10, 31)),
        ]
        for row in rows:
            self.assertEqual(row.tier, "B")
        self.assertEqual(tier_warnings(tuple(rows)), [])
        self.assertEqual(stale_warnings(tuple(rows), CHECKED), [])

    def test_the_other_banded_and_flash_rows_stay_tier_a(self):
        for row in load_price_table(SEED, CHECKED):
            if row.model not in ("gemini-3.1-pro-preview", "gemini-2.5-pro"):
                with self.subTest(row=(row.provider, row.model, row.effective_from)):
                    self.assertEqual(row.tier, "A")

    def test_gemini_2_5_pro_step_tiers(self):
        """2026-12-01 is stated by Google's pages (tier A); the 2027 step is inferred from
        Flash's own page, so it is tier B."""
        self.assertEqual(self._row("google", "gemini-2.5-pro", datetime.date(2026, 12, 1)).tier, "A")
        self.assertEqual(self._row("google", "gemini-2.5-pro", datetime.date(2027, 1, 1)).tier, "B")

    def test_claude_opus_and_sonnet_rows_are_single_band(self):
        """Anthropic's page lists these at one rate each (dollars per million tokens):
        claude-opus-5 5 in and 25 out, claude-opus-5-5 4 and 20, claude-sonnet-5 2 and 10,
        claude-sonnet-5-5 2 and 10, with the full 1M context window at standard pricing.

        Hand computed for claude-opus-5-5 at 300,000 in and 1,000 out, no band change:
        300000*4/1e6 + 1000*20/1e6 = 1.2 + 0.02 = 1.22.
        """
        expected = {
            "claude-opus-5": (Decimal("5"), Decimal("25")),
            "claude-opus-5-5": (Decimal("4"), Decimal("20")),
            "claude-sonnet-5": (Decimal("2"), Decimal("10")),
            "claude-sonnet-5-5": (Decimal("2"), Decimal("10")),
        }
        for model, (input_rate, output_rate) in expected.items():
            with self.subTest(model=model):
                row = self._row("anthropic", model)
                self.assertEqual((row.input_per_mtok, row.output_per_mtok), (input_rate, output_rate))
                self.assertIsNone(row.threshold_tokens)
                self.assertEqual(row.as_of, CHECKED)
        opus = self._row("anthropic", "claude-opus-5-5")
        self.assertEqual(price_request(opus, 300_000, 1_000).total, Decimal("1.22"))
        # One band: 1,000,000 in and 1,000 out is 1000000*4/1e6 + 0.02 = 4.02 at the same rates.
        self.assertEqual(price_request(opus, 1_000_000, 1_000).total, Decimal("4.02"))

    def test_the_installed_package_finds_the_same_file(self):
        bundled = files("aicost").joinpath("data").joinpath("prices.toml")
        self.assertEqual(bundled.read_text(encoding="utf-8"), SEED.read_text(encoding="utf-8"))

    def test_pyproject_ships_the_seed_file_as_package_data(self):
        pyproject = tomllib.loads((SEED.parents[3] / "pyproject.toml").read_text(encoding="utf-8"))
        package_data = pyproject["tool"]["setuptools"]["package-data"]
        self.assertIn("data/*.toml", package_data["aicost"])


if __name__ == "__main__":
    unittest.main()
