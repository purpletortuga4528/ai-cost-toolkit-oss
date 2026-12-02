"""The problems found in an input file: the first MAX_LISTED are kept and the rest only counted.

A file with millions of bad lines would otherwise fill the screen, and the memory, with one
message each. See SPEC.md, "Command line".
"""

from __future__ import annotations

from collections.abc import Iterable

MAX_LISTED = 100
# The ending of the price validator's message for an as_of date after the date in use. The command
# line adds a hint when every problem is of this kind, including those that are not listed.
FUTURE_DATE_SUFFIX = " is in the future"


class Problems:
    """Collect problems with `append`. `len` is the true count; `listed` is what to show."""

    def __init__(self, found: Iterable[str] = ()):
        self._first: list[str] = []
        self._total = 0
        self.only_future_dates = True
        for problem in found:
            self.append(problem)

    def append(self, problem: str) -> None:
        self._total += 1
        self.only_future_dates = self.only_future_dates and problem.endswith(FUTURE_DATE_SUFFIX)
        if len(self._first) < MAX_LISTED:
            self._first.append(problem)

    def __len__(self) -> int:
        return self._total

    def listed(self) -> list[str]:
        """The kept problems, then one line giving how many more there are."""
        more = self._total - len(self._first)
        if not more:
            return list(self._first)
        return self._first + [f"and {more:,} more problem{'' if more == 1 else 's'} not listed"]
