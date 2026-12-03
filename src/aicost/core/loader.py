"""Read a price table from TOML text or a file."""

from __future__ import annotations

import datetime
import tomllib
from decimal import Decimal
from pathlib import Path

from aicost.core.problems import Problems
from aicost.core.schema import SCHEMA_VERSION, PriceRow, PriceTableError, validate_rows
from aicost.core.text import ECHO_LIMIT, safe_text


# tomllib takes time that grows with the square of the length of a dotted key or table name (80 KB
# of one took 10 seconds). A key cannot span lines, so a limit on the dots in one line bounds it.
# No price table needs dotted keys at all; the limit leaves room for dots in notes and URLs.
MAX_DOTS_PER_LINE = 200
# tomllib also keeps something for every table and every prefix of a dotted key: over many lines, up
# to about 1,400 times the file's size in memory. These two limits bound that for the whole file.
# The shipped table is about 24 KB with about 450 dots.
MAX_DOTS = 50_000
MAX_PRICE_FILE_BYTES = 2_000_000  # for text already in memory, the same number of characters


def _toml_message(error: tomllib.TOMLDecodeError) -> str:
    """The parser's message, which may quote a whole key, cut like any quoted value. The place it
    ends with, such as "(at line 2, column 9)", is kept."""
    message, found, place = str(error).rpartition(" (at ")
    if not found:
        return safe_text(error, ECHO_LIMIT)
    return f"{safe_text(message, ECHO_LIMIT)} (at {safe_text(place, ECHO_LIMIT)}"


def parse_price_table(text: str, today: datetime.date | None = None) -> tuple[PriceRow, ...]:
    """Parse and validate TOML text. Raises PriceTableError listing the problems found."""
    today = today or datetime.date.today()
    if len(text) > MAX_PRICE_FILE_BYTES:
        raise PriceTableError(
            [f"more than {MAX_PRICE_FILE_BYTES:,} characters, too large to read as a price table"])
    if text.count(".") > MAX_DOTS:
        raise PriceTableError(
            [f"more than {MAX_DOTS:,} dots in the file, too many to read as a price table"])
    for number, line in enumerate(text.split("\n"), start=1):
        if line.count(".") > MAX_DOTS_PER_LINE:
            raise PriceTableError([
                f"line {number}: more than {MAX_DOTS_PER_LINE} dots on one line; "
                "very long dotted keys take minutes to read"
            ])
    try:
        data = tomllib.loads(text, parse_float=Decimal)
    except tomllib.TOMLDecodeError as error:
        raise PriceTableError([f"not valid TOML: {_toml_message(error)}"]) from error
    except ValueError as error:
        # Not a TOMLDecodeError: tomllib refuses an integer of more than 4,300 digits this way.
        raise PriceTableError(
            ["not valid TOML: a value could not be read (for example, an integer of more than 4,300 digits)"]
        ) from error
    except ArithmeticError as error:
        # decimal.InvalidOperation (an ArithmeticError, not a ValueError): Decimal refuses an exponent
        # beyond its limits, for example 1e1000000000000000000000, and tomllib lets that escape.
        raise PriceTableError(
            ["not valid TOML: a value could not be read (for example, a number whose exponent is too large)"]
        ) from error
    except RecursionError as error:
        raise PriceTableError(["not valid TOML: nested too deeply to read"]) from error

    problems = Problems()
    version = data.get("schema_version")
    # type() is int rejects true (True == 1) and 1.0 or 1.00 (Decimal("1.0") == 1).
    if type(version) is not int or version != SCHEMA_VERSION:
        problems.append(f"schema_version must be {SCHEMA_VERSION}")
    for key in sorted(set(data) - {"schema_version", "price"}):
        problems.append(f"unknown top-level key {safe_text(repr(key), ECHO_LIMIT)}")
    return validate_rows(data.get("price"), today, problems)


def load_price_table(path: str | Path, today: datetime.date | None = None) -> tuple[PriceRow, ...]:
    """Read a UTF-8 TOML file (a leading byte order mark is accepted) and validate it."""
    with Path(path).open("rb") as handle:
        data = handle.read(MAX_PRICE_FILE_BYTES + 1)  # no more than needed to see it is too large
    if len(data) > MAX_PRICE_FILE_BYTES:
        raise PriceTableError(
            [f"larger than {MAX_PRICE_FILE_BYTES:,} bytes, too large to read as a price table"])
    try:
        # Line endings are read as text mode reads them: CRLF and a lone CR become a newline.
        text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as error:
        raise PriceTableError([f"not valid UTF-8 (at byte {error.start}): {error.reason}"]) from error
    return parse_price_table(text, today)
