"""Price-table row type and validator.

A price table is a list of rows. Each row gives the rates, in US dollars per million
tokens, for one model from one effective-from date, with the provenance fields that the
stale-data warning needs.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

from aicost.core.money import money_context
from aicost.core.problems import Problems
from aicost.core.text import ECHO_LIMIT, safe_text

SCHEMA_VERSION = 1
DEFAULT_SHELF_LIFE_DAYS = 30
BOUNDARY_RULES = ("at_or_below", "under")
APPLIES_TO = ("whole_request", "marginal")
SHIPPED_TIERS = ("A", "B", "C")
# The highest rate a row may hold, in US dollars per million tokens. Real rates are under
# about $1,000; the limit keeps every cost inside exact Decimal arithmetic.
MAX_RATE_PER_MTOK = Decimal(1_000_000)
# The lowest rate a row may hold other than zero: one millionth of a dollar per million tokens,
# the same size below one dollar as the maximum is above it. No real price is near it. Without a
# floor a rate such as 1e-999999 is "finite and not negative" and later overflows the percent
# change in `schedule`, or prints a rate of a million digits.
MIN_NONZERO_RATE_PER_MTOK = Decimal("0.000001")
# The most significant digits a rate may have (trailing zeros do not count). It is what
# core.money's precision is sized for; a real price has fewer than ten.
MAX_RATE_DIGITS = 28
# The highest threshold, the same as the most one token count may hold: a higher one could never
# be crossed, and an integer of thousands of digits cannot even be printed.
MAX_THRESHOLD_TOKENS = 10**15

_REQUIRED = (
    "provider",
    "model",
    "effective_from",
    "input_per_mtok",
    "output_per_mtok",
    "source_url",
    "as_of",
    "tier",
)
_BAND_KEYS = (
    "threshold_tokens",
    "boundary",
    "applies_to",
    "input_per_mtok_above",
    "output_per_mtok_above",
)
_OPTIONAL = ("shelf_life_days", "notes")
_KNOWN = frozenset(_REQUIRED + _BAND_KEYS + _OPTIONAL)


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceRow:
    provider: str
    model: str
    effective_from: datetime.date
    input_per_mtok: Decimal
    output_per_mtok: Decimal
    threshold_tokens: int | None
    boundary: str | None
    applies_to: str | None
    input_per_mtok_above: Decimal | None
    output_per_mtok_above: Decimal | None
    source_url: str
    as_of: datetime.date
    tier: str
    shelf_life_days: int
    notes: str


@dataclass(frozen=True, slots=True, kw_only=True)
class PriceWarning:
    kind: str
    provider: str
    model: str
    effective_from: datetime.date
    message: str


class PriceTableError(ValueError):
    """The price table is invalid. `problems` lists the first 100 problems found, then one line
    saying how many more there are. `only_future_dates` covers every problem, listed or not."""

    def __init__(self, problems: list[str] | Problems):
        found = problems if isinstance(problems, Problems) else Problems(problems)
        self.problems = found.listed()
        self.only_future_dates = found.only_future_dates
        super().__init__("; ".join(self.problems))


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_date(value: Any) -> bool:
    # datetime.datetime is a subclass of datetime.date, so exclude it explicitly.
    return isinstance(value, datetime.date) and not isinstance(value, datetime.datetime)


def _rate(value: Any, name: str, problems: Problems, where: str) -> Decimal | None:
    """Accept an int or Decimal that is finite, not negative, zero or at least
    MIN_NONZERO_RATE_PER_MTOK, at most MAX_RATE_PER_MTOK, and of at most MAX_RATE_DIGITS
    significant digits. Zero comes back as Decimal(0), without a sign or an exponent.

    A float is rejected: the loader parses TOML floats as Decimal, so a float here
    means the caller bypassed that and the value may already be inexact.
    """
    if not (_is_int(value) or isinstance(value, Decimal)):
        problems.append(f"{where}: {name} must be a number, not {type(value).__name__}")
        return None
    if _is_int(value):
        # A hexadecimal integer may be any length, and converting a long one to Decimal takes time
        # that grows with the square of its length. Anything out of range is pulled to just outside
        # it first, which gets the same answer.
        value = max(-1, min(value, int(MAX_RATE_PER_MTOK) + 1))
    rate = Decimal(value)
    if not rate.is_finite() or rate < 0:
        problems.append(f"{where}: {name} must be finite and not negative")
        return None
    if rate > MAX_RATE_PER_MTOK:
        problems.append(f"{where}: {name} must be at most {MAX_RATE_PER_MTOK:,} dollars per million tokens")
        return None
    if rate == 0:
        return Decimal(0)  # -0.0 would print as "-0.00"
    if rate < MIN_NONZERO_RATE_PER_MTOK:
        problems.append(
            f"{where}: {name} must be 0 or at least {MIN_NONZERO_RATE_PER_MTOK:f} dollars per million tokens"
        )
        return None
    if len("".join(map(str, rate.as_tuple().digits)).rstrip("0")) > MAX_RATE_DIGITS:
        problems.append(f"{where}: {name} must have at most {MAX_RATE_DIGITS} significant digits")
        return None
    # Drop trailing zeros: every priced request multiplies the stored digits, and a rate written
    # with a million of them made pricing crawl. Exact, because at most MAX_RATE_DIGITS remain.
    with money_context():
        return rate.normalize()


def _label_part(value: Any) -> str:
    """A provider or model for a problem's label. Anything but text is named by its type: printing
    it could fail (an integer of thousands of digits, or a very deeply nested table)."""
    if value is None or isinstance(value, str):
        return safe_text(value, ECHO_LIMIT)
    return f"<{type(value).__name__}>"


def _text(value: Any, name: str, problems: Problems, where: str) -> str | None:
    if not isinstance(value, str) or not value.strip():
        problems.append(f"{where}: {name} must be a non-empty string")
        return None
    return value


def _name(value: Any, name: str, problems: Problems, where: str) -> str | None:
    """A provider or model: non-empty, with no leading or trailing whitespace.

    A usage record's provider and model are stripped when read, so a table value that still has
    spaces around it would never match and every request for it would be reported unpriced.
    """
    text = _text(value, name, problems, where)
    if text is not None and text != text.strip():
        problems.append(f"{where}: {name} must not start or end with whitespace")
        return None
    return text


def validate_row(raw: Any, index: int, today: datetime.date, problems: Problems) -> PriceRow | None:
    """Validate one raw row. Append every problem found; return a row only if none."""
    where = f"row {index}"
    if not isinstance(raw, dict):
        problems.append(f"{where}: must be a table")
        return None
    label = f"{_label_part(raw.get('provider'))}/{_label_part(raw.get('model'))}"
    where = f"row {index} ({label})"
    start = len(problems)

    for key in sorted(set(raw) - _KNOWN):
        problems.append(f"{where}: unknown key {safe_text(repr(key), ECHO_LIMIT)}")
    for key in _REQUIRED:
        if key not in raw:
            problems.append(f"{where}: missing required key {key!r}")

    provider = _name(raw["provider"], "provider", problems, where) if "provider" in raw else None
    model = _name(raw["model"], "model", problems, where) if "model" in raw else None

    effective_from = raw.get("effective_from")
    if "effective_from" in raw and not _is_date(effective_from):
        problems.append(f"{where}: effective_from must be a date such as 2027-01-01")

    as_of = raw.get("as_of")
    if "as_of" in raw:
        if not _is_date(as_of):
            problems.append(f"{where}: as_of must be a date such as 2026-10-31")
        elif as_of > today:
            problems.append(f"{where}: as_of {as_of} is in the future")

    input_rate = _rate(raw["input_per_mtok"], "input_per_mtok", problems, where) if "input_per_mtok" in raw else None
    output_rate = _rate(raw["output_per_mtok"], "output_per_mtok", problems, where) if "output_per_mtok" in raw else None

    source_url = None
    if "source_url" in raw:
        source_url = _text(raw["source_url"], "source_url", problems, where)
        if source_url is not None:
            try:
                parts = urlsplit(source_url)
            except ValueError:  # an unmatched "[" and some non-ASCII host characters
                problems.append(f"{where}: source_url is not a valid URL")
            else:
                if parts.scheme not in ("http", "https") or not parts.netloc:
                    problems.append(f"{where}: source_url must be an http or https URL")

    tier = raw.get("tier")
    if "tier" in raw:
        if tier == "X":
            problems.append(f"{where}: tier X is not shipped; remove the row")
        elif tier not in SHIPPED_TIERS:
            problems.append(f"{where}: tier must be one of {', '.join(SHIPPED_TIERS)}")

    shelf_life = raw.get("shelf_life_days", DEFAULT_SHELF_LIFE_DAYS)
    if not _is_int(shelf_life) or shelf_life <= 0:
        problems.append(f"{where}: shelf_life_days must be a positive integer")

    notes = raw.get("notes", "")
    if not isinstance(notes, str):
        problems.append(f"{where}: notes must be a string")

    # Band keys: all five present (two bands) or all five absent (one band).
    present = [key for key in _BAND_KEYS if key in raw]
    threshold = raw.get("threshold_tokens")
    boundary = raw.get("boundary")
    applies_to = raw.get("applies_to")
    above_in = above_out = None
    if present and len(present) != len(_BAND_KEYS):
        missing = [key for key in _BAND_KEYS if key not in raw]
        problems.append(
            f"{where}: band keys go together; present {present}, missing {missing}"
        )
    # Each key that is given is checked, whether or not the others are.
    if "threshold_tokens" in raw:
        if not _is_int(threshold) or threshold <= 0:
            problems.append(f"{where}: threshold_tokens must be a positive integer")
        elif threshold > MAX_THRESHOLD_TOKENS:
            problems.append(f"{where}: threshold_tokens must be at most {MAX_THRESHOLD_TOKENS:,}")
    if "boundary" in raw and boundary not in BOUNDARY_RULES:
        problems.append(f"{where}: boundary must be one of {', '.join(BOUNDARY_RULES)}")
    if "applies_to" in raw and applies_to not in APPLIES_TO:
        problems.append(f"{where}: applies_to must be one of {', '.join(APPLIES_TO)}")
    if "input_per_mtok_above" in raw:
        above_in = _rate(raw["input_per_mtok_above"], "input_per_mtok_above", problems, where)
    if "output_per_mtok_above" in raw:
        above_out = _rate(raw["output_per_mtok_above"], "output_per_mtok_above", problems, where)

    if len(problems) != start:
        return None
    return PriceRow(
        provider=provider,
        model=model,
        effective_from=effective_from,
        input_per_mtok=input_rate,
        output_per_mtok=output_rate,
        threshold_tokens=threshold if present else None,
        boundary=boundary if present else None,
        applies_to=applies_to if present else None,
        input_per_mtok_above=above_in,
        output_per_mtok_above=above_out,
        source_url=source_url,
        as_of=as_of,
        tier=tier,
        shelf_life_days=shelf_life,
        notes=notes,
    )


def _identity(raw: Any) -> tuple[str, str, datetime.date] | None:
    """The provider, model, and effective_from that identify a row, when all three can be read."""
    if not isinstance(raw, dict):
        return None
    provider, model, effective = raw.get("provider"), raw.get("model"), raw.get("effective_from")
    if not (isinstance(provider, str) and provider.strip() and isinstance(model, str) and model.strip()):
        return None
    return (provider, model, effective) if _is_date(effective) else None


def validate_rows(
    raw_rows: Any, today: datetime.date, problems: Problems | None = None
) -> tuple[PriceRow, ...]:
    """Validate raw rows, report the problems together, and return typed rows.

    `problems` may already hold problems found elsewhere in the table; any problem raises.
    """
    problems = Problems() if problems is None else problems
    if not isinstance(raw_rows, list) or not raw_rows:
        problems.append("the table needs at least one [[price]] row")
        raise PriceTableError(problems)

    rows: list[PriceRow] = []
    seen: dict[tuple[str, str, datetime.date], int] = {}
    for index, raw in enumerate(raw_rows, start=1):
        row = validate_row(raw, index, today, problems)
        if row is not None:
            rows.append(row)
        # A row with other problems is still checked for duplication when its provider, model, and
        # effective_from can be read as they stand.
        key = _identity(raw)
        if key is None:
            continue
        if key in seen:
            problems.append(
                f"row {index} ({_label_part(key[0])}/{_label_part(key[1])}): duplicates row {seen[key]} "
                f"(same provider, model, and effective_from)"
            )
        else:
            seen[key] = index

    if problems:
        raise PriceTableError(problems)
    return tuple(rows)


def tier_warnings(rows: tuple[PriceRow, ...]) -> list[PriceWarning]:
    """Tier C rows rest on a single, self-interested, or contested source."""
    return [
        PriceWarning(
            kind="tier_c",
            provider=row.provider,
            model=row.model,
            effective_from=row.effective_from,
            message="tier C: single, self-interested, or contested source; treat with care",
        )
        for row in rows
        if row.tier == "C"
    ]
