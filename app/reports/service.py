"""The reports of SPEC 5.11 and 5.12: read only, `viewer` and `admin` (`guest` gets
``PermissionError("E_FORBIDDEN")``).

Every method returns the dictionary that both the page and its `.json` use: amounts and
percentages as 2-decimal strings, months `yyyy-mm`, server-built links. The only write is the
`report.export` audit row (the report, the format and the number of rows).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.cashflow.categories import Categories
from app.cashflow.counted import Counted, load_counted
from app.cashflow.counterparties import effective_groups, plain_name
from app.cashflow.errors import CashflowDomainError
from app.core.calc.cashflow import add_months, month_end, month_start
from app.core.calc.extraordinary import suggest_extraordinary
from app.core.calc.fx_gaps import tolerant_calculator
from app.core.calc.model import Direction
from app.core.calc.numeric import calc_context
from app.core.calc.periods import Period, period_start
from app.core.calc.reports import (
    BreakdownRow,
    CompareMode,
    Flow,
    FlowNode,
    PeriodKind,
    RankRow,
    ReportCalculator,
    ReportError,
    ReportFilter,
    heaviest_month,
    period_bounds,
    reference_period,
    value_by_group,
)
from app.core.roles import require_viewer
from app.core.suggest import significant_words
from app.core.types import Actor, Scope, ScopeKind
from app.db import models as m
from app.db.audit import AuditAction, write_audit
from app.db.clock import local_today_factory
from app.db.generation_cache import GenerationCache
from app.db.repository import SqlLedgerRepository
from app.forecast.present import money, month_text, percent
from app.reports.export import ReportTable, export_table
from app.reports.layout import sankey_layout
from app.reports.links import Scope as LinkScope
from app.wealth.networth import has_wealth, point, wealth_day
from app.wealth.splits import load_splits
from app.wealth.state import load_wealth

W_REPORT_IN_PROGRESS: Final = "W_REPORT_IN_PROGRESS"
W_REPORT_UNASSIGNED_ACCOUNTS: Final = "W_REPORT_UNASSIGNED_ACCOUNTS"
SERIES_MONTHS: Final = (12, 24, 36)
CANDIDATES_SHOWN: Final = 50
MAX_NETWORTH_POINTS: Final = 400
SANKEY_SIZE: Final = (900, 480)
PERIOD_MARGIN_MONTHS: Final = 14  # read before a period (SPEC 5.11)
ZERO = Decimal(0)

EXPORT_REPORTS: Final = (
    "breakdown",
    "category",
    "compare",
    "flow",
    "heatmap",
    "counterparties",
    "savings_rate",
    "fixed_variable",
)
Side = Literal["income", "expense"]

# Column titles of the exported files (es, en): fixed texts, never built from data.
_TITLES: Final[Mapping[str, tuple[str, str]]] = {
    "side": ("Tipo", "Side"),
    "category": ("Categoría", "Category"),
    "subcategory": ("Subcategoría", "Subcategory"),
    "value": ("Importe", "Amount"),
    "pct": ("%", "%"),
    "ref": ("Referencia", "Reference"),
    "diff": ("Diferencia", "Difference"),
    "diff_pct": ("Diferencia %", "Difference %"),
    "month": ("Mes", "Month"),
    "ma3": ("Media de 3 meses", "3-month average"),
    "node": ("Concepto", "Item"),
    "column": ("Lado", "Column"),
    "total": ("Total", "Total"),
    "counterparty": ("Contraparte", "Counterparty"),
    "count": ("Movimientos", "Movements"),
    "income": ("Ingresos", "Income"),
    "expense": ("Gastos", "Expenses"),
    "savings": ("Ahorro", "Savings"),
    "rate": ("Tasa de ahorro %", "Savings rate %"),
    "rate_12m": ("Tasa de 12 meses %", "12-month rate %"),
    "fixed": ("Fijos", "Fixed"),
    "variable": ("Variables", "Variable"),
    "uncategorized": ("Sin categoría", "Uncategorized"),
    "refund": ("Reembolso neto", "Net refund"),
    "deficit": ("Déficit (del patrimonio)", "Deficit (from wealth)"),
    "others": ("Otras", "Others"),
    "no_counterparty": ("Sin contraparte", "No counterparty"),
    "left": ("Origen", "Source"),
    "right": ("Destino", "Destination"),
}


class ReportServiceError(CashflowDomainError):
    """A refused report request; `code` is a closed ``E_*`` code."""


class _Query(BaseModel):
    model_config = ConfigDict(
        extra="forbid", hide_input_in_errors=True, str_strip_whitespace=True, populate_by_name=True
    )

    @model_validator(mode="before")
    @classmethod
    def _blank_is_absent(cls, data: Any) -> Any:
        """A GET form sends its empty boxes."""
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if v != ""}
        return data


def _as_list(value: object) -> object:
    return value if isinstance(value, list | tuple) else [value]


class AccountQuery(_Query):
    account: list[int] = Field(default_factory=list, max_length=50)
    holder: list[int] = Field(default_factory=list, max_length=20)

    @field_validator("account", "holder", "category", mode="before", check_fields=False)
    @classmethod
    def _lists(cls, value: object) -> object:
        return _as_list(value)

    @field_validator("account", "holder", "category", check_fields=False)
    @classmethod
    def _ids(cls, value: list[int]) -> list[int]:
        if any(not 1 <= v <= 2**62 for v in value):
            raise ValueError("id")
        return sorted(set(value))


class ReportQuery(AccountQuery):
    """The common filters of SPEC 5.11."""

    period: PeriodKind = "month"
    ref: str | None = Field(default=None, max_length=8)
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None
    category: list[int] = Field(default_factory=list, max_length=200)
    uncat: int | None = Field(default=None, ge=0, le=1)
    compare: CompareMode = "none"


class XoQuery(ReportQuery):
    """The reports that can leave the extraordinary movements out (16.2.6)."""

    xo: int | None = Field(default=None, ge=0, le=1)


class SideQuery(ReportQuery):
    side: Side = "expense"


class CounterpartyQuery(SideQuery):
    exact: int | None = Field(default=None, ge=0, le=1)  # the exact text, nothing joined


class SeriesQuery(AccountQuery):
    end: str | None = Field(default=None, max_length=7)
    months: int = 12
    xo: int | None = Field(default=None, ge=0, le=1)


class NetWorthQuery(_Query):
    range: Literal["1y", "5y", "all"] = "1y"
    group: Literal["kind", "asset_class"] = "kind"


class ExportQuery(XoQuery):
    exact: int | None = Field(default=None, ge=0, le=1)
    report: str = Field(max_length=20)
    format: str = Field(max_length=4)
    side: Side = "expense"
    id: int | None = Field(default=None, ge=1, le=2**62)
    end: str | None = Field(default=None, max_length=7)
    months: int = 12


@dataclass(frozen=True)
class _Loaded:
    counted: Counted
    names: dict[int, str]
    full_names: dict[int, str]  # with their parent, for a name out of the tree
    filter: ReportFilter
    scope: LinkScope
    unassigned: int
    today: date


class ReportsService:
    def __init__(
        self,
        factory: sessionmaker[Session],
        *,
        secret: bytes,
        today: Callable[[], date] | None = None,
        engine: Callable[[Actor], Any] | None = None,
    ) -> None:
        self._factory = factory
        self._secret = secret
        self._today = today or local_today_factory(factory)
        self._repo = SqlLedgerRepository(factory)
        self._categories = Categories(factory)
        self._engine = engine  # the summary's cached ledger and calculator
        self._notes: GenerationCache[tuple[date, str, str], dict[str, Any]] = GenerationCache(8)

    # ------------------------------------------------------------------ loading

    def _load(
        self,
        actor: Actor,
        query: AccountQuery,
        locale: str,
        start: date,
        end: date,
        since: date,
        text_keys: bool = False,
    ) -> _Loaded:
        tree = self._categories.tree(actor, locale, include_archived=True)
        names = {c.id: c.name for c in tree}
        wanted = getattr(query, "category", [])
        uncat = getattr(query, "uncat", None)
        with self._factory() as session:
            counted = load_counted(
                session, self._secret, since=since, until=end, text_keys=text_keys
            )
            weights, unassigned = self._weights(session, query)
        categories: frozenset[int] | None = None
        if wanted:
            if any(c not in counted.categories for c in wanted):
                raise ReportServiceError("E_REPORT_FILTER")
            categories = frozenset(
                cid
                for cid, info in counted.categories.items()
                if cid in wanted or info.parent_id in wanted
            )
        include = uncat == 1 if wanted else uncat != 0
        return _Loaded(
            counted,
            names,
            {c.id: c.full_name for c in tree},
            ReportFilter(start, end, weights, categories, include, getattr(query, "xo", None) == 1),
            LinkScope(tuple(query.account), tuple(query.holder)),
            unassigned,
            self._today(),
        )

    @staticmethod
    def _weights(session: Session, query: AccountQuery) -> tuple[dict[int, Decimal], int]:
        tracked = set(
            session.scalars(select(m.Account.id).where(m.Account.track_cashflow.is_(True)))
        )
        if query.account:
            if not set(query.account) <= tracked:
                raise ReportServiceError("E_REPORT_FILTER")
            tracked = set(query.account)
        if not query.holder:
            return {a: Decimal(1) for a in tracked}, 0
        known = set(session.scalars(select(m.Holder.id)))
        if not set(query.holder) <= known:
            raise ReportServiceError("E_REPORT_FILTER")
        shares: dict[int, Decimal] = {}
        owned: set[int] = set()
        for account, holder, pct in session.execute(
            select(m.AccountHolder.account_id, m.AccountHolder.holder_id, m.AccountHolder.share_pct)
        ):
            owned.add(account)
            if holder in query.holder:
                shares[account] = shares.get(account, ZERO) + pct / Decimal(100)
        weights = {a: w for a, w in shares.items() if a in tracked}
        return weights, len(tracked - owned)

    def _period(
        self, actor: Actor, q: ReportQuery, locale: str, *, text_keys: bool = False
    ) -> tuple[_Loaded, ReportCalculator, date, date]:
        require_viewer(actor)
        try:
            start, end = period_bounds(q.period, q.ref, q.from_, q.to, self._today())
        except ReportError as error:
            raise ReportServiceError(error.code) from None
        # Only what the figures read: the period, the margin of the heat map, the series and
        # its moving average and year to date (14 months) and the reference of a comparison.
        since = add_months(month_start(start), -PERIOD_MARGIN_MONTHS)
        reference = reference_period(q.period, start, end, q.compare)
        if reference is not None:
            since = min(since, reference[0])
        loaded = self._load(actor, q, locale, start, end, since, text_keys)
        return loaded, self._calculator(loaded), start, end

    @staticmethod
    def _calculator(loaded: _Loaded) -> ReportCalculator:
        counted = loaded.counted
        return ReportCalculator(counted.rows, counted.categories, counted.first_month)

    # ------------------------------------------------------------------ links

    @staticmethod
    def _selected_ids(loaded: _Loaded, category_id: int) -> list[int]:
        """The categories of the node that the filter lets through."""
        chosen = loaded.filter.categories
        if chosen is None or category_id in chosen:
            return [category_id]
        categories = loaded.counted.categories
        return sorted(
            c for c, i in categories.items() if i.parent_id == category_id and c in chosen
        )

    def _href(
        self,
        loaded: _Loaded,
        start: date,
        end: date,
        side: str,
        nodes: Sequence[int | None],
    ) -> str | None:
        """Link to the movements of these category nodes (None = uncategorized)."""
        ids: set[int] = set()
        for node in nodes:
            if node is not None:
                ids.update(self._selected_ids(loaded, node))
        uncategorized = side if None in nodes else None
        if not ids and uncategorized is None:
            return None
        return loaded.scope.href(start, end, categories=ids, uncategorized=uncategorized)

    def _set_aside(
        self,
        loaded: _Loaded,
        calc: ReportCalculator,
        start: date,
        end: date,
        *,
        only: ReportFilter | None = None,
        sides: Sequence[Side] = ("income", "expense"),
    ) -> dict[str, Any]:
        """`set_aside` of the answer, only with the switch on: what was left out, linked."""
        chosen = only or loaded.filter
        if not chosen.without_extraordinary:
            return {}
        found = calc.set_aside(chosen, start, end)
        out = {}
        for side in sides:
            left = found[side]
            href = self._href(loaded, start, end, side, list(left.category_ids))
            out[side] = {
                "value": money(left.value),
                "count": len(left.movement_ids),
                "href": None if href is None else f"{href}&extra=yes",
            }
        return {"set_aside": out}

    def _all_href(self, loaded: _Loaded, start: date, end: date, **extra: str) -> str:
        """Every counted movement the filters let through."""
        chosen = loaded.filter.categories
        if chosen is None and loaded.filter.include_uncategorized:
            return loaded.scope.href(start, end, **extra)  # type: ignore[arg-type]
        if chosen is None:
            chosen = frozenset(
                c for c, i in loaded.counted.categories.items() if i.kind != "internal"
            )
        side = extra.get("side")
        uncategorized = side if loaded.filter.include_uncategorized else None
        return loaded.scope.href(
            start,
            end,
            categories=chosen,
            uncategorized=uncategorized,
            cp=extra.get("cp"),
            cpt=extra.get("cpt"),
            cpg=extra.get("cpg"),
            side=side,
        )

    # ------------------------------------------------------------------ common

    def _meta(self, loaded: _Loaded, q: ReportQuery, start: date, end: date) -> dict[str, Any]:
        period: dict[str, Any] = {
            "kind": q.period,
            "start": start,
            "end": end,
            "in_progress": end > loaded.today,
        }
        if q.period == "range":
            days = (end - start).days + 1
            step = timedelta(days=days)
            period.update(
                prev_from=start - step,
                prev_to=end - step,
                next_from=start + step,
                next_to=end + step,
            )
        else:
            months = {"month": 1, "quarter": 3, "year": 12, "last12": 1}[q.period]
            anchor = month_start(end) if q.period == "last12" else start
            for key, value in (
                ("ref", anchor),
                ("prev_ref", add_months(anchor, -months)),
                ("next_ref", add_months(anchor, months)),
            ):
                if q.period == "quarter":
                    period[key] = f"{value.year:04d}-q{(value.month - 1) // 3 + 1}"
                elif q.period == "year":
                    period[key] = f"{value.year:04d}"
                else:
                    period[key] = month_text(value)
        return {
            "currency": loaded.counted.base,
            "period": period,
            "unassigned_accounts": loaded.unassigned,
            "warnings": self._warnings(loaded, end),
        }

    @staticmethod
    def _warnings(loaded: _Loaded, end: date) -> list[Any]:
        out: list[Any] = []
        if end > loaded.today:
            out.append(W_REPORT_IN_PROGRESS)
        if loaded.unassigned:
            out.append({"code": W_REPORT_UNASSIGNED_ACCOUNTS, "count": loaded.unassigned})
        return out

    # ------------------------------------------------------------------ breakdown

    def breakdown(self, actor: Actor, q: ReportQuery, *, locale: str = "es") -> dict[str, Any]:
        loaded, calc, start, end = self._period(actor, q, locale)
        report = calc.breakdown(loaded.filter, compare=q.compare, kind=q.period)

        def row(side: str, r: BreakdownRow) -> dict[str, Any]:
            return {
                "category_id": r.category_id,
                "level": r.level,
                "name": loaded.names.get(r.category_id or 0),
                "value": money(r.value),
                "pct": percent(r.pct),
                "ref": money(r.ref),
                "diff": money(r.diff),
                "diff_pct": percent(r.diff_pct),
                "href": self._href(loaded, start, end, side, [r.category_id]),
                "children": [row(side, c) for c in r.children],
            }

        with calc_context():
            sides = {}
            for name, side in (("income", report.income), ("expense", report.expense)):
                sides[name] = {
                    "total": money(side.total),
                    "rows": [row(name, r) for r in side.rows],
                    "ref": money(side.ref),
                    "diff": money(side.diff),
                    "diff_pct": percent(side.diff_pct),
                    "href": self._href(
                        loaded, start, end, name, [r.category_id for r in side.rows]
                    ),
                }
            return {
                **self._meta(loaded, q, start, end),
                **sides,
                **self._set_aside(loaded, calc, start, end),
                "savings": money(report.savings),
                "savings_rate": percent(report.savings_rate),
                "compare": None
                if q.compare == "none"
                else {"mode": q.compare, "start": report.ref_start, "end": report.ref_end},
            }

    # ------------------------------------------------------------------ one category

    def category(
        self, actor: Actor, category_id: int, q: ReportQuery, *, locale: str = "es"
    ) -> dict[str, Any]:
        loaded, calc, start, end = self._period(actor, q, locale)
        info = loaded.counted.categories.get(category_id)
        if info is None:
            raise ReportServiceError("E_CATEGORY_NOT_FOUND")
        if info.kind == "internal":
            raise ReportServiceError("E_REPORT_FILTER")
        only = ReportFilter(
            start, end, loaded.filter.weights, None, False, loaded.filter.without_extraordinary
        )
        try:
            series = calc.category_series(only, category_id)
        except ReportError as error:
            raise ReportServiceError(error.code) from None
        scope = loaded.scope
        # the months of the table, which are twelve when the period is one month
        first, last = series.points[0].month, month_end(series.points[-1].month)
        ids = frozenset(
            c for c, i in loaded.counted.categories.items() if category_id in (c, i.parent_id)
        )
        mine = ReportFilter(first, last, only.weights, ids, False, only.without_extraordinary)
        with calc_context():
            return {
                **self._meta(loaded, q, start, end),
                **self._set_aside(loaded, calc, first, last, only=mine, sides=(series.side,)),
                "category_id": category_id,
                "name": loaded.names.get(category_id),
                "side": series.side,
                "points": [
                    {
                        "month": month_text(p.month),
                        "value": money(p.value),
                        "ma3": money(p.ma3),
                        "href": scope.href(p.month, month_end(p.month), categories=[category_id]),
                    }
                    for p in series.points
                ],
                "total": money(series.total),
                "mean": money(series.mean),
                "max": {"month": month_text(series.max.month), "value": money(series.max.value)},
                "min": {"month": month_text(series.min.month), "value": money(series.min.value)},
                "ytd": money(series.ytd),
            }

    # ------------------------------------------------------------------ comparison

    def compare(self, actor: Actor, q: ReportQuery, *, locale: str = "es") -> dict[str, Any]:
        if q.compare == "none":
            require_viewer(actor)
            raise ReportServiceError("E_REPORT_FILTER")
        loaded, calc, start, end = self._period(actor, q, locale)
        report = calc.compare(loaded.filter, q.compare, q.period)

        def figures(r: Any) -> dict[str, Any]:
            return {
                "value": money(r.value),
                "ref": money(r.ref),
                "diff": money(r.diff),
                "diff_pct": percent(r.diff_pct),
            }

        with calc_context():
            return {
                **self._meta(loaded, q, start, end),
                **self._set_aside(loaded, calc, start, end),
                "mode": q.compare,
                "ref_start": report.ref_start,
                "ref_end": report.ref_end,
                **{
                    side: [
                        {
                            "category_id": r.category_id,
                            "name": loaded.names.get(r.category_id or 0),
                            **figures(r),
                            "href": self._href(loaded, start, end, side, [r.category_id]),
                        }
                        for r in rows
                    ]
                    for side, rows in (("income", report.income), ("expense", report.expense))
                },
                "totals": {k: figures(v) for k, v in report.totals.items()},
            }

    # ------------------------------------------------------------------ flow

    def flow(self, actor: Actor, q: ReportQuery, *, locale: str = "es") -> dict[str, Any]:
        loaded, calc, start, end = self._period(actor, q, locale)
        report = calc.flow(loaded.filter)
        with calc_context():
            return {
                **self._meta(loaded, q, start, end),
                "left": [self._node(loaded, n, start, end) for n in report.left],
                "right": [self._node(loaded, n, start, end) for n in report.right],
                "total": money(report.total),
                "geometry": self._geometry(loaded, report),
            }

    def _node(self, loaded: _Loaded, node: FlowNode, start: date, end: date) -> dict[str, Any]:
        href = None
        if node.side is not None:
            href = self._href(loaded, start, end, node.side, [node.category_id])
        return {
            "key": node.key,
            "label_kind": node.label_kind,
            "category_id": node.category_id,
            "name": loaded.names.get(node.category_id or 0),
            "value": money(node.value),
            "href": href,
        }

    @staticmethod
    def _geometry(loaded: _Loaded, report: Flow) -> dict[str, Any]:
        geometry = sankey_layout(report, *SANKEY_SIZE)
        names = loaded.names
        return {
            "width": geometry.width,
            "height": geometry.height,
            "nodes": [{**asdict(n), "name": names.get(n.category_id or 0)} for n in geometry.nodes],
            "links": [asdict(x) for x in geometry.links],
        }

    # ------------------------------------------------------------------ heat map

    def heatmap(
        self, actor: Actor, q: ReportQuery, side: Side = "expense", *, locale: str = "es"
    ) -> dict[str, Any]:
        loaded, calc, start, end = self._period(actor, q, locale)
        try:
            report = calc.heatmap(loaded.filter, side)
        except ReportError as error:
            raise ReportServiceError(error.code) from None
        with calc_context():
            return {
                **self._meta(loaded, q, start, end),
                "side": side,
                "months": [month_text(d) for d in report.months],
                "rows": [
                    {
                        "category_id": r.category_id,
                        "name": loaded.names.get(r.category_id or 0),
                        "cells": [
                            {
                                "value": money(c.value),
                                "heat": c.heat,
                                "href": self._href(
                                    loaded, month, month_end(month), side, [r.category_id]
                                ),
                            }
                            for month, c in zip(report.months, r.cells, strict=True)
                        ],
                        "total": money(r.total),
                    }
                    for r in report.rows
                ],
                "col_totals": [money(v) for v in report.col_totals],
                "total": money(report.total),
            }

    # ------------------------------------------------------------------ counterparties

    def counterparties(
        self, actor: Actor, q: ReportQuery, side: Side = "expense", *, locale: str = "es"
    ) -> dict[str, Any]:
        """Texts that are the same counterparty share a row (16.2.7), unless `q` asks for the
        exact text (`CounterpartyQuery.exact`)."""
        exact = getattr(q, "exact", None) == 1
        loaded, calc, start, end = self._period(actor, q, locale, text_keys=not exact)
        groups: dict[str, int] = {}
        names: dict[int, str] = {}
        if not exact:
            with self._factory() as session:
                groups = effective_groups(session)
                rows = session.execute(select(m.CounterpartyGroup.id, m.CounterpartyGroup.name))
                names = {ident: name for ident, name in rows}
        report = calc.counterparties(loaded.filter, side, groups=None if exact else groups)
        texts = loaded.counted.texts
        by_id = {r.movement_id: r for r in loaded.counted.rows}

        def label(ids: Sequence[int]) -> str | None:
            first = by_id[ids[0]]
            party, concept = texts[first.movement_id]
            return party if first.cp_key is not None else concept if first.desc_key else None

        def row(r: RankRow) -> dict[str, Any]:
            extra: dict[str, Any] = {}
            text: str | None
            link: dict[str, str] | None
            if r.group_id is not None:
                text = names[r.group_id]
                link = {"cpg": str(r.group_id)}
                extra = {"group_id": r.group_id}
            elif r.text_key is not None:
                party, concept = texts[r.movement_ids[-1]]  # as written the last time, no reference
                text = plain_name((party if significant_words(party) else concept) or "")
                link = {"cpt": r.text_key}
            else:
                text = None if r.key is None else label(r.movement_ids)
                link = None if r.key is None else {"cp": r.key}
            return {
                "key": r.key,
                "label": text,
                "count": r.count,
                "value": money(r.value),
                "pct": percent(r.pct),
                "href": None
                if link is None
                else self._all_href(loaded, start, end, side=side, **link),
                **extra,
            }

        with calc_context():
            return {
                **self._meta(loaded, q, start, end),
                "side": side,
                "rows": [row(r) for r in report.rows],
                "others": {
                    "count": report.others_count,
                    "value": money(report.others_value),
                    "pct": percent(report.others_pct),
                },
                "total": money(report.total),
            }

    # ------------------------------------------------------------------ 5.12

    def networth(
        self, actor: Actor, span: Period, group: Literal["kind", "asset_class"]
    ) -> dict[str, Any]:
        require_viewer(actor)
        if self._engine is not None:
            engine = self._engine(actor)
            today, ledger, calc, gaps = engine.today, engine.ledger, engine.calc, engine.gaps
        else:
            today = self._today()
            ledger, calc, gaps = tolerant_calculator(self._repo.load(today))
        firsts = [calc.first_activity(a) for a in ledger.accounts]
        first = min((d for d in firsts if d is not None), default=None)
        start = period_start(span, today, first_activity=first)
        dates: list[date] = []
        month = month_start(start)
        while (end := month_end(month)) < today:
            if end >= start:
                dates.append(end)
            month = add_months(month, 1)
        dates = [*dates[-(MAX_NETWORTH_POINTS - 1) :], today]
        household = Scope(ScopeKind.HOUSEHOLD)
        with self._factory() as session:
            state = load_wealth(session, today) if has_wealth(session) else None
        with calc_context():
            totals = [calc.value(household, d) for d in dates]
            points = [
                None if state is None else point(state, wealth_day(state, d), d, total)
                for d, total in zip(dates, totals, strict=True)
            ]
            values = [
                value_by_group(calc, d, group, wealth=w) for d, w in zip(dates, points, strict=True)
            ]
            totals = [t if w is None else w.net for t, w in zip(totals, points, strict=True)]
            groups = sorted({k for v in values for k in v}, key=lambda k: (k != "cash", k))
            return {
                "currency": ledger.base_currency,
                "range": span,
                "group": group,
                "groups": groups,
                "warnings": ["E_FX_MISSING"] if gaps else [],
                "points": [
                    {
                        "date": d,
                        "values": {g: money(v.get(g, ZERO)) for g in groups},
                        "total": money(total),
                    }
                    for d, v, total in zip(dates, values, totals, strict=True)
                ],
            }

    def _series(
        self, actor: Actor, q: SeriesQuery, locale: str, *, margin: int, complete: bool = False
    ) -> tuple[_Loaded, ReportCalculator, date]:
        require_viewer(actor)
        if q.months not in SERIES_MONTHS:
            raise ReportServiceError("E_REPORT_RANGE")
        today = self._today()
        if q.end is None:
            end = add_months(month_start(today), -1)
        else:
            try:
                end = period_bounds("month", q.end, None, None, today)[0]
            except ReportError as error:
                raise ReportServiceError(error.code) from None
        if complete:  # the savings rate of half a month says nothing
            end = min(end, add_months(month_start(today), -1))
        start = add_months(end, -(q.months - 1))
        since = add_months(start, -margin)
        loaded = self._load(actor, q, locale, start, month_end(end), since)
        return loaded, self._calculator(loaded), end

    def _side_href(self, loaded: _Loaded, month: date, side: str) -> str:
        """Every counted movement of one side in the month."""
        chosen = loaded.filter.categories
        ids = [
            c
            for c, i in loaded.counted.categories.items()
            if i.kind == side and i.parent_id is None and (chosen is None or c in chosen)
        ]
        uncategorized = side if loaded.filter.include_uncategorized else None
        return loaded.scope.href(
            month, month_end(month), categories=ids, uncategorized=uncategorized
        )

    def _series_meta(self, loaded: _Loaded, q: SeriesQuery, end: date) -> dict[str, Any]:
        return {
            "currency": loaded.counted.base,
            "end": month_text(end),
            "months": q.months,
            "unassigned_accounts": loaded.unassigned,
            "warnings": self._warnings(loaded, month_end(end)),
        }

    def savings_rate(self, actor: Actor, q: SeriesQuery, *, locale: str = "es") -> dict[str, Any]:
        loaded, calc, end = self._series(actor, q, locale, margin=11, complete=True)
        with calc_context():
            return {
                **self._series_meta(loaded, q, end),
                **self._set_aside(loaded, calc, loaded.filter.start, month_end(end)),
                "points": [
                    {
                        "month": month_text(p.month),
                        "income": money(p.income),
                        "expense": money(p.expense),
                        "savings": money(p.savings),
                        "rate": percent(p.rate),
                        "rate_12m": percent(p.rate_12m),
                        "href": self._all_href(loaded, p.month, month_end(p.month)),
                        "income_href": self._side_href(loaded, p.month, "income"),
                        "expense_href": self._side_href(loaded, p.month, "expense"),
                    }
                    for p in calc.savings_rate(loaded.filter, end, q.months)
                ],
            }

    def savings_notes(self, actor: Actor, q: SeriesQuery, *, locale: str = "es") -> dict[str, Any]:
        """What the page of the savings rate says besides its figures (16.2.6): the month that
        weighs most in the average and the movements that look extraordinary. Not in the JSON.
        They read two more years of the book, so they are kept until the next write; the result is
        shared between requests: only to be read."""
        require_viewer(actor)
        return self._notes.get(
            (self._today(), q.model_dump_json(), locale),
            lambda: self._build_savings_notes(actor, q, locale),
        )

    def _build_savings_notes(self, actor: Actor, q: SeriesQuery, locale: str) -> dict[str, Any]:
        loaded, calc, end = self._series(actor, q, locale, margin=11, complete=True)
        start = loaded.filter.start
        with calc_context():
            heaviest = heaviest_month(calc.savings_rate(loaded.filter, end, q.months))
        with self._factory() as session:
            # The year each expense is compared with, and one more to know if the data is older.
            counted = load_counted(
                session,
                self._secret,
                since=add_months(start, -24),
                until=month_end(end),
                text_keys=True,
            )
            weights, _ = self._weights(session, AccountQuery())
            decided = set(
                session.scalars(select(m.Movement.id).where(m.Movement.extraordinary.is_not(None)))
            )
        rows = [r for r in counted.rows if r.account_id in weights]

        def candidates(side: Direction) -> tuple[list[dict[str, Any]], int]:
            usual = suggest_extraordinary(rows, counted.categories, side=side)
            found: dict[int, dict[str, Any]] = {}
            for r in rows:
                if (
                    r.movement_id in usual
                    and r.movement_id not in decided
                    and r.side == side
                    and start <= r.on <= month_end(end)
                    and loaded.filter.weights.get(r.account_id)
                ):
                    party, concept = counted.texts[r.movement_id]
                    entry = found.setdefault(
                        r.movement_id,
                        {
                            "id": r.movement_id,
                            "date": r.on,
                            "category": loaded.full_names.get(r.category_id or 0),
                            "text": party or concept,
                            "value": ZERO,
                            "usual": money(usual[r.movement_id]),
                        },
                    )
                    entry["value"] += r.value
            out = sorted(found.values(), key=lambda c: (c["date"], c["id"]), reverse=True)
            for c in out:
                c["value"] = money(c["value"])
            return out[:CANDIDATES_SHOWN], max(0, len(out) - CANDIDATES_SHOWN)

        expenses, more = candidates("expense")
        income, more_income = candidates("income")
        return {
            "currency": counted.base,
            "heaviest": None
            if heaviest is None
            else {"month": month_text(heaviest.month), "rate": percent(heaviest.rate)},
            "candidates": expenses,
            "more": more,
            "income": income,
            "more_income": more_income,
        }

    def _linked_recurring(self) -> frozenset[int]:
        """Movements that are fixed by their link: recurring planned expenses and loan
        payments (SPEC 5.12). What the bank took out of a disbursement is paid only once."""
        with self._factory() as session:
            disbursed = session.scalars(
                select(m.LoanPaymentLink.movement_id).where(
                    m.LoanPaymentLink.kind == m.LoanDueKind.DISBURSEMENT
                )
            )
            return (load_splits(session).loans - set(disbursed)) | frozenset(
                session.scalars(
                    select(m.PlannedLink.movement_id)
                    .join(m.PlannedItem, m.PlannedItem.id == m.PlannedLink.item_id)
                    .where(
                        m.PlannedLink.status == m.PlannedLinkStatus.APPLIED,
                        m.PlannedItem.direction == m.PlannedDirection.EXPENSE,
                        m.PlannedItem.recurrence != m.Recurrence.NONE,
                    )
                )
            )

    def fixed_variable(self, actor: Actor, q: SeriesQuery, *, locale: str = "es") -> dict[str, Any]:
        loaded, calc, end = self._series(actor, q, locale, margin=3)
        linked = self._linked_recurring()
        with calc_context():
            aside = self._set_aside(
                loaded, calc, loaded.filter.start, month_end(end), sides=("expense",)
            )
            points = calc.fixed_variable(loaded.filter, end, q.months, linked_recurring=linked)
            of_category: dict[int, set[int]] = defaultdict(set)  # of the last month
            for r in loaded.counted.rows:
                if (
                    r.category_id is not None
                    and not (loaded.filter.without_extraordinary and r.extraordinary)
                    and month_start(r.on) == end
                    and r.account_id in loaded.filter.weights
                ):
                    of_category[r.category_id].add(r.movement_id)
            groups = []
            for g in points[-1].groups:
                kind, key, label, href = "item", None, None, None
                if g.group is not None:
                    kind, key = g.group
                    if kind == "counterparty":
                        label = loaded.counted.texts[g.movement_ids[0]][0]
                        href = loaded.scope.href(end, month_end(end), cp=key, side="expense")
                    else:
                        label = loaded.full_names.get(int(key))
                        if of_category.get(int(key), set()) == set(g.movement_ids):
                            href = loaded.scope.href(end, month_end(end), categories=[int(key)])
                groups.append(
                    {
                        "category_id": int(key) if key and kind == "category" else None,
                        "kind": kind,
                        "key": key,
                        "label": label,
                        "value": money(g.value),
                        "href": href,
                    }
                )
            return {
                **self._series_meta(loaded, q, end),
                **aside,
                "points": [
                    {
                        "month": month_text(p.month),
                        "fixed": money(p.fixed),
                        "variable": money(p.variable),
                        "total": money(p.total),
                        "href": self._all_href(loaded, p.month, month_end(p.month)),
                        "groups": groups if p is points[-1] else [],
                    }
                    for p in points
                ],
                "groups": groups,
            }

    # ------------------------------------------------------------------ export

    def export(
        self,
        actor: Actor,
        report: str,
        q: ExportQuery,
        fmt: str,
        *,
        locale: str = "es",
    ) -> tuple[bytes, str]:
        """(content, media type); audits `report.export` (never amounts or names)."""
        require_viewer(actor)
        if report not in EXPORT_REPORTS or fmt not in ("csv", "xlsx", "ods"):
            raise ReportServiceError("E_REPORT_EXPORT")
        table = self._table(actor, report, q, locale)
        content, media = export_table(
            report,
            table,
            "csv" if fmt == "csv" else "ods" if fmt == "ods" else "xlsx",
            locale=locale,
        )
        with self._factory.begin() as session:
            write_audit(
                session.connection(),
                AuditAction.REPORT_EXPORT,
                detail={"report": report, "format": fmt, "rows": len(table.rows)},
                actor=actor,
            )
        return content, media

    def _table(self, actor: Actor, report: str, q: ExportQuery, locale: str) -> ReportTable:
        column = 1 if locale == "en" else 0

        def title(key: str) -> str:
            return _TITLES[key][column]

        def number(value: str | None) -> Decimal | None:
            return None if value is None else Decimal(value)

        def name(entry: Mapping[str, Any]) -> str:
            if entry.get("category_id") is None:
                return title("uncategorized")
            return str(entry.get("name") or "")

        values = {k: getattr(q, k) for k in ReportQuery.model_fields}
        values["from"] = values.pop("from_")
        base = ReportQuery.model_validate(values)
        xo = XoQuery.model_validate({**values, "xo": q.xo})  # only the reports that have it
        rows: list[list[str | Decimal | None]] = []
        if report == "breakdown":
            data = self.breakdown(actor, xo, locale=locale)
            keys = ["value", "pct"]
            if base.compare != "none":
                keys += ["ref", "diff", "diff_pct"]
            for side in ("income", "expense"):
                for r in data[side]["rows"]:
                    for entry, sub in [(r, "")] + [(c, name(c)) for c in r["children"]]:
                        rows.append([title(side), name(r), sub, *(number(entry[k]) for k in keys)])
            header = [title(k) for k in ["side", "category", "subcategory", *keys]]
        elif report == "compare":
            if xo.compare == "none":  # as on the screen
                xo = xo.model_copy(update={"compare": "prev"})
            data = self.compare(actor, xo, locale=locale)
            keys = ["value", "ref", "diff", "diff_pct"]
            for side in ("income", "expense"):
                rows += [[title(side), name(r), *(number(r[k]) for k in keys)] for r in data[side]]
            header = [title(k) for k in ["side", "category", *keys]]
        elif report == "category":
            category_id = q.id if q.id is not None else next(iter(q.category), None)
            if category_id is None:
                raise ReportServiceError("E_REPORT_FILTER")
            data = self.category(actor, category_id, xo, locale=locale)
            rows = [[p["month"], number(p["value"]), number(p["ma3"])] for p in data["points"]]
            header = [title(k) for k in ["month", "value", "ma3"]]
        elif report == "flow":
            data = self.flow(actor, base, locale=locale)
            for side in ("left", "right"):
                for n in data[side]:
                    kind = n["label_kind"]
                    if kind == "category":
                        text = str(n["name"] or "")
                    elif kind == "refund":
                        text = f"{n['name'] or ''} ({title('refund')})"
                    else:
                        text = title(kind)
                    rows.append([title(side), text, number(n["value"])])
            header = [title(k) for k in ["column", "node", "value"]]
        elif report == "heatmap":
            data = self.heatmap(actor, base, q.side, locale=locale)
            rows = [
                [name(r), *(number(c["value"]) for c in r["cells"]), number(r["total"])]
                for r in data["rows"]
            ]
            rows.append([title("total"), *map(number, data["col_totals"]), number(data["total"])])
            header = [title("category"), *data["months"], title("total")]
        elif report == "counterparties":
            texts = CounterpartyQuery.model_validate({**values, "side": q.side, "exact": q.exact})
            data = self.counterparties(actor, texts, q.side, locale=locale)
            rows = [
                [
                    r["label"] if r["key"] is not None else title("no_counterparty"),
                    Decimal(r["count"]),
                    number(r["value"]),
                    number(r["pct"]),
                ]
                for r in data["rows"]
            ]
            others = data["others"]
            if others["count"]:
                rows.append(
                    [
                        title("others"),
                        Decimal(others["count"]),
                        number(others["value"]),
                        number(others["pct"]),
                    ]
                )
            header = [title(k) for k in ["counterparty", "count", "value", "pct"]]
        else:
            series = SeriesQuery(
                account=q.account, holder=q.holder, end=q.end, months=q.months, xo=q.xo
            )
            if report == "savings_rate":
                keys = ["income", "expense", "savings", "rate", "rate_12m"]
                data = self.savings_rate(actor, series, locale=locale)
            else:
                keys = ["fixed", "variable", "total"]
                data = self.fixed_variable(actor, series, locale=locale)
            rows = [[p["month"], *(number(p[k]) for k in keys)] for p in data["points"]]
            header = [title(k) for k in ["month", *keys]]
        return ReportTable(header, rows)
