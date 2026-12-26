"""The hand-made book of SPEC 6.6.7 (all inventados) as inputs of ``find_matches``."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.imports.matching import CashLeg, InvestmentOp
from app.imports.types import SourceRef

C, A, F, S = 1, 2, 3, 4  # current (own cash), savings (own cash), fund account, brokerage on C


def d(text: str) -> date:
    return date.fromisoformat(f"2025-{text}")


def amt(text: str) -> Decimal:
    return Decimal(text)


def row(n: int) -> SourceRef:
    return SourceRef(1, n, None)


# stored movements m1..m12 (m7 has a manual income category: not an eligible leg)
M1 = CashLeg(1, A, d("03-04"), amt("1000.00"), "EUR")
M2 = CashLeg(2, A, d("03-12"), amt("250.00"), "EUR")
M3 = CashLeg(3, A, d("03-14"), amt("250.00"), "EUR")
M4 = CashLeg(4, A, d("03-21"), amt("-80.00"), "EUR")
M5 = CashLeg(5, A, d("03-25"), amt("100.00"), "EUR")
M6 = CashLeg(6, A, d("04-04"), amt("500.00"), "EUR")
M12 = CashLeg(12, A, d("03-19"), amt("700.00"), "EUR")
M8 = InvestmentOp(8, F, d("03-07"), amt("-300.00"), "EUR", None, True)
M9 = InvestmentOp(9, S, d("03-12"), amt("-500.00"), "EUR", C, False)
M10 = InvestmentOp(10, F, d("03-18"), amt("-700.00"), "EUR", None, True)

STORED_LEGS = [M1, M2, M3, M4, M5, M6, M12]
STORED_OPS = [M8, M9, M10]

R = {
    1: CashLeg(row(1), C, d("03-03"), amt("-1000.00"), "EUR"),
    2: CashLeg(row(2), C, d("03-10"), amt("-250.00"), "EUR"),
    3: CashLeg(row(3), C, d("03-20"), amt("80.00"), "EUR"),
    4: CashLeg(row(4), C, d("03-25"), amt("-99.99"), "EUR"),
    5: CashLeg(row(5), C, d("03-28"), amt("-500.00"), "EUR"),
    6: CashLeg(row(6), C, d("03-29"), amt("-40.00"), "EUR"),
    7: CashLeg(row(7), C, d("03-05"), amt("-300.00"), "EUR"),
    8: CashLeg(row(8), C, d("03-12"), amt("-500.00"), "EUR"),
    9: CashLeg(row(9), C, d("03-17"), amt("-700.00"), "EUR"),
}
FILE_LEGS = [R[n] for n in sorted(R)]
