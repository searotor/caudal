# Fixtures for caudal.no-float-in-calc (the rule is scoped to calc paths).
from decimal import Decimal
from typing import Final

# ok: caudal.no-float-in-calc
GOOD: Final = Decimal("1.3")
# ruleid: caudal.no-float-in-calc
BAD: Final = 1.3


# ruleid: caudal.no-float-in-calc
def bad_annotation(x: float) -> Decimal:
    return Decimal(x)


# ruleid: caudal.no-float-in-calc
def bad_return(x: Decimal) -> float:
    return x


def bad_cases(x):
    # ruleid: caudal.no-float-in-calc
    a = 1.5
    # ruleid: caudal.no-float-in-calc
    b = float(x)
    # ruleid: caudal.no-float-in-calc
    c = 1e-3
    # ruleid: caudal.no-float-in-calc
    d = isinstance(x, float)
    # ruleid: caudal.no-float-in-calc
    e = Decimal(0.1)
    return a, b, c, d, e


def good_cases(x: Decimal) -> Decimal:
    # ok: caudal.no-float-in-calc
    a = Decimal("1.5")
    # ok: caudal.no-float-in-calc
    b = 10
    # ok: caudal.no-float-in-calc
    c = "1.5 is a string"
    # ok: caudal.no-float-in-calc
    return x + a + b + len(c)
