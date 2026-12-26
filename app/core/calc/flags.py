"""Valuation flags and calculation errors of the engine."""

from __future__ import annotations

from datetime import date
from enum import IntFlag


class Flag(IntFlag):
    """Bitmask stored in `daily_account_value.flags` and returned in every result.

    The numeric values are part of the cache format: never renumber them.
    """

    NONE = 0
    STALE_PRICE = 1  # last price older than `stale_price_days` business days (SPEC 5.3)
    STALE_FX = 2  # exchange rate older than 7 days (SPEC 4.2 fx_rate)
    UNPRICED = 4  # no price on or before the day: implicit price of a movement (SPEC 5.3)
    NEGATIVE_CASH = 8  # cash balance < 0 (never for credit_card accounts)
    UNPAIRED_TRANSFER = 16  # transfer without peer, treated as an external flow (SPEC 5.2)
    UNRELIABLE = 32  # V_{d-1} + I_d < 0 in TWR (SPEC 5.5) or a calculation error (SPEC 5.4)


class CalcError(Exception):
    """A data error that stops the calculation of one (account, instrument) position.

    Carries only ids, a date and a closed code: never amounts or names (LCE-I1).
    """

    code = "E_CALC"

    def __init__(
        self, account_id: int, instrument_id: int | None, on: date, movement_id: int
    ) -> None:
        super().__init__(f"{self.code} account={account_id} instrument={instrument_id} on={on}")
        self.account_id = account_id
        self.instrument_id = instrument_id
        self.on = on
        self.movement_id = movement_id


class NegativeUnits(CalcError):
    """A movement would leave negative units (SPEC 5.4, `E_NEGATIVE_UNITS`)."""

    code = "E_NEGATIVE_UNITS"


class TransferOrder(CalcError):
    """A paired transfer_in whose peer could not be processed first (same-day cycle).

    The transfer_in is then valued as unpaired (cost_override or market value).
    """

    code = "E_TRANSFER_ORDER"


class SplitWithoutUnits(CalcError):
    """A split on a position that holds no units on its date (SPEC 5.4, `E_SPLIT_NO_UNITS`)."""

    code = "E_SPLIT_NO_UNITS"


class InvalidSplit(CalcError):
    """A split without a valid ratio or with units, price or cash (SPEC 4.3, `E_SPLIT_INVALID`).

    The database CHECK constraints already reject these rows; the engine still refuses them so
    that a ledger built by other means can never multiply units by a wrong factor.
    """

    code = "E_SPLIT_INVALID"


class XirrNoSolution(ArithmeticError):
    """XIRR has no root in (-0.9999, 1000) or the flows do not change sign (SPEC 5.6)."""
