"""Pure calculation engine of Caudal (SPEC 5, 8.4): no database, no network, no float."""

from app.core.calc.cache import (
    AccountDayRow,
    FlowRow,
    account_day_rows,
    flow_rows,
    points_from_cache,
    value_from_cache,
)
from app.core.calc.engine import Calculator, Fragment, LotEvent, movement_order_key
from app.core.calc.flags import (
    CalcError,
    Flag,
    InvalidSplit,
    NegativeUnits,
    SplitWithoutUnits,
    TransferOrder,
    XirrNoSolution,
)
from app.core.calc.model import FxMissing
from app.core.calc.numeric import CALC_CONTEXT, calc_context
from app.core.calc.reconcile import opening_cost_estimated, opening_from_snapshot, reconcile
from app.core.calc.returns import annualize, twr, twr_detail, xirr
from app.core.calc.series import MappingFxSeries, MappingPriceSeries
from app.core.calc.transfers import (
    W_TRANSFER_GROUP_INVALID,
    GroupShape,
    GroupWarning,
    TransferGroup,
)

__all__ = [
    "CALC_CONTEXT",
    "W_TRANSFER_GROUP_INVALID",
    "AccountDayRow",
    "CalcError",
    "Calculator",
    "Flag",
    "FlowRow",
    "Fragment",
    "FxMissing",
    "GroupShape",
    "GroupWarning",
    "InvalidSplit",
    "LotEvent",
    "MappingFxSeries",
    "MappingPriceSeries",
    "NegativeUnits",
    "SplitWithoutUnits",
    "TransferGroup",
    "TransferOrder",
    "XirrNoSolution",
    "account_day_rows",
    "annualize",
    "calc_context",
    "flow_rows",
    "movement_order_key",
    "opening_cost_estimated",
    "opening_from_snapshot",
    "points_from_cache",
    "reconcile",
    "twr",
    "twr_detail",
    "value_from_cache",
    "xirr",
]
