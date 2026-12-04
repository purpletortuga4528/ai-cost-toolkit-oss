"""Each command run end to end on synthetic fixtures, with hand-computed expected values.

Fixtures: tests/fixtures/cli_prices.toml and cli_usage.csv (the same seven requests are in
cli_usage.jsonl). All money below is worked out by hand, in dollars. "Today" is fixed with
--today so nothing depends on the clock.

model-a (whole request, 200,000 at or below; lower 1 in / 2 out, upper 3 in / 6 out):
  r1 100,000 in, 10,000 out: 0.1 + 0.02 = 0.12
  r2 200,000 in, 0 out (exactly at the threshold, lower band): 0.2
  r3 300,000 in, 10,000 out (upper): 0.9 + 0.06 = 0.96
  with bands 1.28; headline 0.12 + 0.2 + 0.32 = 0.64; gap 0.64; share above 0.96 / 1.28 = 75%.
model-b (single band; 0.5 in / 1.5 out): r4 1,000,000 in, 100,000 out: 0.5 + 0.15 = 0.65.
model-c (under 100,000, marginal; lower 2 in / 8 out, upper 4 in / 16 out):
  r5 100,000 in, 5,000 out: at the threshold under "under", so 1 token is upper:
     99,999 x 2 + 1 x 4 = 199,998 + 4 = 200,002 per million -> 0.200002; output 5,000 x 16 = 0.08;
     total 0.280002; headline 0.2 + 0.04 = 0.24
  r6 150,000 in, 5,000 out: 50,001 upper: 99,999 x 2 + 50,001 x 4 = 199,998 + 200,004 = 400,002
     per million -> 0.400002; output 0.08; total 0.480002; headline 0.3 + 0.04 = 0.34
  with bands 0.760004; headline 0.58; gap 0.180004; both requests upper, so share above 100%;
  upper-rate input tokens 1 + 50,001 = 50,002; upper-rate cost 0.080004 + 0.280004 = 0.360008.
Totals: with bands 1.28 + 0.65 + 0.760004 = 2.690004; headline 0.64 + 0.65 + 0.58 = 1.87;
  gap 0.820004. r7 (mystery-model) has no price row.
On 2027-01-01 model-a's rates are 1.5 times higher: with bands 1.92. Total 2.690004 - 1.28 + 1.92
  = 3.330004; change 0.64 (0.64 / 2.690004 = 23.79 percent).
"""

import contextlib
import io
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from aicost.cli import main
from aicost.core import safe_text

FIXTURES = Path(__file__).parent / "fixtures"
PRICES = FIXTURES / "cli_prices.toml"
CSV = FIXTURES / "cli_usage.csv"
JSONL = FIXTURES / "cli_usage.jsonl"
SEED_PRICES = Path(__file__).resolve().parents[1] / "src" / "aicost" / "data" / "prices.toml"
SEED_USAGE = FIXTURES / "seed_usage.csv"
TODAY = "2026-10-31"
SEED_TODAY = "2026-12-01"  # the seed table holds rows read up to 2026-12-01


def run(*argv):
    """Run main(argv); return (exit code, stdout, stderr). argparse errors give exit code 2."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main([str(a) for a in argv])
        except SystemExit as exit_:
            code = exit_.code
    return code, out.getvalue(), err.getvalue()


def block(text, title):
    """The lines from the one starting with `title` up to the next blank line."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(title))
    end = start
    while end < len(lines) and lines[end].strip():
        end += 1
    return lines[start:end]


def write(directory, name, text):
    path = Path(directory) / name
    path.write_text(text, encoding="utf-8")
    return path


class Report(unittest.TestCase):
    def setUp(self):
        self.code, self.out, self.err = run("report", CSV, "--prices", PRICES, "--today", TODAY)

    def test_runs_cleanly(self):
        self.assertEqual((self.code, self.err), (0, ""))
        self.assertIn("Requests: 7 read, 6 priced, 1 unpriced", self.out)

    def test_whole_request_model_with_a_request_exactly_at_the_threshold(self):
        self.assertEqual(
            block(self.out, "example-provider / model-a")[1:],
            [
                "  band: threshold 200,000 input tokens; a request at exactly the threshold stays in "
                "the lower band; the upper band prices the whole request",
                "  rates, $ per 1M tokens: input $1.00 / $3.00, output $2.00 / $6.00 (lower / upper band)",
                "  requests: 3, of which 1 in the upper band",
                "  tokens: 600,000 input, 20,000 output",
                "  cost with bands:       $1.2800",
                "  cost at headline rate: $0.6400",
                "  gap:                   $0.6400",
                "  share of spend in the upper band: 75.0%",
            ],
        )

    def test_single_band_model_has_no_share(self):
        lines = block(self.out, "example-provider / model-b")
        self.assertIn("  band: single band, no threshold", lines)
        self.assertIn("  cost with bands:       $0.6500", lines)
        self.assertIn("  gap:                   $0.0000", lines)
        self.assertIn("  share of spend in the upper band: n/a (single band)", lines)

    def test_marginal_under_model_at_the_boundary(self):
        lines = block(self.out, "other-provider / model-c")
        self.assertIn("  requests: 2, of which 2 in the upper band", lines)
        self.assertIn("  tokens: 250,000 input, 10,000 output", lines)
        self.assertIn("  cost with bands:       $0.7600", lines)
        self.assertIn("  cost at headline rate: $0.5800", lines)
        self.assertIn("  gap:                   $0.1800", lines)
        self.assertIn("  share of spend in the upper band: 100.0%", lines)
        self.assertIn(
            "  input tokens priced at the upper rate: 50,002; "
            "cost at upper-band rates (those tokens plus the output of upper-band requests): $0.3600",
            lines,
        )

    def test_totals(self):
        lines = block(self.out, "TOTAL")
        self.assertIn("  cost with bands:       $2.6900", lines)
        self.assertIn("  cost at headline rate: $1.8700", lines)
        self.assertIn("  gap:                   $0.8200", lines)

    def test_unpriced_request_is_listed_not_dropped(self):
        self.assertIn(
            "  mystery-model: 1 request, no price row for this model (first at line 8)",
            block(self.out, "UNPRICED"),
        )

    def test_stale_and_tier_c_warnings_surface(self):
        warnings = block(self.out, "WARNINGS")
        stale = [line for line in warnings if "[stale]" in line]
        tier_c = [line for line in warnings if "[tier_c]" in line]
        self.assertEqual(len(stale), 1)
        self.assertIn(
            "example-provider / model-b (row effective 2026-01-01) [stale] "
            "price checked 2026-08-01 is 91 days old; shelf life is 30 days",
            stale[0],
        )
        self.assertEqual(len(tier_c), 1)
        self.assertIn("example-provider / model-b", tier_c[0])

    def test_every_row_not_replaced_is_stale_when_today_is_later(self):
        # On 2027-02-01 every fixture row (checked 2026-10-31 or earlier) is past 30 days.
        code, out, _ = run("report", CSV, "--prices", PRICES, "--today", "2027-02-01")
        self.assertEqual(code, 0)
        warnings = block(out, "WARNINGS")
        # model-a has two rows, model-b one, model-c one. The 2027-01-01 row has replaced
        # model-a's 2026-01-01 row, so that one is left out.
        self.assertEqual(len([line for line in warnings if "[stale]" in line]), 3)
        self.assertNotIn("model-a (row effective 2026-01-01)", "\n".join(warnings))
        # Priced on 2027-02-01, model-a uses its 2027-01-01 row: 1.5 times the earlier total.
        self.assertIn("  cost with bands:       $1.9200", block(out, "example-provider / model-a"))
        self.assertIn("(price row effective 2027-01-01", block(out, "example-provider / model-a")[0])

    def test_jsonl_gives_the_same_report_as_csv(self):
        _, out_jsonl, _ = run("report", JSONL, "--prices", PRICES, "--today", TODAY)
        # Line numbers differ by one: the CSV has a header row, the JSON Lines file has none.
        self.assertIn(
            "  mystery-model: 1 request, no price row for this model (first at line 8)", self.out.splitlines()
        )
        self.assertIn(
            "  mystery-model: 1 request, no price row for this model (first at line 7)", out_jsonl.splitlines()
        )

        def without_file_and_lines(text):
            return [line for line in text.splitlines()[1:] if "(first at line " not in line]

        self.assertEqual(without_file_and_lines(self.out), without_file_and_lines(out_jsonl))

    def test_format_flag_overrides_the_suffix(self):
        with tempfile.TemporaryDirectory() as directory:
            odd = write(directory, "usage.txt", CSV.read_text(encoding="utf-8"))
            self.assertEqual(run("report", odd, "--prices", PRICES, "--today", TODAY)[0], 1)
            code, out, _ = run("report", odd, "--format", "csv", "--prices", PRICES, "--today", TODAY)
        self.assertEqual(code, 0)
        self.assertIn("  cost with bands:       $2.6900", block(out, "TOTAL"))


class Schedule(unittest.TestCase):
    def test_lists_the_scheduled_change_with_its_date(self):
        code, out, err = run("schedule", CSV, "--prices", PRICES, "--today", TODAY)
        self.assertEqual((code, err), (0, ""))
        # Oct 31 to Jan 1 is 30 + 31 + 1 = 62 days.
        self.assertEqual(
            block(out, "2027-01-01")[0], "2027-01-01  example-provider / model-a  (in 62 days)"
        )
        self.assertEqual(
            block(out, "2027-01-01")[1:],
            [
                "  before (row effective 2026-01-01): input $1.00 / $3.00, output $2.00 / $6.00 (lower / upper band)",
                "  after:  input $1.50 / $4.50, output $3.00 / $9.00 (lower / upper band)",
                "  change in lower-band rates: input +50.0%, output +50.0%",
                "  your usage for this model: 3 requests, 600,000 input tokens, 20,000 output tokens",
                "  source: https://example.com/pricing-a (checked 2026-10-31, tier A)",
            ],
        )
        # Only model-a has a later row.
        self.assertEqual(len(re.findall(r"^\d{4}-\d\d-\d\d  ", out, re.MULTILINE)), 1)

    def test_warnings_surface(self):
        _, out, _ = run("schedule", CSV, "--prices", PRICES, "--today", TODAY)
        warnings = block(out, "WARNINGS")
        self.assertEqual(len([line for line in warnings if "[stale]" in line]), 1)
        self.assertEqual(len([line for line in warnings if "[tier_c]" in line]), 1)

    def test_none_once_the_change_has_taken_effect(self):
        code, out, _ = run("schedule", CSV, "--prices", PRICES, "--today", "2027-01-01")
        self.assertEqual(code, 0)
        self.assertIn(
            "  none: no row in the price table takes effect after today for the models it could check.",
            block(out, "SCHEDULED"),
        )

    def test_a_provider_column_limits_the_match_to_that_provider(self):
        def price(provider):
            return (
                f'[[price]]\nprovider = "{provider}"\nmodel = "m"\neffective_from = 2027-01-01\n'
                "input_per_mtok = 1\noutput_per_mtok = 2\n"
                'source_url = "https://example.com/p"\nas_of = 2026-10-31\ntier = "A"\n'
            )

        with tempfile.TemporaryDirectory() as directory:
            prices = write(directory, "p.toml", "schema_version = 1\n" + price("p1") + price("p2"))
            named = write(directory, "named.csv", "provider,model,input_tokens,output_tokens\np1,m,1,1\n")
            bare = write(directory, "bare.csv", "model,input_tokens,output_tokens\nm,1,1\n")
            _, out_named, _ = run("schedule", named, "--prices", prices, "--today", TODAY)
            _, out_bare, _ = run("schedule", bare, "--prices", prices, "--today", TODAY)
        self.assertIn("2027-01-01  p1 / m", out_named)
        self.assertNotIn("p2 / m", out_named)
        # Without a provider column the model name matches both providers' rows.
        self.assertIn("2027-01-01  p1 / m", out_bare)
        self.assertIn("2027-01-01  p2 / m", out_bare)

    def test_ignores_models_not_in_the_export(self):
        with tempfile.TemporaryDirectory() as directory:
            usage = write(directory, "u.csv", "model,input_tokens,output_tokens\nmodel-b,10,10\n")
            _, out, _ = run("schedule", usage, "--prices", PRICES, "--today", TODAY)
        self.assertIn("none", block(out, "SCHEDULED")[1])


class Reprice(unittest.TestCase):
    def setUp(self):
        self.code, self.out, self.err = run(
            "reprice", CSV, "--prices", PRICES, "--today", TODAY, "--on", "2027-01-01"
        )

    def test_runs_cleanly(self):
        self.assertEqual((self.code, self.err), (0, ""))

    def test_by_model(self):
        lines = block(self.out, "COST BY MODEL")
        self.assertIn(
            "  example-provider / model-a: now $1.2800, then $1.9200, change +$0.6400 (+50.0%)", lines
        )
        self.assertIn(
            "  example-provider / model-b: now $0.6500, then $0.6500, change +$0.0000 (+0.0%)", lines
        )
        self.assertIn(
            "  other-provider / model-c: now $0.7600, then $0.7600, change +$0.0000 (+0.0%)", lines
        )

    def test_total(self):
        self.assertEqual(
            block(self.out, "TOTAL"),
            [
                "TOTAL (priced requests only)",
                "  now:    $2.6900",
                "  then:   $3.3300",
                "  change: +$0.6400 (+23.8%)",
            ],
        )

    def test_unpriced_request_listed_for_both_dates(self):
        line = "  mystery-model: 1 request, no price row for this model (first at line 8)"
        self.assertIn(line, block(self.out, "UNPRICED ON 2026-10-31"))
        self.assertIn(line, block(self.out, "UNPRICED ON 2027-01-01"))
        self.assertNotIn("priced on only one", self.out)

    def test_warnings_surface(self):
        warnings = block(self.out, "WARNINGS")
        self.assertEqual(len([line for line in warnings if "[stale]" in line]), 1)
        self.assertEqual(len([line for line in warnings if "[tier_c]" in line]), 1)

    def test_a_model_priced_on_only_one_date_is_flagged(self):
        prices = (
            "schema_version = 1\n"
            "[[price]]\n"
            'provider = "p"\nmodel = "m"\neffective_from = 2027-01-01\n'
            "input_per_mtok = 1\noutput_per_mtok = 2\n"
            'source_url = "https://example.com/p"\nas_of = 2026-10-31\ntier = "A"\n'
        )
        with tempfile.TemporaryDirectory() as directory:
            prices_file = write(directory, "p.toml", prices)
            usage = write(directory, "u.csv", "model,input_tokens,output_tokens\nm,1000000,1000000\n")
            code, out, _ = run("reprice", usage, "--prices", prices_file, "--today", TODAY, "--on", "2027-01-01")
        self.assertEqual(code, 0)
        self.assertIn("  p / m: not priced now; no comparison", out)
        self.assertIn("WARNING: some requests are priced on only one of the two dates", out)
        self.assertIn(
            "  m: 1 request, every price row for this model takes effect after the pricing date (first at line 2)",
            block(out, "UNPRICED ON 2026-10-31"),
        )
        # 1,000,000 x 1 + 1,000,000 x 2 = $3.00 on the later date.
        self.assertIn("  then:   $3.0000", out)


class ReplacedRowWarnings(unittest.TestCase):
    """A row that a later row has replaced by --today raises no stale warning, except in
    reprice when it is the row in force on --on. Tier C warnings are not affected.

    Table: p / m has a row effective 2026-01-01, checked 2026-09-01 (60 days old on
    2026-10-31), and a later row checked 2026-10-31.
    """

    OLD = "p / m (row effective 2026-01-01) [stale]"

    def warnings(self, command, *extra, later="2026-10-01", old_tier="A"):
        first = price_table(effective_from="2026-01-01", as_of="2026-09-01", tier=old_tier)
        second = price_table(effective_from=later, as_of="2026-10-31")
        table = first + second.replace("schema_version = 1\n", "")
        with tempfile.TemporaryDirectory() as directory:
            prices = write(directory, "p.toml", table)
            usage = write(directory, "u.csv", "model,input_tokens,output_tokens\nm,1,1\n")
            code, out, err = run(command, usage, "--prices", prices, "--today", TODAY, *extra)
        self.assertEqual((code, err), (0, ""))
        return "\n".join(block(out, "WARNINGS"))

    def test_report_and_schedule_skip_a_replaced_row(self):
        for command in ("report", "schedule"):
            with self.subTest(command=command):
                self.assertEqual(self.warnings(command), "WARNINGS\n  none")

    def test_a_row_still_in_force_warns_while_the_later_row_is_in_the_future(self):
        for command in ("report", "schedule"):
            with self.subTest(command=command):
                self.assertIn(self.OLD, self.warnings(command, later="2027-01-01"))

    def test_reprice_on_a_future_date_skips_a_replaced_row(self):
        self.assertEqual(self.warnings("reprice", "--on", "2027-01-01"), "WARNINGS\n  none")

    def test_reprice_warns_about_a_replaced_row_that_prices_the_on_date(self):
        self.assertIn(self.OLD, self.warnings("reprice", "--on", "2026-09-30"))

    def test_reprice_skips_it_when_the_later_row_prices_the_on_date(self):
        self.assertEqual(self.warnings("reprice", "--on", "2026-10-01"), "WARNINGS\n  none")

    def test_a_replaced_tier_c_row_still_raises_its_tier_warning(self):
        text = self.warnings("report", old_tier="C")
        self.assertIn("p / m (row effective 2026-01-01) [tier_c]", text)
        self.assertNotIn("[stale]", text)


class BadInput(unittest.TestCase):
    def test_missing_price_file(self):
        code, out, err = run("report", CSV, "--prices", FIXTURES / "nope.toml", "--today", TODAY)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("nope.toml", err)
        self.assertIn("cannot use", err)

    def test_invalid_price_table_lists_the_problem(self):
        with tempfile.TemporaryDirectory() as directory:
            bad = write(directory, "p.toml", "schema_version = 2\n")
            code, out, err = run("report", CSV, "--prices", bad, "--today", TODAY)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("schema_version must be 1", err)

    def test_missing_usage_file(self):
        code, out, err = run("report", FIXTURES / "nope.csv", "--prices", PRICES, "--today", TODAY)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("nope.csv", err)

    def test_invalid_usage_lists_the_problem(self):
        with tempfile.TemporaryDirectory() as directory:
            bad = write(directory, "u.csv", "model,input_tokens\nm,1\n")
            code, out, err = run("report", bad, "--prices", PRICES, "--today", TODAY)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("missing required column 'output_tokens'", err)

    def test_unknown_usage_suffix(self):
        with tempfile.TemporaryDirectory() as directory:
            odd = write(directory, "u.txt", "x")
            code, _, err = run("report", odd, "--prices", PRICES, "--today", TODAY)
        self.assertEqual(code, 1)
        self.assertIn("cannot tell the format", err)

    def test_command_line_mistakes_exit_2(self):
        self.assertEqual(run()[0], 2)  # no command
        self.assertEqual(run("report", CSV, "--today", "2026-13-01")[0], 2)  # not a date
        self.assertEqual(run("reprice", CSV, "--prices", PRICES)[0], 2)  # --on is required
        self.assertEqual(run("report")[0], 2)  # no usage file

    def test_a_price_checked_after_today_is_rejected(self):
        # The fixture rows say they were checked on 2026-10-31, so 2026-10-30 is "before".
        code, _, err = run("report", CSV, "--prices", PRICES, "--today", "2026-10-30")
        self.assertEqual(code, 1)
        self.assertIn("is in the future", err)


class FutureCheckDateHint(unittest.TestCase):
    """Review 1, finding 10: when every problem is a price checked after the date in use, say what to do."""

    def test_the_bundled_table_with_an_early_today_gets_a_hint(self):
        code, out, err = run("report", SEED_USAGE, "--today", "2020-01-01")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("error: cannot use bundled seed prices"), err)
        self.assertIn("is in the future", err)
        self.assertIn("hint: every problem above is a price checked after 2020-01-01, the date in use.", err)
        self.assertIn("If you passed --today, use a later date; if not, check this computer's date.", err)

    def test_a_price_file_gets_the_same_hint(self):
        code, _, err = run("report", CSV, "--prices", PRICES, "--today", "2026-10-30")
        self.assertEqual(code, 1)
        self.assertIn("hint: every problem above is a price checked after 2026-10-30", err)

    def test_no_hint_when_a_problem_is_something_else(self):
        with tempfile.TemporaryDirectory() as directory:
            text = price_table(as_of="2999-01-01", tier="Z")
            code, _, err = run("report", CSV, "--prices", write(directory, "p.toml", text), "--today", TODAY)
        self.assertEqual(code, 1)
        self.assertIn("is in the future", err)
        self.assertIn("tier", err)
        self.assertNotIn("hint:", err)

    def test_no_hint_for_other_errors_or_on_success(self):
        with tempfile.TemporaryDirectory() as directory:
            bad = write(directory, "p.toml", "schema_version = 2\n")
            _, _, err = run("report", CSV, "--prices", bad, "--today", TODAY)
            self.assertNotIn("hint:", err)
            usage = write(directory, "u.csv", "model,input_tokens\nm,1\n")
            _, _, err = run("report", usage, "--prices", PRICES, "--today", TODAY)
            self.assertNotIn("hint:", err)
        code, _, err = run("report", CSV, "--prices", PRICES, "--today", TODAY)
        self.assertEqual((code, err), (0, ""))

    def test_the_hint_is_plain_ascii(self):
        _, _, err = run("report", CSV, "--prices", PRICES, "--today", "2026-10-30")
        self.assertTrue(plain(err), err)


class UnpricedGrouping(unittest.TestCase):
    """Unpriced requests are listed once per provider, model, and reason, with a count.

    Each test builds a small CSV (header on line 1) and counts the requests by hand in a comment.
    """

    PRICES = (
        "schema_version = 1\n"
        "[[price]]\n"
        'provider = "p1"\nmodel = "dup"\neffective_from = 2026-10-31\n'
        "input_per_mtok = 1\noutput_per_mtok = 2\n"
        'source_url = "https://example.com/p"\nas_of = 2026-10-31\ntier = "A"\n'
        "[[price]]\n"
        'provider = "p2"\nmodel = "dup"\neffective_from = 2026-10-31\n'
        "input_per_mtok = 1\noutput_per_mtok = 2\n"
        'source_url = "https://example.com/p"\nas_of = 2026-10-31\ntier = "A"\n'
    )

    def run_usage(self, usage_text, command="report", *extra):
        with tempfile.TemporaryDirectory() as directory:
            prices = write(directory, "p.toml", self.PRICES)
            usage = write(directory, "u.csv", usage_text)
            return run(command, usage, "--prices", prices, "--today", TODAY, *extra)

    def test_counts_order_and_first_line(self):
        # Lines 2, 4, 5 are "ghost" (3 requests); line 3 is "spook" (1); the order is by
        # count, highest first.
        usage = "model,input_tokens,output_tokens\nghost,1,1\nspook,1,1\nghost,1,1\nghost,1,1\n"
        code, out, _ = self.run_usage(usage)
        self.assertEqual(code, 0)
        self.assertEqual(
            block(out, "UNPRICED"),
            [
                "UNPRICED REQUESTS (not in any total)",
                "  ghost: 3 requests, no price row for this model (first at line 2)",
                "  spook: 1 request, no price row for this model (first at line 3)",
            ],
        )
        self.assertIn("Requests: 4 read, 0 priced, 4 unpriced", out)

    def test_same_model_under_two_providers_is_two_lines(self):
        usage = "provider,model,input_tokens,output_tokens\na,ghost,1,1\nb,ghost,1,1\na,ghost,1,1\n"
        _, out, _ = self.run_usage(usage)
        self.assertEqual(
            block(out, "UNPRICED")[1:],
            [
                "  a / ghost: 2 requests, no price row for this model (first at line 2)",
                "  b / ghost: 1 request, no price row for this model (first at line 3)",
            ],
        )

    def test_a_different_reason_is_a_separate_line(self):
        # "dup" is under p1 and p2, so a record without a provider is ambiguous, while
        # "ghost" has no price row at all.
        usage = "model,input_tokens,output_tokens\ndup,1,1\nghost,1,1\ndup,1,1\n"
        _, out, _ = self.run_usage(usage)
        lines = block(out, "UNPRICED")[1:]
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("  dup: 2 requests, model appears under more than one provider"))
        self.assertTrue(lines[0].endswith("(first at line 2)"))
        self.assertEqual(lines[1], "  ghost: 1 request, no price row for this model (first at line 3)")

    def test_a_thousand_requests_print_one_line(self):
        usage = "model,input_tokens,output_tokens\n" + "ghost,1,1\n" * 1000
        _, out, _ = self.run_usage(usage)
        self.assertEqual(
            block(out, "UNPRICED"),
            [
                "UNPRICED REQUESTS (not in any total)",
                "  ghost: 1,000 requests, no price row for this model (first at line 2)",
            ],
        )
        self.assertNotIn("line 3", out)

    def test_reprice_groups_for_both_dates(self):
        usage = "model,input_tokens,output_tokens\nghost,1,1\nghost,1,1\n"
        _, out, _ = self.run_usage(usage, "reprice", "--on", "2027-01-01")
        line = "  ghost: 2 requests, no price row for this model (first at line 2)"
        self.assertIn(line, block(out, "UNPRICED ON 2026-10-31"))
        self.assertIn(line, block(out, "UNPRICED ON 2027-01-01"))


class SeedPrices(unittest.TestCase):
    """The bundled src/aicost/data/prices.toml works through the commands. No dollar values are asserted,
    because they change whenever the seed prices are re-checked."""

    def test_report_runs_on_the_seed_prices(self):
        code, out, err = run("report", SEED_USAGE, "--prices", SEED_PRICES, "--today", SEED_TODAY)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Requests: 3 read, 3 priced, 0 unpriced", out)
        self.assertIn("anthropic / claude-haiku-5-5", out)
        self.assertIn("google / gemini-3.8-flash", out)
        self.assertNotIn("[stale]", out)

    def test_schedule_finds_the_january_1_2027_change(self):
        code, out, _ = run("schedule", SEED_USAGE, "--prices", SEED_PRICES, "--today", SEED_TODAY)
        self.assertEqual(code, 0)
        self.assertIn("2027-01-01  google / gemini-3.8-flash  (in 31 days)", out)

    def test_reprice_runs_on_the_seed_prices(self):
        code, out, err = run(
            "reprice", SEED_USAGE, "--prices", SEED_PRICES, "--today", SEED_TODAY, "--on", "2027-01-01"
        )
        self.assertEqual((code, err), (0, ""))
        self.assertIn("google / gemini-3.8-flash: now", out)


class ReadmeExample(unittest.TestCase):
    """Review 5, finding 1: the command shown in the README must run, and its quoted output must be real.

    The example is the first fenced block in README.md whose first line starts with "$ aicost". Its
    file name seed_usage.csv is read from tests/fixtures. The block is trimmed, so each quoted line
    only has to appear in the real output, in the same order, not be the whole output. If the seed
    rows' as_of date moves past the example's --today date, the command fails and so does this test.
    """

    README = Path(__file__).resolve().parents[1] / "README.md"

    def example(self):
        lines = self.README.read_text(encoding="utf-8").splitlines()
        start = next(
            (i for i, line in enumerate(lines) if line.startswith("```") and i + 1 < len(lines)
             and lines[i + 1].startswith("$ aicost ")),
            None,
        )
        self.assertIsNotNone(start, "no fenced block starting with '$ aicost ' in README.md")
        end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("```"))
        return lines[start + 1], [line.rstrip() for line in lines[start + 2 : end] if line.strip()]

    def test_the_command_runs_and_every_quoted_line_is_in_the_real_output_in_order(self):
        command, quoted = self.example()
        argv = shlex.split(command[2:])
        self.assertEqual(argv[0], "aicost")
        argv = [str(SEED_USAGE) if Path(arg).name == "seed_usage.csv" else arg for arg in argv[1:]]
        self.assertIn(str(SEED_USAGE), argv, "the README example does not name seed_usage.csv")
        self.assertTrue(quoted, "the README example quotes no output")
        code, out, err = run(*argv)
        self.assertEqual((code, err), (0, ""))
        real = iter(line.rstrip() for line in out.splitlines())
        for line in quoted:
            self.assertTrue(any(line == candidate for candidate in real), f"not in the output, in order: {line!r}")


class DefaultPrices(unittest.TestCase):
    """Without --prices the seed table bundled in the package is used, from any folder."""

    def test_no_prices_flag_uses_the_bundled_table(self):
        code, out, err = run("report", SEED_USAGE, "--today", SEED_TODAY)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Prices: bundled seed prices (aicost/data/prices.toml)", out)
        self.assertIn("Requests: 3 read, 3 priced, 0 unpriced", out)

    def test_bundled_table_matches_the_explicit_file(self):
        _, bundled, _ = run("report", SEED_USAGE, "--today", SEED_TODAY)
        _, explicit, _ = run("report", SEED_USAGE, "--prices", SEED_PRICES, "--today", SEED_TODAY)
        self.assertEqual(bundled.splitlines()[2:], explicit.splitlines()[2:])

    def test_works_from_an_unrelated_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            done = subprocess.run(
                [sys.executable, "-m", "aicost.cli", "schedule", str(SEED_USAGE), "--today", SEED_TODAY],
                capture_output=True,
                text=True,
                encoding="utf-8",
                cwd=directory,
            )
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("2027-01-01  google / gemini-3.8-flash", done.stdout)


class Subprocess(unittest.TestCase):
    def test_module_runs_as_a_program(self):
        done = subprocess.run(
            [sys.executable, "-m", "aicost.cli", "report", str(CSV), "--prices", str(PRICES), "--today", TODAY],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("cost with bands:       $2.6900", done.stdout)


def toml_text(text):
    """TOML basic-string body for `text`: control and non-ASCII characters become \\uXXXX escapes."""
    return "".join(f"\\u{ord(c):04x}" if not " " <= c <= "~" or c in '"\\' else c for c in text)


def price_table(provider="p", model="m", effective_from="2026-01-01", input_rate="1", output_rate="1",
                url="https://example.com/p", as_of="2026-10-31", tier="A", extra=""):
    """One-row TOML price table. Text values are real strings; they are escaped for TOML here."""
    return (
        "schema_version = 1\n[[price]]\n"
        f'provider = "{toml_text(provider)}"\nmodel = "{toml_text(model)}"\n'
        f"effective_from = {effective_from}\ninput_per_mtok = {input_rate}\noutput_per_mtok = {output_rate}\n"
        f'source_url = "{toml_text(url)}"\nas_of = {as_of}\ntier = "{tier}"\n{extra}'
    )


def plain(text):
    """True when the text holds only printable ASCII and newlines (what a terminal can show safely)."""
    return all(c == "\n" or " " <= c <= "~" for c in text)


class FileProblemsAreReportedNotRaised(unittest.TestCase):
    """Review 1, finding 1: a bad input file is `error: cannot use ...` and exit code 1, no traceback."""

    def check(self, code, out, err, fragment):
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("error: cannot use "), err)
        self.assertIn(fragment, err)
        self.assertNotIn("Traceback", err)

    def test_a_price_file_that_is_not_utf8(self):
        with tempfile.TemporaryDirectory() as directory:
            bad = Path(directory) / "p.toml"
            bad.write_bytes(b"schema_version = 1\n# caf\xe9\n")
            self.check(*run("report", CSV, "--prices", bad, "--today", TODAY), "not valid UTF-8")

    def test_a_price_file_with_a_byte_order_mark_is_read(self):
        with tempfile.TemporaryDirectory() as directory:
            bom = Path(directory) / "p.toml"
            bom.write_bytes(b"\xef\xbb\xbf" + PRICES.read_bytes())
            code, out, err = run("report", CSV, "--prices", bom, "--today", TODAY)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Requests: 7 read, 6 priced, 1 unpriced", out)

    def test_an_integer_with_thousands_of_digits_in_csv(self):
        with tempfile.TemporaryDirectory() as directory:
            huge = write(directory, "u.csv", "model,input_tokens,output_tokens\nm,1,1\nm," + "9" * 5000 + ",1\n")
            code, out, err = run("report", huge, "--prices", PRICES, "--today", TODAY)
        self.check(code, out, err, "line 3: input_tokens is too large")

    def test_an_integer_with_thousands_of_digits_in_jsonl(self):
        line = '{"model": "m", "input_tokens": 1, "output_tokens": ' + "9" * 5000 + "}\n"
        with tempfile.TemporaryDirectory() as directory:
            huge = write(directory, "u.jsonl", line)
            code, out, err = run("report", huge, "--prices", PRICES, "--today", TODAY)
        self.check(code, out, err, "line 1: output_tokens is too large")

    def test_deeply_nested_json(self):
        with tempfile.TemporaryDirectory() as directory:
            deep = write(directory, "u.jsonl", "[" * 200_000 + "\n")
            code, out, err = run("report", deep, "--prices", PRICES, "--today", TODAY)
        self.check(code, out, err, "line 1: JSON is nested too deeply")

    def test_a_rate_that_would_overflow_the_arithmetic(self):
        with tempfile.TemporaryDirectory() as directory:
            prices = write(directory, "p.toml", price_table(input_rate="1e999999999"))
            usage = write(directory, "u.csv", "model,input_tokens,output_tokens\nm,1000,1\n")
            code, out, err = run("report", usage, "--prices", prices, "--today", TODAY)
        self.check(code, out, err, "input_per_mtok must be at most 1,000,000")

    def test_an_exponent_too_large_to_read(self):
        # Review 5, finding 2: Decimal raises InvalidOperation, which is not a ValueError.
        usage_text = "model,input_tokens,output_tokens\nm,1000,1\n"
        for value in ("1e1000000000000000000000", "1e-1000000000000000000000"):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as directory:
                prices = write(directory, "p.toml", price_table(input_rate=value))
                usage = write(directory, "u.csv", usage_text)
                code, out, err = run("report", usage, "--prices", prices, "--today", SEED_TODAY)
                self.check(code, out, err, "a value could not be read")

    def test_a_large_but_legal_exponent_is_still_a_rate_problem(self):
        with tempfile.TemporaryDirectory() as directory:
            prices = write(directory, "p.toml", price_table(input_rate="1e999999999999999999"))
            usage = write(directory, "u.csv", "model,input_tokens,output_tokens\nm,1000,1\n")
            code, out, err = run("report", usage, "--prices", prices, "--today", SEED_TODAY)
        self.check(code, out, err, "input_per_mtok must be at most 1,000,000 dollars per million tokens")

    def test_the_largest_allowed_rate_and_count_price_without_overflow(self):
        with tempfile.TemporaryDirectory() as directory:
            prices = write(directory, "p.toml", price_table(input_rate="1000000", output_rate="1000000"))
            usage = write(directory, "u.csv", f"model,input_tokens,output_tokens\nm,{10**15},{10**15}\n")
            code, out, err = run("report", usage, "--prices", prices, "--today", TODAY)
        self.assertEqual((code, err), (0, ""))
        # 10^15 tokens x $1,000,000 per million = $10^15 each for input and output.
        self.assertIn("$2,000,000,000,000,000.0000", out)


class TinyRatesAndNames(unittest.TestCase):
    """Review 1 (2026-12-02), A1-1 and A1-5."""

    USAGE = "model,input_tokens,output_tokens\nm,1000,1\n"
    LATER = (
        "[[price]]\nprovider = \"p\"\nmodel = \"m\"\neffective_from = 2027-01-01\n"
        "input_per_mtok = 1000000\noutput_per_mtok = 1\n"
        'source_url = "https://example.com/p"\nas_of = 2026-10-31\ntier = "A"\n'
    )

    def check(self, command, prices_text, fragment):
        with tempfile.TemporaryDirectory() as directory:
            prices = write(directory, "p.toml", prices_text)
            usage = write(directory, "u.csv", self.USAGE)
            code, out, err = run(command, usage, "--prices", prices, "--today", TODAY)
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("error: cannot use "), err)
        self.assertIn(fragment, err)
        self.assertNotIn("Traceback", err)

    def test_a_rate_far_below_any_price_is_refused_in_every_command(self):
        # With the old code `schedule` died with decimal.Overflow and `report` printed a rate of
        # about a million digits.
        text = price_table(input_rate="1e-999999") + self.LATER
        for command in ("report", "schedule"):
            with self.subTest(command=command):
                self.check(command, text, "input_per_mtok must be 0 or at least 0.000001")

    def test_a_provider_or_model_with_spaces_is_refused_not_silently_unpriced(self):
        for field in ("provider", "model"):
            kwargs = {field: "x "}
            with self.subTest(field=field):
                self.check("report", price_table(**kwargs), f"{field} must not start or end with whitespace")

    def test_a_percent_change_that_overflows_prints_n_a(self):
        # The floor keeps this out of reach from a file; the guard keeps it harmless if it is not.
        from aicost.cli import _change, _change_text

        tiny, big = Decimal("1E-999999"), Decimal(1_000_000)
        self.assertEqual(_change(tiny, big), "n/a")
        self.assertEqual(_change_text(tiny, big), "+$1,000,000.0000 (n/a)")
        self.assertEqual(_change(Decimal(2), Decimal(3)), "+50.0%")


class UntrustedTextIsEscaped(unittest.TestCase):
    """Review 1, findings 2 and 3: file text reaches the terminal only as printable ASCII."""

    NAME = "RED\x1b[31m\x1b]0;pwned\x07\u00e9\u8a9e"
    SHOWN = "RED\\x1b[31m\\x1b]0;pwned\\x07\\xe9\\u8a9e"
    URL = "https://example.com/\x1b[2J"
    URL_SHOWN = "https://example.com/\\x1b[2J"

    def test_an_unpriced_model_name_in_report_and_reprice(self):
        with tempfile.TemporaryDirectory() as directory:
            usage = write(
                directory, "u.csv",
                f'provider,model,input_tokens,output_tokens\npr\x1bov,"{self.NAME}",1,1\n',
            )
            for argv in (("report",), ("reprice", "--on", "2027-01-01")):
                with self.subTest(argv=argv):
                    code, out, err = run(argv[0], usage, "--prices", PRICES, "--today", TODAY, *argv[1:])
                    self.assertEqual((code, err), (0, ""))
                    self.assertTrue(plain(out), out)
                    self.assertIn("pr\\x1bov / " + self.SHOWN, out)

    def test_provider_and_model_in_warnings_and_labels(self):
        first = price_table(provider=self.NAME, model=self.NAME, tier="C", as_of="2026-01-01", url=self.URL)
        second = price_table(provider=self.NAME, model=self.NAME, effective_from="2027-01-01",
                             tier="C", as_of="2026-01-01", url=self.URL)
        table = first + second.replace("schema_version = 1\n", "")
        with tempfile.TemporaryDirectory() as directory:
            prices = write(directory, "p.toml", table)
            usage = write(directory, "u.csv", f'model,input_tokens,output_tokens\n"{self.NAME}",1,1\n')
            for command in ("report", "schedule", "reprice"):
                with self.subTest(command=command):
                    argv = [command, usage, "--prices", prices, "--today", TODAY]
                    if command == "reprice":
                        argv += ["--on", "2027-02-01"]
                    code, out, err = run(*argv)
                    self.assertEqual((code, err), (0, ""))
                    self.assertTrue(plain(out), out)
                    self.assertIn(self.SHOWN + " / " + self.SHOWN, out)
                    self.assertIn("[stale]", out)  # the warning line carries the source URL
                    self.assertIn(self.URL_SHOWN, out)

    def test_problems_in_a_price_file_are_escaped_on_standard_error(self):
        bad = price_table(provider=self.NAME, model="m", tier="Z", extra='"k\\u001b[2J\\u8a9e" = 1\n')
        with tempfile.TemporaryDirectory() as directory:
            prices = write(directory, "p.toml", bad)
            code, out, err = run("report", CSV, "--prices", prices, "--today", TODAY)
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(plain(err), err)
        self.assertIn(self.SHOWN, err)
        self.assertIn("unknown key 'k\\x1b[2J\\u8a9e'", err)

    def test_problems_in_a_usage_file_are_escaped_on_standard_error(self):
        with tempfile.TemporaryDirectory() as directory:
            usage = write(directory, "u.csv", "model,input_tokens,output_tokens\nm,\x1b]0;x\x07\u8a9e,1\n")
            code, out, err = run("report", usage, "--prices", PRICES, "--today", TODAY)
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(plain(err), err)
        self.assertIn("\\x1b]0;x\\x07\\u8a9e", err)

    def test_a_file_name_with_non_ascii_characters_is_escaped(self):
        with tempfile.TemporaryDirectory() as directory:
            usage = write(directory, "us\u00e9\u8a9e.csv", "model,input_tokens,output_tokens\nm,1,1\n")
            code, out, err = run("report", usage, "--prices", PRICES, "--today", TODAY)
            missing = Path(directory) / "n\u00f6pe.csv"
            code2, out2, err2 = run("report", missing, "--prices", PRICES, "--today", TODAY)
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(plain(out), out)
        self.assertIn("us\\xe9\\u8a9e.csv", out)
        self.assertEqual((code2, out2), (1, ""))
        self.assertTrue(plain(err2), err2)
        self.assertIn("n\\xf6pe.csv", err2)

    def test_plain_ascii_names_are_unchanged(self):
        _, out, _ = run("report", CSV, "--prices", PRICES, "--today", TODAY)
        self.assertIn("example-provider / model-a  (price row effective 2026-01-01, tier A)", out)
        # The checkout folder may not be ASCII; the name below it is.
        self.assertIn(f"REPORT: {safe_text(CSV)}", out)
        self.assertIn(str(Path("tests", "fixtures", "cli_usage.csv")), out)

    def test_output_is_ascii_when_standard_output_cannot_hold_other_characters(self):
        """Finding 3: with output redirected to an ASCII-only stream, a non-ASCII name must not crash."""
        with tempfile.TemporaryDirectory() as directory:
            usage = write(directory, "u.csv", "model,input_tokens,output_tokens\ncaf\u00e9 \u8a9e,1,1\n")
            done = subprocess.run(
                [sys.executable, "-m", "aicost.cli", "report", str(usage), "--prices", str(PRICES),
                 "--today", TODAY],
                capture_output=True,
                env={**os.environ, "PYTHONIOENCODING": "ascii:strict"},
            )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stderr, b"")
        self.assertTrue(plain(done.stdout.decode("ascii").replace("\r", "")))
        self.assertIn(b"caf\\xe9 \\u8a9e: 1 request", done.stdout)


class CoverageOfBranchesNeverRun(unittest.TestCase):
    """Lines 178, 225, and 262 of cli.py had no test (review 1, finding 12)."""

    def test_banded_model_with_no_spend_has_no_share(self):
        with tempfile.TemporaryDirectory() as directory:
            usage = write(directory, "u.csv", "model,input_tokens,output_tokens\nmodel-a,0,0\n")
            code, out, err = run("report", usage, "--prices", PRICES, "--today", TODAY)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("  share of spend in the upper band: n/a (no spend)", out)

    def schedule(self, first_rates, second_rates, band_change=False):
        def row(effective_from, rates, threshold):
            return (
                f'[[price]]\nprovider = "p"\nmodel = "m"\neffective_from = {effective_from}\n'
                f'threshold_tokens = {threshold}\nboundary = "under"\napplies_to = "marginal"\n'
                f"input_per_mtok = {rates[0]}\noutput_per_mtok = {rates[1]}\n"
                f"input_per_mtok_above = 9\noutput_per_mtok_above = 9\n"
                'source_url = "https://example.com/p"\nas_of = 2026-10-31\ntier = "A"\n'
            )

        text = "schema_version = 1\n" + row("2026-01-01", first_rates, 100000) + row(
            "2027-01-01", second_rates, 200000 if band_change else 100000
        )
        with tempfile.TemporaryDirectory() as directory:
            prices = write(directory, "p.toml", text)
            usage = write(directory, "u.csv", "model,input_tokens,output_tokens\nm,1,1\n")
            code, out, err = run("schedule", usage, "--prices", prices, "--today", TODAY)
        self.assertEqual((code, err), (0, ""))
        return out

    def test_a_rate_that_goes_from_zero_to_non_zero(self):
        out = self.schedule((0, 0), (1, 0))
        self.assertIn("change in lower-band rates: input new non-zero rate, output n/a", out)

    def test_a_band_rule_that_changes(self):
        out = self.schedule((1, 1), (1, 1), band_change=True)
        self.assertIn("the band rule itself changes; compare the two rows in the price table", out)
        self.assertNotIn("the band rule itself changes", self.schedule((1, 1), (2, 2)))


if __name__ == "__main__":
    unittest.main()
