"""Code review 7 of 2026-12-03, command-line finding L1: a price file's size and dots are bounded."""

import contextlib
import datetime
import io
import tempfile
import tracemalloc
import unittest
from pathlib import Path
from unittest import mock

import aicost
from aicost.cli import main
from aicost.core import PriceTableError, load_price_table, loader, parse_price_table

TODAY = datetime.date(2026, 10, 31)
MAX_BYTES = 2_000_000
MAX_DOTS = 50_000
TABLE = (
    'schema_version = 1\n[[price]]\nprovider = "p"\nmodel = "m"\neffective_from = 2026-01-01\n'
    "input_per_mtok = 1\noutput_per_mtok = 1\n"
    'source_url = "https://example.com/p"\nas_of = 2026-10-31\ntier = "A"\n'
)


def with_dots(total):
    """A valid table holding exactly `total` dots, the added ones in comments."""
    missing = total - TABLE.count(".")
    full, rest = divmod(missing, 100)
    return TABLE + ("#" + "." * 100 + "\n") * full + "#" + "." * rest + "\n"


def of_length(length):
    """A valid ASCII table of exactly `length` characters (and bytes)."""
    missing = length - len(TABLE)
    full, rest = divmod(missing, 100)
    return TABLE + ("#" + "x" * 98 + "\n") * full + "#" * rest


class PriceFileLimits(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def file(self, data):
        path = self.directory / "p.toml"
        path.write_bytes(data)
        return path

    def refused(self, call, *arguments):
        """The one problem reported, with the TOML parser never reached."""
        with mock.patch.object(loader.tomllib, "loads", side_effect=AssertionError("parsed")):
            with self.assertRaises(PriceTableError) as raised:
                call(*arguments, TODAY)
        (problem,) = raised.exception.problems
        return problem

    def test_the_reported_file_is_refused_before_it_is_parsed(self):
        # Many different dotted keys, each within the limit for one line: 1,400 times the file's
        # size in memory.
        a = ".a" * 199
        text = f"[h{a}]\n" + "".join(f"k{i}{a} = 1\n" for i in range(2000))
        self.assertIn("more than 50,000 dots", self.refused(parse_price_table, text))

    def test_the_dot_limit(self):
        self.assertEqual(len(parse_price_table(with_dots(MAX_DOTS), TODAY)), 1)
        problem = self.refused(parse_price_table, with_dots(MAX_DOTS + 1))
        self.assertIn("more than 50,000 dots", problem)

    def test_the_size_limit_for_a_file(self):
        self.assertEqual(len(load_price_table(self.file(of_length(MAX_BYTES).encode()), TODAY)), 1)
        problem = self.refused(load_price_table, self.file(of_length(MAX_BYTES + 1).encode()))
        self.assertEqual(problem, "larger than 2,000,000 bytes, too large to read as a price table")

    def test_the_size_limit_counts_bytes_of_the_file(self):
        # Fewer than 2,000,000 characters, more than 2,000,000 bytes.
        data = (TABLE + "#" + "é" * 1_000_000 + "\n").encode("utf-8")
        self.assertIn("larger than 2,000,000 bytes", self.refused(load_price_table, self.file(data)))

    def test_the_size_limit_for_text(self):
        self.assertEqual(len(parse_price_table(of_length(MAX_BYTES), TODAY)), 1)
        problem = self.refused(parse_price_table, of_length(MAX_BYTES + 1))
        self.assertIn("more than 2,000,000 characters", problem)

    def test_a_very_large_file_is_not_read_into_memory(self):
        path = self.file(b"#\n" * 10_000_000)
        tracemalloc.start()
        try:
            self.refused(load_price_table, path)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 3 * MAX_BYTES)

    def test_line_endings_are_read_as_before(self):
        for name, ending in (("LF", "\n"), ("CRLF", "\r\n"), ("CR", "\r")):
            for mark in (b"", b"\xef\xbb\xbf"):
                with self.subTest(name=name, mark=mark):
                    data = mark + TABLE.replace("\n", ending).encode("utf-8")
                    self.assertEqual(len(load_price_table(self.file(data), TODAY)), 1)
        # A line ending inside a multi-line string arrives as a single newline.
        data = TABLE.replace("\n", "\r\n") + 'notes = """one\r\ntwo\rthree"""\r\n'
        (row,) = load_price_table(self.file(data.encode("utf-8")), TODAY)
        self.assertEqual(row.notes, "one\ntwo\nthree")

    def test_the_shipped_table_is_far_inside_both_limits(self):
        data = (Path(aicost.__file__).parent / "data" / "prices.toml").read_bytes()
        self.assertLess(len(data) * 20, MAX_BYTES)
        self.assertLess(data.count(b".") * 20, MAX_DOTS)

    def test_the_command_says_it_in_one_line(self):
        usage = self.directory / "u.csv"
        usage.write_text("model,input_tokens,output_tokens\nm,1,1\n", encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["report", str(usage), "--prices", str(self.file(b"#\n" * 1_000_001)),
                         "--today", "2026-10-31"])
        self.assertEqual((code, out.getvalue()), (1, ""))
        self.assertIn("larger than 2,000,000 bytes", err.getvalue())


if __name__ == "__main__":
    unittest.main()
