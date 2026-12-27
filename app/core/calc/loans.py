"""Amortization schedules of loans (SPEC 5.13.2-5.13.5, 8.4 quater): pure, no database, no network.

Everything is a `Decimal` in the loan currency, computed with 34 digits (SPEC 5.1). Installments,
interest and principal are quantized to cents (`LOAN_QUANTUM`, ROUND_HALF_EVEN) exactly where
SPEC 5.13 says so; nothing else is rounded. The schedule is never stored: it is computed on the fly
from the loan, its rate rows and its events.

Notation (SPEC 5.13.2): s = months per period, n = `n_payments`, P0 = `principal`, d0 =
`signed_on`, d_k = add_months(first_payment_on, (k - 1) s). Boundary j is the date d_j (j = 0 is
the signing); what happens on it applies after installment j and before installment j + 1, in
this order: prepayment -> novation -> start of a grace -> rate of installment j + 1 -> a single
recalculation. A prepayment may also fall between two installments: it applies after all of that and
before installment j + 1 (SPEC 16.3.12).

Import `app.core.calc.loans`.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_CEILING, Decimal
from typing import Final, Literal

from app.core.calc.cashflow import add_months, month_end
from app.core.calc.model import (
    FREQUENCY_MONTHS,
    AmortSystem,
    DayCount,
    Frequency,
    LoanError,
    RateType,
)
from app.core.calc.numeric import HUNDRED, ONE, ZERO, in_calc_context
from app.core.types import Money, Pct

LOAN_MAX_PAYMENTS: Final = 600
LOAN_MAX_MONTHS: Final = 600  # n × s ≤ 600 months (50 years)
LOAN_RATE_MIN: Final = Decimal(-10)
LOAN_RATE_MAX: Final = Decimal(100)
LOAN_QUANTUM: Final = Decimal("0.01")
LOAN_ENTRIES_MAX: Final = 600
LOAN_LIMIT: Final = 50
ARM_CAP_MAX: Final = Decimal(20)
REVIEW_MONTHS_MAX: Final = 120
GRACE_MAX: Final = 120

FRENCH_LIKE: Final = frozenset({"french", "us_fixed", "us_arm"})
TWELVE: Final = Decimal(12)
CENTS_ZERO: Final = Decimal("0.00")


def q2(value: Decimal) -> Money:
    """Quantize to `LOAN_QUANTUM` with ROUND_HALF_EVEN (SPEC 5.13)."""
    return value.quantize(LOAN_QUANTUM)


class PrepaymentTooMuchError(LoanError):
    """A prepayment above what was owed when its period started. `maximum` is the most that can be
    typed; it is an amount, so it stays out of `detail` (SPEC 16.3.12)."""

    def __init__(self, maximum: Money, detail: Mapping[str, int | str]) -> None:
        super().__init__("E_LOAN_PREPAYMENT_TOO_MUCH", detail)
        self.maximum = maximum


# ---------------------------------------------------------------- data (SPEC 8.4 quater)

InterestCharge = Literal["next_installment", "deducted", "separate"]


@dataclass(frozen=True)
class LoanTerms:
    id: int
    currency: str
    principal: Money
    signed_on: date
    first_payment_on: date
    n_payments: int
    frequency: Frequency
    system: AmortSystem
    day_count: DayCount
    rate_type: RateType
    initial_rate: Pct  # annual, in %
    spread: Pct | None
    fixed_months: int | None
    review_months: int | None
    floor: Pct | None
    cap: Pct | None
    arm_initial_cap: Pct | None
    arm_periodic_cap: Pct | None
    arm_lifetime_cap: Pct | None
    # 0.1.0.dev10: every payment on the last day of its month (the first one must be)
    month_end: bool = False
    # 0.1.0.dev12: the day count of the interest-only installments (None = ``day_count``); some
    # banks use act/360 in the grace and 30/360 afterwards
    grace_day_count: DayCount | None = None


@dataclass(frozen=True)
class RateEntry:
    effective_from: date
    kind: Literal["index", "rate"]
    value: Pct  # in %: the typed index (without spread) or the applied rate


@dataclass(frozen=True)
class LoanEventRow:
    id: int
    kind: Literal["prepayment", "grace", "novation", "disbursement"]
    on: date
    amount: Money | None
    fee: Money | None
    mode: Literal["reduce_term", "reduce_payment"] | None
    periods: int | None
    # when the interest up to a partial prepayment between two installments is charged; None in the
    # other kinds, and without effect on the date of an installment
    interest_charge: InterestCharge | None = None


RateSource = Literal["initial", "index", "rate", "held"]


@dataclass(frozen=True)
class Installment:
    seq: int
    due: date
    rate: Pct  # annual rate applied, in %
    payment: Money
    interest: Money  # with the adjustment interest X1 in installment 1
    principal: Money
    balance_after: Money  # B_k after the installment (before a prepayment on its boundary)
    grace: bool
    rate_source: RateSource


@dataclass(frozen=True)
class AppliedEvent:
    event_id: int
    after_seq: int  # boundary j
    on: date
    kind: str
    principal: Money  # X of a prepayment; 0 in grace and novation
    fee: Money  # F of a prepayment; 0 in grace and novation
    balance_after: Money  # B_j after the event
    # only in a prepayment between two installments: I, the interest of the period up to its date
    # that was not charged yet, and the part of it charged with the event (I or 0)
    accrued: Money = CENTS_ZERO
    interest: Money = CENTS_ZERO

    @property
    def charge(self) -> Money:
        """What the account is expected to pay for a prepayment."""
        return self.principal + self.interest + self.fee


@dataclass(frozen=True)
class ReviewPoint:
    after_seq: int  # review boundary j: the rate applies from installment j + 1
    on: date
    status: Literal["entered", "missing", "future"]
    rate: Pct  # annual rate in % from installment j + 1


@dataclass(frozen=True)
class YearTotals:
    year: int
    payments: Money
    interest: Money  # of the installments and of the prepayments between them
    principal: Money
    prepaid: Money
    prepayment_fees: Money


@dataclass(frozen=True)
class Schedule:
    terms: LoanTerms
    installments: Sequence[Installment]
    events: Sequence[AppliedEvent]
    reviews: Sequence[ReviewPoint]
    years: Sequence[YearTotals]
    warnings: Sequence[str]  # W_LOAN_REVIEW_MISSING, W_LOAN_TERM_NOT_REDUCED (each once)
    # Outstanding principal as a step function: D(d) = balance of the last step with date ≤ d
    # (SPEC 5.13.4). Filled by `build_schedule`; `outstanding` uses it with a binary search.
    balance_steps: Sequence[tuple[date, Money]] = field(default=(), repr=False, compare=False)

    @property
    def cancelled_on(self) -> date | None:
        """Date of an early cancellation (a prepayment of the whole balance), if any."""
        for e in self.events:
            if e.kind == "prepayment" and e.balance_after == 0:
                return e.on
        return None


# ---------------------------------------------------------------- dates and fractions


def step_months(frequency: Frequency) -> int:
    return FREQUENCY_MONTHS[frequency]


def installment_date(terms: LoanTerms, k: int) -> date:
    """d_k: d_0 is the signing; d_k = add_months(first_payment_on, (k − 1) s) for k ≥ 1."""
    if k == 0:
        return terms.signed_on
    day = add_months(terms.first_payment_on, (k - 1) * step_months(terms.frequency))
    return month_end(day) if terms.month_end else day


def installment_dates(terms: LoanTerms, count: int) -> list[date]:
    """d_1 … d_count (SPEC 5.13.2), the day clamped to the end of the month from
    `first_payment_on`."""
    return [installment_date(terms, k) for k in range(1, count + 1)]


def boundary_of(terms: LoanTerms, on: date) -> int | None:
    """The j with d_j = `on`, or None if `on` is not a date of the schedule grid."""
    if on == terms.signed_on:
        return 0
    s = step_months(terms.frequency)
    first = terms.first_payment_on
    months = (on.year - first.year) * 12 + (on.month - first.month)
    if months < 0 or months % s:
        return None
    k = months // s + 1
    if k > LOAN_MAX_MONTHS // s or installment_date(terms, k) != on:
        return None
    return k


def days_30e_360(start: date, end: date) -> int:
    """Days 30E/360 = 360 (y2 − y1) + 30 (m2 − m1) + (min(D2, 30) − min(D1, 30))."""
    return (
        360 * (end.year - start.year)
        + 30 * (end.month - start.month)
        + (min(end.day, 30) - min(start.day, 30))
    )


@in_calc_context
def period_fraction(
    day_count: DayCount, start: date, end: date, step_months: int, *, regular: bool
) -> Decimal:
    """Fraction of a year of the period [start, end] (SPEC 5.13.2).

    `30_360`: s / 12 for a regular period, days 30E/360 / 360 otherwise (the irregular first
    period). `act_365` and `act_360`: calendar days / 365 (or / 360) in both cases.
    """
    if day_count == "30_360":
        if regular:
            return Decimal(step_months) / TWELVE
        return Decimal(days_30e_360(start, end)) / Decimal(360)
    divisor = Decimal(365) if day_count == "act_365" else Decimal(360)
    return Decimal((end - start).days) / divisor


def _fraction_parts(
    day_count: DayCount, start: date, end: date, step_months: int, *, regular: bool
) -> tuple[Decimal, Decimal]:
    """``period_fraction`` as (numerator, denominator), to divide last."""
    if day_count == "30_360":
        if regular:
            return Decimal(step_months), TWELVE
        return Decimal(days_30e_360(start, end)), Decimal(360)
    divisor = Decimal(365) if day_count == "act_365" else Decimal(360)
    return Decimal((end - start).days), divisor


def accrue(
    amount: Money,
    rate_fraction: Decimal,
    day_count: DayCount,
    start: date,
    end: date,
    step_months: int,
    *,
    regular: bool,
) -> Money:
    """q(amount × r × f) dividing last, so that an exact half cent (as 0,805) is not lost to the
    precision of a periodic fraction such as 92 / 365."""
    num, den = _fraction_parts(day_count, start, end, step_months, regular=regular)
    return q2(amount * rate_fraction * num / den)


@in_calc_context
def annuity(balance: Money, i: Decimal, m: int) -> Money:
    """A = q(B × i / (1 − (1 + i)^(−m))), or q(B / m) if i = 0 (SPEC 5.13.4)."""
    if m < 1:
        raise LoanError("E_LOAN_TERM")
    if i == 0:
        return q2(balance / Decimal(m))
    if i <= -1:
        raise LoanError("E_LOAN_RATE_RANGE")
    return q2(balance * i / (ONE - (ONE + i) ** -m))


def _present_value_covers(payment: Money, i: Decimal, m: int, balance: Money) -> bool:
    """A × (1 − (1 + i)^(−m)) / i ≥ B (A × m if i = 0)."""
    if i == 0:
        return payment * Decimal(m) >= balance
    return payment * (ONE - (ONE + i) ** -m) / i >= balance


def _min_term(payment: Money, i: Decimal, balance: Money, limit: int) -> int | None:
    """The smallest m in 1 … limit with PV(payment, i, m) ≥ balance, or None (SPEC 5.13.4).

    PV grows with m (1 + i > 0), so a binary search gives the same m as scanning 1 … limit.
    """
    if limit < 1 or not _present_value_covers(payment, i, limit, balance):
        return None
    low, high = 1, limit
    while low < high:
        mid = (low + high) // 2
        if _present_value_covers(payment, i, mid, balance):
            high = mid
        else:
            low = mid + 1
    return low


def review_boundaries(terms: LoanTerms, last_seq: int) -> list[int]:
    """Review boundaries j, 1 ≤ j ≤ last_seq − 1, with j × s = fixed_months + t × review_months
    (t = 0, 1, …); none for a fixed-rate loan (SPEC 5.13.3)."""
    if terms.rate_type == "fixed" or terms.fixed_months is None or not terms.review_months:
        return []
    s = step_months(terms.frequency)
    out: list[int] = []
    months = terms.fixed_months
    while months // s <= last_seq - 1:
        if months % s == 0 and months // s >= 1:
            out.append(months // s)
        months += terms.review_months
    return out


def _is_review(terms: LoanTerms, j: int) -> tuple[bool, bool]:
    """(j is a review boundary, it is the first one) — without the upper bound N − 1."""
    if terms.rate_type == "fixed" or terms.fixed_months is None or not terms.review_months:
        return False, False
    months = j * step_months(terms.frequency) - terms.fixed_months
    if j < 1 or months < 0 or months % terms.review_months:
        return False, False
    first_j = max(1, -(-terms.fixed_months // step_months(terms.frequency)))
    if terms.fixed_months == 0:
        first_j = terms.review_months // step_months(terms.frequency)
    return True, j == first_j


# ---------------------------------------------------------------- validation


def _cents(value: Decimal) -> bool:
    return value.is_finite() and value == value.quantize(LOAN_QUANTUM)


def _check_rate(value: Decimal) -> None:
    if not value.is_finite() or not LOAN_RATE_MIN <= value <= LOAN_RATE_MAX:
        raise LoanError("E_LOAN_RATE_RANGE")


def validate_terms(terms: LoanTerms) -> None:
    """The rules of SPEC 4.2 and 5.13.3 that the schedule needs (raises `LoanError`)."""
    s = step_months(terms.frequency)
    n = terms.n_payments
    if not _cents(terms.principal) or terms.principal <= 0:
        raise LoanError("E_LOAN_AMOUNT_SCALE")
    if not 1 <= n <= LOAN_MAX_PAYMENTS or n * s > LOAN_MAX_MONTHS:
        raise LoanError("E_LOAN_TERM")
    if not terms.signed_on < terms.first_payment_on <= add_months(terms.signed_on, 2 * s):
        raise LoanError("E_LOAN_FIRST_PAYMENT")
    if terms.month_end and terms.first_payment_on != month_end(terms.first_payment_on):
        raise LoanError("E_LOAN_MONTH_END")
    _check_rate(terms.initial_rate)
    arm = (terms.arm_initial_cap, terms.arm_periodic_cap, terms.arm_lifetime_cap)
    if terms.system == "us_arm":
        if (
            terms.frequency != "monthly"
            or terms.day_count != "30_360"
            or terms.rate_type != "mixed"
            or any(c is None for c in arm)
            or terms.cap is not None
        ):
            raise LoanError("E_LOAN_SYSTEM_PARAMS")
        for c in arm:
            if c is None or not c.is_finite() or not ZERO <= c <= ARM_CAP_MAX:
                raise LoanError("E_LOAN_SYSTEM_PARAMS")
    elif any(c is not None for c in arm):
        raise LoanError("E_LOAN_SYSTEM_PARAMS")
    if terms.system == "us_fixed" and (
        terms.frequency != "monthly" or terms.day_count != "30_360" or terms.rate_type != "fixed"
    ):
        raise LoanError("E_LOAN_SYSTEM_PARAMS")
    variable = (terms.spread, terms.fixed_months, terms.review_months)
    if terms.rate_type == "fixed":
        if any(v is not None for v in variable) or terms.floor is not None or terms.cap is not None:
            raise LoanError("E_LOAN_TERM")
        return
    if terms.spread is None or terms.fixed_months is None or terms.review_months is None:
        raise LoanError("E_LOAN_TERM")
    if not terms.spread.is_finite():
        raise LoanError("E_LOAN_RATE_RANGE")
    fm, rm = terms.fixed_months, terms.review_months
    if fm < 0 or (terms.rate_type == "mixed" and fm == 0) or fm % s or fm >= n * s:
        raise LoanError("E_LOAN_TERM")
    if not 1 <= rm <= REVIEW_MONTHS_MAX or rm % s:
        raise LoanError("E_LOAN_TERM")
    for limit in (terms.floor, terms.cap):
        if limit is not None:
            _check_rate(limit)
    if terms.floor is not None and terms.cap is not None and terms.floor > terms.cap:
        raise LoanError("E_LOAN_RATE_RANGE")


# ---------------------------------------------------------------- the schedule


@dataclass
class _Period:
    """Interest of the period of an installment with prepayments inside (SPEC 16.3.12)."""

    rate_fraction: Decimal
    day_count: DayCount
    start: date  # d_{k−1}, or the signing
    due: date
    step_months: int
    regular: bool
    prepaid: Money = CENTS_ZERO  # Σ q(X × r × days from the start)
    charged: Money = CENTS_ZERO  # already charged with the prepayments of the period
    touched: bool = False

    def _until(self, amount: Money, on: date) -> Money:
        return accrue(
            amount, self.rate_fraction, self.day_count, self.start, on, self.step_months,
            regular=False,
        )  # fmt: skip

    def _within(self, value: Money, limit: Money) -> Money:
        """`value` between 0 and `limit`, both on the side of the sign of the rate."""
        if self.rate_fraction >= 0:
            return max(min(value, limit), CENTS_ZERO)
        return min(max(value, limit), CENTS_ZERO)

    def unpaid(self, balance: Money) -> Money:
        """P less what was already charged, for the installment, with `balance` owed at the end."""
        whole = accrue(
            balance, self.rate_fraction, self.day_count, self.start, self.due, self.step_months,
            regular=self.regular,
        )  # fmt: skip
        if not self.touched:
            return whole
        rest = whole + self.prepaid - self.charged
        return self._within(rest, rest)  # never of the other sign because of a cent

    def prepay(self, e: LoanEventRow, balance: Money, owed: Money) -> tuple[Money, Money, Money]:
        """(X, I, the part of I charged now) of a prepayment of `e.amount`, with `balance` left of
        what was owed when the period started and `owed` in all."""
        paid = e.amount or CENTS_ZERO
        cancels = paid == owed
        deducted = e.interest_charge == "deducted" and not cancels
        interest = self._until(balance, e.on) + self.prepaid - self.charged
        self.touched = True
        before = self.prepaid
        if cancels:
            interest = self._within(interest, self.unpaid(balance))
        while True:
            amount = paid - interest if deducted else paid
            self.prepaid = before + self._until(amount, e.on)
            if cancels:
                break
            # I never goes over P, which depends on X, and X on I when it is deducted. Each turn
            # makes I smaller, so it ends.
            limited = self._within(interest, self.unpaid(balance - amount))
            if limited == interest:
                break
            interest = limited
        if amount <= 0:
            raise LoanError("E_LOAN_PREPAYMENT_TOO_LITTLE", _detail(e))
        if amount > balance:
            maximum = balance + interest if deducted else balance
            raise PrepaymentTooMuchError(maximum, _detail(e))
        at_once = amount == owed or e.interest_charge in ("deducted", "separate")
        now = interest if at_once else CENTS_ZERO
        self.charged += now
        return amount, interest, now


@dataclass
class _State:
    balance: Money
    last: int  # N
    rate: Pct  # annual % of the next installment
    source: RateSource
    payment: Money = ZERO  # A (French family)
    capital: Money = ZERO  # C (German)
    grace_first: int = 0  # installments grace_first … grace_last are interest-only
    grace_last: int = -1
    pending: bool = True  # a recalculation is due at the next non-grace boundary
    cancelled: bool = False


def _rate_at_review(
    terms: LoanTerms, entry: RateEntry | None, previous: Pct, first: bool
) -> tuple[Pct, RateSource]:
    """Rate from installment j + 1 at a review boundary (SPEC 5.13.3)."""
    if entry is None:
        return previous, "held"
    if entry.kind == "rate":
        return entry.value, "rate"
    rate, _applied = limited_rate(terms, entry.value + (terms.spread or ZERO), previous, first)
    return rate, "index"


def limited_rate(
    terms: LoanTerms, target: Pct, previous: Pct, first: bool
) -> tuple[Pct, tuple[str, ...]]:
    """`target` (index + spread) after the floors, ceilings and ARM caps of SPEC 5.13.3, and the
    ones that changed it: floor, ceiling, initial_cap, periodic_cap, lifetime_cap."""
    applied: list[str] = []

    def bound(value: Pct, limited: Pct, name: str) -> Pct:
        if limited != value:
            applied.append(name)
        return limited

    rate = target
    if terms.system == "us_arm":
        cap = terms.arm_initial_cap if first else terms.arm_periodic_cap
        c = cap or ZERO
        name = "initial_cap" if first else "periodic_cap"
        rate = bound(rate, min(max(rate, previous - c), previous + c), name)
        ceiling = terms.initial_rate + (terms.arm_lifetime_cap or ZERO)
        rate = bound(rate, min(rate, ceiling), "lifetime_cap")
        if terms.floor is not None:
            rate = bound(rate, max(rate, terms.floor), "floor")
        return rate, tuple(applied)
    if terms.floor is not None:
        rate = bound(rate, max(rate, terms.floor), "floor")
    if terms.cap is not None:
        rate = bound(rate, min(rate, terms.cap), "ceiling")
    return rate, tuple(applied)


@in_calc_context
def review_limits(schedule: Schedule, after_seq: int, value: Pct) -> tuple[Pct, tuple[str, ...]]:
    """For an `index` value at the review boundary `after_seq`: the raw rate (index + spread) and
    the limits `build_schedule` applied to it (the preview of a review, SPEC 9)."""
    terms = schedule.terms
    target = value + (terms.spread or ZERO)
    previous = terms.initial_rate
    if after_seq > 0:
        previous = next(x.rate for x in schedule.installments if x.seq == after_seq)
    return target, limited_rate(terms, target, previous, _is_review(terms, after_seq)[1])[1]


def _detail(e: LoanEventRow) -> dict[str, int | str]:
    return {"date": e.on.isoformat(), "kind": e.kind}


def _index_rates(terms: LoanTerms, rates: Sequence[RateEntry]) -> dict[int, RateEntry]:
    out: dict[int, RateEntry] = {}
    for entry in rates:
        j = boundary_of(terms, entry.effective_from)
        if j is None or j < 1 or j in out:
            raise LoanError("E_LOAN_RATE_DATE", {"date": entry.effective_from.isoformat()})
        if entry.kind == "index" and not _is_review(terms, j)[0]:
            raise LoanError("E_LOAN_RATE_DATE", {"date": entry.effective_from.isoformat()})
        if entry.kind not in ("index", "rate"):
            raise LoanError("E_LOAN_RATE_DATE", {"date": entry.effective_from.isoformat()})
        _check_rate(entry.value)
        out[j] = entry
    return out


def _index_events(
    terms: LoanTerms, events: Sequence[LoanEventRow]
) -> tuple[dict[int, dict[str, LoanEventRow]], list[LoanEventRow]]:
    """The events by boundary and kind, and the prepayments between two installments, by date."""
    out: dict[int, dict[str, LoanEventRow]] = defaultdict(dict)
    between: dict[date, LoanEventRow] = {}
    for e in events:
        j = boundary_of(terms, e.on)
        detail = _detail(e)
        if j is None and (e.kind != "prepayment" or e.on < terms.signed_on):
            raise LoanError("E_LOAN_EVENT_DATE", detail)
        if e.on in between or (j is not None and e.kind in out[j]):
            raise LoanError("E_LOAN_EVENT_CONFLICT", detail)
        if e.kind == "prepayment":
            if j == 0:
                raise LoanError("E_LOAN_EVENT_DATE", detail)
            if e.amount is None or e.mode not in ("reduce_term", "reduce_payment"):
                raise LoanError("E_LOAN_EVENT_CONFLICT", detail)
            if not _cents(e.amount) or e.amount <= 0:
                raise LoanError("E_LOAN_AMOUNT_SCALE", detail)
            if e.fee is not None and (not _cents(e.fee) or e.fee < 0):
                raise LoanError("E_LOAN_AMOUNT_SCALE", detail)
            if e.mode == "reduce_term" and terms.system == "bullet":
                raise LoanError("E_LOAN_EVENT_SYSTEM", detail)
        elif e.kind == "grace":
            if terms.system == "bullet":
                raise LoanError("E_LOAN_EVENT_SYSTEM", detail)
            if e.periods is None or not 1 <= e.periods <= GRACE_MAX:
                raise LoanError("E_LOAN_EVENT_CONFLICT", detail)
        elif e.kind == "novation":
            if j == 0:
                raise LoanError("E_LOAN_EVENT_DATE", detail)
            if e.periods is None or not 1 <= e.periods <= LOAN_MAX_PAYMENTS:
                raise LoanError("E_LOAN_EVENT_CONFLICT", detail)
        else:
            raise LoanError("E_LOAN_EVENT_CONFLICT", detail)
        if j is None:
            between[e.on] = e
        else:
            out[j][e.kind] = e
    return out, [between[on] for on in sorted(between)]


def _disbursements(terms: LoanTerms, events: Sequence[LoanEventRow]) -> list[LoanEventRow]:
    """The disbursements after the signing, by date (checked: amount, date, one per day)."""
    out = sorted((e for e in events if e.kind == "disbursement"), key=lambda e: e.on)
    seen: set[date] = set()
    for e in out:
        detail: dict[str, int | str] = {"date": e.on.isoformat(), "kind": e.kind}
        if e.on <= terms.signed_on or e.on in seen:
            raise LoanError("E_LOAN_DISBURSEMENT_DATE", detail)
        if e.amount is None or not _cents(e.amount) or e.amount <= 0:
            raise LoanError("E_LOAN_AMOUNT_SCALE", detail)
        seen.add(e.on)
    return out


@in_calc_context
def build_schedule(
    terms: LoanTerms,
    rates: Sequence[RateEntry],
    events: Sequence[LoanEventRow],
    today: date,
) -> Schedule:
    """The full schedule of a loan (SPEC 5.13.2-5.13.4). Raises `LoanError` with a closed code.

    The result does not depend on the order of `rates` and `events` (they are indexed by
    boundary). `today` only decides whether a review without a row is missing (≤ today, warning
    `W_LOAN_REVIEW_MISSING`) or future; future reviews keep the last rate (Caudal never forecasts
    an index).
    """
    validate_terms(terms)
    if len(rates) > LOAN_ENTRIES_MAX or len(events) > LOAN_ENTRIES_MAX:
        raise LoanError("E_LOAN_ENTRIES_LIMIT")
    s = step_months(terms.frequency)
    max_seq = LOAN_MAX_MONTHS // s
    rate_at = _index_rates(terms, rates)
    disbursements = _disbursements(terms, events)
    events_at, between = _index_events(terms, [e for e in events if e.kind != "disbursement"])
    # Phased disbursement (0.1.0.dev10): the principal of the terms is the whole loan; what is
    # disbursed later is owed (and accrues interest) only from its own date.
    initial = terms.principal - sum((e.amount or CENTS_ZERO for e in disbursements), CENTS_ZERO)
    if initial < 0:
        raise LoanError("E_LOAN_DISBURSED_TOO_MUCH")
    pending_disb = list(disbursements)  # by date
    recalc_at: set[int] = set()  # boundaries after a period with a disbursement
    period = Decimal(s) / TWELVE
    regular_first = terms.first_payment_on == add_months(terms.signed_on, s)
    french = terms.system in FRENCH_LIKE

    st = _State(balance=initial, last=terms.n_payments, rate=terms.initial_rate,
                source="initial")  # fmt: skip
    installments: list[Installment] = []
    applied: list[AppliedEvent] = []
    reviews: list[ReviewPoint] = []
    warnings: list[str] = []
    steps: list[tuple[date, Money]] = [(terms.signed_on, initial)]
    consumed_rates: set[int] = set()
    consumed_events: set[tuple[int, str]] = set()  # (boundary, kind)
    previous_due = terms.signed_on

    def warn(code: str) -> None:
        if code not in warnings:
            warnings.append(code)

    def is_grace(k: int) -> bool:
        return st.grace_first <= k <= st.grace_last

    def fewest_installments(i: Decimal, remaining: int) -> int | None:
        """The smallest number of installments that keeps A (or C), or None (SPEC 5.13.4)."""
        if french:
            return _min_term(st.payment, i, st.balance, remaining)
        if st.capital <= 0:  # german (reduce_term is rejected in bullet)
            return None
        found = int((st.balance / st.capital).to_integral_value(rounding=ROUND_CEILING))
        return found if 1 <= found <= remaining else None

    def recalculate(i: Decimal, m: int) -> None:
        if french:
            st.payment = annuity(st.balance, i, m)
        elif terms.system == "german":
            st.capital = q2(st.balance / Decimal(m))
        st.pending = False

    j = 0
    while j < st.last:
        due_j = installment_date(terms, j)
        here = events_at.get(j, {})
        in_grace = is_grace(j) and is_grace(j + 1)  # strictly inside a grace
        recalc = j == 0 or j in recalc_at
        reduce_term_kept = False
        # 1. prepayment
        pre = here.get("prepayment")
        if pre is not None:
            detail: dict[str, int | str] = {"date": pre.on.isoformat(), "kind": pre.kind}
            amount = pre.amount if pre.amount is not None else CENTS_ZERO
            fee = pre.fee if pre.fee is not None else CENTS_ZERO
            if in_grace and pre.mode == "reduce_term" and amount != st.balance:
                raise LoanError("E_LOAN_EVENT_CONFLICT", {**detail, "reason": "grace"})
            if j > st.last - 1 or amount > st.balance:
                raise LoanError("E_LOAN_EVENT_CONFLICT", detail)
            st.balance -= amount
            consumed_events.add((j, pre.kind))
            applied.append(AppliedEvent(pre.id, j, due_j, "prepayment", amount, fee, st.balance))
            steps.append((due_j, st.balance))
            if st.balance == 0:
                st.last = j
                st.cancelled = True
                break
            if pre.mode == "reduce_payment":
                recalc = True
            else:
                reduce_term_kept = True  # decided below, with the rate of installment j + 1
        # 2. novation
        nov = here.get("novation")
        if nov is not None:
            detail = {"date": nov.on.isoformat(), "kind": nov.kind}
            periods = nov.periods or 0
            if in_grace or j > st.last - 1:
                raise LoanError("E_LOAN_EVENT_CONFLICT", detail)
            if j + periods > max_seq:
                raise LoanError("E_LOAN_TERM", detail)
            st.last = j + periods
            recalc = True
            consumed_events.add((j, nov.kind))
            applied.append(
                AppliedEvent(nov.id, j, due_j, "novation", CENTS_ZERO, CENTS_ZERO, st.balance)
            )
        # 3. start of a grace
        grace = here.get("grace")
        if grace is not None:
            detail = {"date": grace.on.isoformat(), "kind": grace.kind}
            g = grace.periods or 0
            if in_grace or j > st.last - 2 or g > st.last - j - 1:
                raise LoanError("E_LOAN_EVENT_CONFLICT", detail)
            st.grace_first, st.grace_last = j + 1, j + g
            st.pending = True  # fewer installments are left to repay the debt when it ends
            consumed_events.add((j, grace.kind))
            applied.append(
                AppliedEvent(grace.id, j, due_j, "grace", CENTS_ZERO, CENTS_ZERO, st.balance)
            )
        # 4. rate of installment j + 1
        previous_rate = st.rate
        entry = rate_at.get(j)
        review, first_review = _is_review(terms, j)
        if review:
            rate, source = _rate_at_review(terms, entry, st.rate, first_review)
            status: Literal["entered", "missing", "future"] = "entered"
            if entry is None:
                status = "missing" if due_j <= today else "future"
                if status == "missing":
                    warn("W_LOAN_REVIEW_MISSING")
                rate, source = st.rate, "held"
            _check_rate(rate)
            st.rate, st.source = rate, source
            reviews.append(ReviewPoint(j, due_j, status, rate))
        elif entry is not None:
            st.rate, st.source = entry.value, "rate"
        if entry is not None:
            consumed_rates.add(j)
        i_next = st.rate / HUNDRED * period
        if french and st.rate != previous_rate:
            recalc = True
        # reduce_term: keep A (or C) and look for the smallest number of remaining installments
        if reduce_term_kept:
            remaining = st.last - j
            found = fewest_installments(i_next, remaining)
            if found is None:
                warn("W_LOAN_TERM_NOT_REDUCED")
                recalc = True
            else:
                st.last = j + found
                if nov is None:
                    recalc = False  # A is kept even if the rate changed (SPEC 5.13.4)
        if recalc:
            st.pending = True
        # 5. a single recalculation (deferred to the end of a grace)
        if st.pending and not is_grace(j + 1):
            recalculate(i_next, st.last - j)

        # installment k = j + 1 (SPEC 5.13.2): f_k from d_{k−1}; installment 1 from d0 if the
        # first period is regular, else as a regular one ([add_months(d1, −s), d1]) plus X1
        k = j + 1
        due = installment_date(terms, k)
        rate_fraction = st.rate / HUNDRED
        dc = terms.grace_day_count if terms.grace_day_count and is_grace(k) else terms.day_count
        if k > 1:
            start = previous_due
        elif regular_first:
            start = terms.signed_on
        else:
            start = add_months(due, -s)
        grace_k = is_grace(k)
        # what happens inside the period, by date (a disbursement before a prepayment of its day):
        # disbursements, with interest by days from each one and owed from its date, and
        # prepayments, that reduce the debt the installment is worked out on (SPEC 16.3.12)
        irregular = k == 1 and not regular_first
        inside = _Period(rate_fraction, dc, previous_due, due, s, regular=not irregular)
        added = CENTS_ZERO
        added_interest = CENTS_ZERO
        while True:
            next_pre = between[0] if between and between[0].on < due else None
            if pending_disb and pending_disb[0].on <= (next_pre.on if next_pre else due):
                e = pending_disb.pop(0)
                amount = e.amount or CENTS_ZERO
                if k >= st.last:
                    raise LoanError("E_LOAN_EVENT_CONFLICT", _detail(e))
                added_interest += accrue(amount, rate_fraction, dc, e.on, due, s, regular=False)
                added += amount
                steps.append((e.on, st.balance + added))
                applied.append(
                    AppliedEvent(
                        e.id, j, e.on, "disbursement", amount, CENTS_ZERO, st.balance + added
                    )
                )
                continue
            if next_pre is None:
                break
            e = between.pop(0)
            amount, accrued, at_once = inside.prepay(e, st.balance, st.balance + added)
            st.balance -= amount
            left = st.balance + added
            steps.append((e.on, left))
            applied.append(
                AppliedEvent(
                    e.id, j, e.on, "prepayment", amount, e.fee or CENTS_ZERO, left, accrued, at_once
                )
            )
            if left == 0:
                st.cancelled = True
                break
            fewest: int | None = None
            if e.mode == "reduce_term":
                if grace_k:
                    raise LoanError("E_LOAN_EVENT_CONFLICT", {**_detail(e), "reason": "grace"})
                fewest = fewest_installments(i_next, st.last - j)
                if fewest is None:
                    warn("W_LOAN_TERM_NOT_REDUCED")
            if fewest is not None:
                st.last = j + fewest
                if added and k >= st.last:  # what was disbursed would be left unpaid
                    raise LoanError("E_LOAN_EVENT_CONFLICT", _detail(e))
            elif grace_k:
                st.pending = True  # when the grace ends
            else:
                recalculate(i_next, st.last - j)
        if st.cancelled:
            st.last = j
            break
        if added:
            recalc_at.add(k)
        interest = accrue(st.balance, rate_fraction, dc, start, due, s, regular=True)
        # what is paid on top of the interest of a regular period: the irregular first period and
        # the prepayments of this one. The principal of the installment does not depend on it.
        adjustment = CENTS_ZERO
        if irregular or inside.touched:
            adjustment = inside.unpaid(st.balance) - interest
        interest += added_interest
        if grace_k:
            principal = CENTS_ZERO
            payment = interest
        elif terms.system == "bullet":
            principal = st.balance if k == st.last else CENTS_ZERO
            payment = principal + interest
        elif french:
            principal = st.payment - interest
            if k == st.last or principal >= st.balance:
                principal = st.balance
                payment = principal + interest
            else:
                if principal < 0 and added:
                    # a disbursement in the period: its interest is paid, the payment is
                    # recalculated from the next installment
                    principal = CENTS_ZERO
                    payment = interest
                elif principal < 0:
                    raise LoanError("E_LOAN_NEGATIVE_AMORTIZATION", {"seq": k})
                else:
                    payment = st.payment
        else:  # german
            principal = st.capital
            if k == st.last or principal >= st.balance:
                principal = st.balance
            payment = principal + interest
        st.balance -= principal
        st.balance += added
        installments.append(
            Installment(
                seq=k,
                due=due,
                rate=st.rate,
                payment=payment + adjustment,
                interest=interest + adjustment,
                principal=principal,
                balance_after=st.balance,
                grace=grace_k,
                rate_source=st.source,
            )
        )
        steps.append((due, st.balance))
        previous_due = due
        if st.balance == 0 and not pending_disb:  # nothing owed and nothing left to disburse
            st.last = k
        j = k

    if pending_disb:  # after the last installment
        e = pending_disb[0]
        raise LoanError("E_LOAN_EVENT_CONFLICT", {"date": e.on.isoformat(), "kind": e.kind})
    # rows and events that never applied: after the end of the loan
    for jj, entry in rate_at.items():
        if jj not in consumed_rates:
            raise LoanError("E_LOAN_RATE_DATE", {"date": entry.effective_from.isoformat()})
    for jj, found_events in events_at.items():
        for e in found_events.values():
            if (jj, e.kind) not in consumed_events:
                raise LoanError("E_LOAN_EVENT_CONFLICT", _detail(e))
    if between:
        raise LoanError("E_LOAN_EVENT_CONFLICT", _detail(between[0]))
    return Schedule(
        terms=terms,
        installments=tuple(installments),
        events=tuple(applied),
        reviews=tuple(reviews),
        years=tuple(_year_totals(installments, applied)),
        warnings=tuple(warnings),
        balance_steps=tuple(steps),
    )


def _year_totals(
    installments: Sequence[Installment], events: Sequence[AppliedEvent]
) -> list[YearTotals]:
    sums: dict[int, list[Decimal]] = defaultdict(lambda: [CENTS_ZERO] * 5)
    for x in installments:
        row = sums[x.due.year]
        row[0] += x.payment
        row[1] += x.interest
        row[2] += x.principal
    for e in events:
        if e.kind == "prepayment":
            row = sums[e.on.year]
            row[1] += e.interest
            row[3] += e.principal
            row[4] += e.fee
    return [YearTotals(y, *v) for y, v in sorted(sums.items())]


# ---------------------------------------------------------------- queries


def outstanding(schedule: Schedule, on: date) -> Money:
    """D(d) (SPEC 5.13.4): 0 before the signing; P0 until d1; B_k from d_k (included), after the
    prepayment of that boundary; 0 from d_N. Principal only (no accrued interest)."""
    steps = schedule.balance_steps
    if not steps:  # pragma: no cover - a Schedule built by hand
        raise ValueError("schedule without balance steps")
    index = bisect_right([d for d, _ in steps], on)
    if index == 0:
        return ZERO
    return steps[index - 1][1]


def next_review(schedule: Schedule, today: date) -> ReviewPoint | None:
    """The first review boundary with d_j > today (SPEC 5.13.3)."""
    for r in schedule.reviews:
        if r.on > today:
            return r
    return None


def end_date(schedule: Schedule) -> date:
    """d_N, or the date of the cancellation."""
    cancelled = schedule.cancelled_on
    if cancelled is not None:
        return cancelled
    if schedule.installments:
        return schedule.installments[-1].due
    return schedule.terms.signed_on  # pragma: no cover - only a cancellation leaves none


__all__ = [
    "LOAN_ENTRIES_MAX",
    "LOAN_LIMIT",
    "LOAN_MAX_PAYMENTS",
    "LOAN_QUANTUM",
    "LOAN_RATE_MAX",
    "LOAN_RATE_MIN",
    "AppliedEvent",
    "Installment",
    "InterestCharge",
    "LoanEventRow",
    "LoanTerms",
    "PrepaymentTooMuchError",
    "RateEntry",
    "ReviewPoint",
    "Schedule",
    "YearTotals",
    "annuity",
    "boundary_of",
    "build_schedule",
    "days_30e_360",
    "end_date",
    "installment_date",
    "installment_dates",
    "next_review",
    "outstanding",
    "period_fraction",
    "review_boundaries",
    "step_months",
    "validate_terms",
]
