"""The decimal context money is computed in.

Python's default context keeps 28 significant digits and rounds anything longer without saying
so. A price row's rate may itself hold 28 significant digits (the most the validator accepts),
and a token count up to 16, so a product can need 44 digits and a total across many requests
about 65. This context holds 100, so every product, sum, and difference of money is exact.
Ratios (percentages) are not exact and are only ever rounded for display.
"""

from __future__ import annotations

import decimal

MONEY_PRECISION = 100


def money_context():
    """A context manager: Decimal arithmetic inside it keeps MONEY_PRECISION digits."""
    return decimal.localcontext(prec=MONEY_PRECISION)
