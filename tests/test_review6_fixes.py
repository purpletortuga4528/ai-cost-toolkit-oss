"""Code review 6 of 2026-12-02, command-line findings L1 and L2."""

import contextlib
import errno
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import aicost
from aicost.cli import main

TODAY = "2026-10-31"
PRICES = (
    'schema_version = 1\n[[price]]\nprovider = "p"\nmodel = "m"\neffective_from = 2026-01-01\n'
    "input_per_mtok = 1\noutput_per_mtok = 1\n"
    'source_url = "https://example.com/p"\nas_of = 2026-10-31\ntier = "A"\n'
)
HEADER = "model,input_tokens,output_tokens\n"
SAID = "error: the output could not be written: "


class ClosedOutput(unittest.TestCase):
    """A reader that stops early (`aicost report big.csv | head -1`) is not a crash, and is not
    the exit code that means a file cannot be used."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        (self.directory / "p.toml").write_text(PRICES, encoding="utf-8")
        # Many models that are not in the table: a long listing.
        long_list = HEADER + "".join(f"model-{n},1,1\n" for n in range(20_000))
        (self.directory / "long.csv").write_text(long_list, encoding="utf-8")
        (self.directory / "short.csv").write_text(HEADER + "m,1,1\n", encoding="utf-8")

    def closed_after(self, lines, arguments, stderr=subprocess.PIPE):
        """Run the command, read `lines` lines, close the pipe, and return (exit code, stderr)."""
        env = dict(os.environ, PYTHONPATH=str(Path(aicost.__file__).resolve().parents[1]))
        with subprocess.Popen(
            [sys.executable, "-B", "-m", "aicost.cli", *arguments],
            cwd=self.directory, env=env, stdout=subprocess.PIPE, stderr=stderr,
        ) as process:
            for _ in range(lines):
                process.stdout.readline()
            process.stdout.close()
            said = b"" if process.stderr is None else process.stderr.read()
            return process.wait(timeout=60), said.decode("ascii")

    def check(self, code, said):
        self.assertEqual(code, 3, said)
        self.assertEqual(len(said.splitlines()), 1, said)
        self.assertTrue(said.startswith(SAID), said)

    def test_a_pipe_closed_part_way_through_each_command(self):
        for command in (["report"], ["schedule"], ["reprice", "--on", "2027-01-01"]):
            arguments = [command[0], "long.csv", "--prices", "p.toml", "--today", TODAY, *command[1:]]
            with self.subTest(command=command[0]):
                self.check(*self.closed_after(1, arguments))

    def test_a_pipe_closed_before_a_short_output_is_written(self):
        # The whole output waits in a buffer, so the failure appears only when it is flushed.
        self.check(*self.closed_after(0, ["report", "short.csv", "--prices", "p.toml", "--today", TODAY]))

    def test_help_into_a_closed_pipe(self):
        self.check(*self.closed_after(0, ["--help"]))

    def test_both_streams_into_the_closed_pipe(self):
        code, _ = self.closed_after(
            1, ["report", "long.csv", "--prices", "p.toml", "--today", TODAY], stderr=subprocess.STDOUT)
        self.assertEqual(code, 3)

    def test_another_write_failure(self):
        class Full(io.StringIO):
            def write(self, text):
                raise OSError(errno.ENOSPC, "No space left on device")

        err = io.StringIO()
        with contextlib.redirect_stdout(Full()), contextlib.redirect_stderr(err):
            code = main(["report", str(self.directory / "short.csv"), "--prices",
                         str(self.directory / "p.toml"), "--today", TODAY])
        self.assertEqual(code, 3)
        self.assertEqual(err.getvalue(), SAID + "No space left on device\n")

    def test_with_no_standard_output_at_all(self):
        # As under pythonw, where sys.stdout is None.
        arguments = ["report", str(self.directory / "short.csv"), "--prices", str(self.directory / "p.toml"),
                     "--today", TODAY]
        with contextlib.redirect_stdout(None):
            self.assertEqual(main(arguments), 0)

        class Gone(io.StringIO):
            def write(self, text):
                raise OSError(errno.EPIPE, "Broken pipe")

        arguments[1] = str(self.directory / "absent.csv")
        with contextlib.redirect_stdout(None), contextlib.redirect_stderr(Gone()):
            self.assertEqual(main(arguments), 3)

    def test_a_run_that_can_write_is_unchanged(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["report", str(self.directory / "short.csv"), "--prices",
                         str(self.directory / "p.toml"), "--today", TODAY])
        self.assertEqual((code, err.getvalue()), (0, ""))
        self.assertIn("REPORT:", out.getvalue())


def refused(*arguments):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            main(list(arguments))
        except SystemExit as stop:
            assert stop.code == 2, stop.code
        else:
            raise AssertionError("the arguments were accepted")
    assert out.getvalue() == ""
    return err.getvalue()


class ArgumentErrorsAreEscapedAndCut(unittest.TestCase):
    HOSTILE = "evil\x1b[2J\u202e語\r\n.csv"

    def cases(self, value):
        return {
            "extra argument": ("report", "u.csv", value),
            "unknown option": ("report", "u.csv", "--" + value),
            "unknown command": (value,),
            "bad choice": ("report", "u.csv", "--format", value),
            "bad date": ("report", "u.csv", "--today", value),
            "bad future date": ("reprice", "u.csv", "--on", value),
        }

    def test_no_control_or_non_ascii_character_reaches_the_terminal(self):
        for name, arguments in self.cases(self.HOSTILE).items():
            with self.subTest(name):
                said = refused(*arguments)
                self.assertTrue(said.isascii(), ascii(said))
                self.assertEqual([c for c in said if c < " " and c != "\n"], [], ascii(said))
                self.assertIn("evil\\x", said)
                self.assertEqual(said.count("error:"), 1)

    def test_a_long_argument_is_cut(self):
        for name, arguments in self.cases("k" * 5_000).items():
            with self.subTest(name):
                said = refused(*arguments)
                self.assertLess(len(said), 600, said)
                self.assertIn("...", said)

    def test_a_long_date_keeps_the_hint(self):
        said = refused("report", "u.csv", "--today", "k" * 5_000)
        self.assertIn("argument --today: not a valid date: '" + "k" * 80 + "...' (expected YYYY-MM-DD)", said)

    def test_ordinary_messages_are_unchanged(self):
        said = refused("report", "u.csv", "--today", "2026-13-01")
        self.assertIn("error: argument --today: not a valid date: '2026-13-01' (expected YYYY-MM-DD)\n", said)
        self.assertIn("error: unrecognized arguments: v.csv\n", refused("report", "u.csv", "v.csv"))


if __name__ == "__main__":
    unittest.main()
