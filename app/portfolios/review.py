"""The answer of each report in one line, for the page «Review» (SPEC 16.4.3). Only which sentence
and its figures: the page has the words. Nothing is worked out here that a report does not say.

Codes, by report. Any of them may be ``unknown``: `missing` says what is needed, and there is no
figure, because it would leave something out.

- result: ``result_gain`` or ``result_loss`` (total, instrument_id, gain, start, end), with the
  position that weighs most, whatever its sign, or None when there are only fees; ``result_none``.
- comparison: ``comparison_reference_more``, ``comparison_reference_less`` (difference, over 0),
  ``comparison_same``, all with reference_id, start, end, the two returns and whether it is cut
  before the end of the period; ``comparison_none``.
- allocation: of a portfolio, ``allocation_inside`` or ``allocation_outside`` (outside, contribution
  or None, switches, switched, still_outside after them, only_by_selling); of anything else,
  ``allocation_portfolios`` (portfolios, outside, unknown).
- sale: ``sale_range`` (amount, smallest, largest, positions), ``sale_short`` (amount: no position
  gives it), ``sale_none``.
- costs: ``costs_year`` (total, products, fees, pct), ``costs_none``.
- falls: ``falls_worst`` (pct, peak_on, trough_on, recovered_on or None, money, from_peak),
  ``falls_never``, ``falls_short`` (less than a year). All with equity_drop_pct and equity_drop.
- concentration: ``concentration_largest`` (instrument_id and pct or None, over, groups_over,
  guarantee_over),
  ``concentration_none``.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Final

from app.core.calc.numeric import ZERO, calc_context
from app.portfolios.planning import RebalanceReport, SaleReport
from app.portfolios.types import (
    ComparisonReport,
    ConcentrationReport,
    CostReport,
    FallsReport,
    Missing,
    ResultLine,
    ResultReport,
    ReviewLine,
)

HALF_CENT: Final = Decimal("0.005")


def main_line(lines: Sequence[ResultLine]) -> int | None:
    """Which one weighs most in the result, whatever its sign."""
    return max(range(len(lines)), key=lambda i: abs(lines[i].gain)) if lines else None


def result_line(r: ResultReport) -> ReviewLine:
    if r.missing:
        return ReviewLine("result", "unknown", missing=r.missing)
    top = main_line(r.lines)
    if top is None and r.total == 0:
        return ReviewLine("result", "result_none")
    main = None if top is None else r.lines[top]
    return ReviewLine(
        "result",
        "result_gain" if r.total >= 0 else "result_loss",
        {
            "total": r.total,
            "instrument_id": None if main is None else main.instrument_id,
            "gain": None if main is None else main.gain,
            "start": r.start,
            "end": r.end,
        },
    )


def comparison_line(r: ComparisonReport | None) -> ReviewLine:
    """None: no reference has been chosen."""
    if r is None:
        return ReviewLine("comparison", "unknown", missing=(Missing("reference"),))
    if r.missing:
        return ReviewLine("comparison", "unknown", missing=r.missing)
    if r.value_end is None or r.reference_end is None:
        return ReviewLine("comparison", "comparison_none")
    with calc_context():
        more = r.reference_end - r.value_end
    code = "comparison_reference_more" if more > 0 else "comparison_reference_less"
    return ReviewLine(
        "comparison",
        "comparison_same" if abs(more) < HALF_CENT else code,
        {
            "difference": abs(more),
            "reference_id": r.reference_id,
            "twr": r.twr,
            "reference_twr": r.reference_twr,
            "start": r.start,
            "end": r.compared_until or r.end,
            "cut": int(r.compared_until is not None),
        },
    )


def allocation_line(r: RebalanceReport) -> ReviewLine:
    if r.plan is None or r.missing:
        return ReviewLine("allocation", "unknown", missing=tuple(r.missing))
    outside = sum(x.outside for x in r.plan.deviations)
    if not outside:
        return ReviewLine("allocation", "allocation_inside")
    return ReviewLine(
        "allocation",
        "allocation_outside",
        {
            "outside": outside,
            "contribution": r.plan.contribution,
            "switches": len(r.plan.switches),
            "switched": sum((x.amount for x in r.plan.switches), ZERO),
            "still_outside": sum(x.outside for x in r.plan.after),
            "only_by_selling": len(r.plan.listed_over),
        },
    )


def allocations_line(reports: Sequence[RebalanceReport]) -> ReviewLine:
    """Of every portfolio with targets of a wider scope."""
    if not reports:
        return ReviewLine("allocation", "unknown", missing=(Missing("targets"),))
    lines = [allocation_line(x) for x in reports]
    return ReviewLine(
        "allocation",
        "allocation_portfolios",
        {
            "portfolios": len(lines),
            "outside": sum(x.code == "allocation_outside" for x in lines),
            "unknown": sum(x.code == "unknown" for x in lines),
        },
    )


def sale_line(r: SaleReport) -> ReviewLine:
    if r.missing:
        return ReviewLine("sale", "unknown", missing=tuple(r.missing))
    lines = [x for x in r.lines if not x.pension_plan]
    if not lines:
        return ReviewLine("sale", "sale_none")
    gains = [x.outcome.gain for x in lines if x.outcome is not None]  # as the report answers
    if not gains:
        return ReviewLine("sale", "sale_short", {"amount": r.amount})
    return ReviewLine(
        "sale",
        "sale_range",
        {
            "amount": r.amount,
            "smallest": min(gains),
            "largest": max(gains),
            "positions": len(gains),
        },
    )


def costs_line(r: CostReport) -> ReviewLine:
    if r.missing:
        return ReviewLine("costs", "unknown", missing=r.missing)
    with calc_context():
        total = r.products + r.fees
    if not r.lines and total == 0:
        return ReviewLine("costs", "costs_none")
    return ReviewLine(
        "costs",
        "costs_year",
        {"total": total, "products": r.products, "fees": r.fees, "pct": r.pct_of_value},
    )


def falls_line(r: FallsReport) -> ReviewLine:
    short = tuple(x for x in r.missing if x.code == "history")
    if len(short) != len(r.missing):
        return ReviewLine("falls", "unknown", missing=r.missing)
    drop = {"equity_drop_pct": r.equity_drop_pct, "equity_drop": r.equity_drop}
    if short:
        return ReviewLine("falls", "falls_short", {**drop}, short)
    if r.worst is None:
        return ReviewLine("falls", "falls_never", {**drop})
    return ReviewLine(
        "falls",
        "falls_worst",
        {
            **drop,
            "pct": r.worst.pct,
            "peak_on": r.worst.peak_on,
            "trough_on": r.worst.trough_on,
            "recovered_on": r.worst.recovered_on,
            "money": r.worst_today,
            "from_peak": r.from_peak,
        },
    )


def concentration_line(r: ConcentrationReport) -> ReviewLine:
    if r.missing:
        return ReviewLine("concentration", "unknown", missing=r.missing)
    guarantee_over = sum(x.over for x in r.guarantee)
    if not r.by_instrument and not guarantee_over:
        return ReviewLine("concentration", "concentration_none")
    first = r.by_instrument[0] if r.by_instrument else None  # None: only cash
    return ReviewLine(
        "concentration",
        "concentration_largest",
        {
            "instrument_id": None if first is None else int(first.key),
            "pct": None if first is None else first.pct,
            "over": sum(x.over for x in r.by_instrument),
            "groups_over": sum(
                x.over for lines in (r.by_institution, r.by_class, r.by_currency) for x in lines
            ),
            "guarantee_over": guarantee_over,
        },
    )
