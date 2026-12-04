"""Stale-data warning: a row is stale when its as-of date is older than its shelf life.

`rows_not_replaced` picks the rows worth that warning when a table holds a price history.
"""

from __future__ import annotations

import datetime

from aicost.core.schema import PriceRow, PriceWarning


def _in_force(rows: tuple[PriceRow, ...], on: datetime.date) -> dict[tuple[str, str], datetime.date]:
    """For each provider and model with a row in force on `on`, that row's effective_from."""
    return {
        (row.provider, row.model): row.effective_from
        for row in sorted(rows, key=lambda row: row.effective_from)
        if row.effective_from <= on
    }


def rows_not_replaced(
    rows: tuple[PriceRow, ...], today: datetime.date, priced_on: datetime.date | None = None
) -> tuple[PriceRow, ...]:
    """Leave out the rows that a later row has replaced by `today`, keeping the table's order.

    A row is replaced on a date when a later row of the same provider and model has an
    effective_from on or before that date. Rows in force and future rows are kept. A
    replaced row is also kept when it is the row in force on `priced_on`, because a figure
    for that date rests on it.
    """
    now = _in_force(rows, today)
    then = {} if priced_on is None else _in_force(rows, priced_on)
    kept = []
    for row in rows:
        key = (row.provider, row.model)
        replaced = key in now and row.effective_from < now[key]
        if not replaced or then.get(key) == row.effective_from:
            kept.append(row)
    return tuple(kept)


def _days(count: int) -> str:
    return f"{count} day{'' if count == 1 else 's'}"


def stale_warnings(rows: tuple[PriceRow, ...], today: datetime.date) -> list[PriceWarning]:
    """Warn for each row whose age in days is greater than its shelf life.

    A row exactly at its shelf life is not stale. `today` is a parameter so that
    results do not depend on the clock.
    """
    warnings = []
    for row in rows:
        age = (today - row.as_of).days
        if age > row.shelf_life_days:
            warnings.append(
                PriceWarning(
                    kind="stale",
                    provider=row.provider,
                    model=row.model,
                    effective_from=row.effective_from,
                    message=(
                        f"price checked {row.as_of} is {_days(age)} old; "
                        f"shelf life is {_days(row.shelf_life_days)}; source: {row.source_url}"
                    ),
                )
            )
    return warnings
