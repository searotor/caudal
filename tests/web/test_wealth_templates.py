"""The assets, loans, indices and net worth screens (SPEC 5.13, 9, 10.3) with invented data.

The data keys are fixed here, so a change of key breaks a test and not the page.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.web.test_reports_forecast_templates import EVIL, check, render

LOOKUPS: dict[str, Any] = {
    "holders": [{"id": 5, "name": "Holder One", "archived": False, "slug": "one"}],
    "accounts": [{"id": 1, "name": "Checking Demo", "archived": False, "cash_tracking": True}],
    "assets": [{"id": 4, "name": "Demo flat", "archived": False}],
    "series": [{"id": 2, "name": "Demo index", "active": True}],
    "tables": [{"key": "es_vehicle_age", "norm": "Demo table"}],
    "loans": [{"id": 9, "name": "Demo loan"}],
}
ASSET: dict[str, Any] = {
    "id": 4, "name": EVIL, "asset_class": "real_estate", "subtype": "home", "currency": "EUR",
    "value": "270000.00", "estimated": True, "basis": "valuation", "basis_on": "2025-02-01",
    "data_on": "2025-01-01", "model": "index", "debt": "162000.00", "equity": "108000.00",
    "ltv": "60.00", "holders": [{"holder_id": 5, "name": "Holder One", "share_pct": "100"}],
    "warnings": [], "archived": False, "sold_on": None,
}  # fmt: skip
ASSET_DETAIL: dict[str, Any] = {
    **ASSET, "acquired_on": "2024-05-10", "acquisition_price": "250000.00", "sale_price": None,
    "series_id": 2, "series_name": "Demo index", "table_key": None, "use_start_on": None,
    "reference_price": None, "annual_rate_pct": None, "cagr_5": "3.10", "cagr_10": None,
    "valuations": [{"id": 1, "on_date": "2025-02-01", "value": "270000.00", "origin": "appraisal"}],
    "loans": [{"loan_id": 9, "name": "Demo loan", "debt": "162000.00", "share_pct": None}],
    "lookups": LOOKUPS,
}  # fmt: skip
INSTALLMENT: dict[str, Any] = {
    "seq": 1, "due": "2025-02-01", "rate": "3.0000", "payment": "554.60", "interest": "250.00",
    "principal": "304.60", "balance_after": "99695.40", "grace": False, "rate_source": "initial",
    "link": {"id": 3, "movement_id": 77, "differs": True},
}  # fmt: skip
SCHEDULE: dict[str, Any] = {
    "currency": "EUR",
    "installments": [INSTALLMENT, {**INSTALLMENT, "seq": 2, "due": "2026-01-01", "link": None}],
    "events": [],
    "reviews": [{"after_seq": 12, "date": "2026-01-01", "status": "missing", "rate": "3.0000"}],
    "years": [
        {"year": y, "payments": "554.60", "interest": "250.00", "principal": "304.60",
         "prepaid": "0.00", "prepayment_fees": "0.00"} for y in (2025, 2026)
    ],
}  # fmt: skip
LOAN: dict[str, Any] = {
    "id": 9, "name": EVIL, "purpose": "mortgage", "currency": "EUR", "principal": "100000.00",
    "outstanding": "99695.40", "amortized_pct": "0.30", "payment": "554.60", "rate": "3.0000",
    "next_review": {"date": "2026-01-01", "days": 20}, "review_soon": True,
    "assets": [{"asset_id": 4, "name": "Demo flat", "share_pct": None}], "status": "active",
    "warnings": ["W_LOAN_PLANNED_DUPLICATE"],
}  # fmt: skip
LOAN_DETAIL: dict[str, Any] = {
    **LOAN, "signed_on": "2025-01-01", "first_payment_on": "2025-02-01", "n_payments": 240,
    "frequency": "monthly", "system": "french", "day_count": "30_360", "rate_type": "variable",
    "initial_rate_pct": "3.0000", "spread_pct": "0.50", "fixed_months": 12, "review_months": 12,
    "floor_pct": None, "cap_pct": None, "charge_account_id": 1, "opening_fee": None,
    "review_notice_days": 30, "include_in_forecast": True, "holders": [], "archived": False,
    "interest_paid": "250.00", "interest_pending": "33000.00", "schedule": SCHEDULE,
    "rates": [{"id": 1, "effective_from": "2026-01-01", "kind": "index", "value_pct": "2.5000"}],
    "events": [{"id": 1, "kind": "prepayment", "on_date": "2026-01-01", "amount": "1000.00",
                "fee": "10.00", "mode": "reduce_term", "periods": None}],
    "lookups": LOOKUPS,
}  # fmt: skip
MOVEMENT = {
    "date": "2025-02-03", "account_id": 1, "amount": "-554.60", "currency": "EUR",
    "description": EVIL, "counterparty": "Demo Bank",
}  # fmt: skip
PAIR = {
    "id": 3, "loan_id": 9, "loan_name": "Demo loan", "kind": "installment", "seq": 1,
    "due": "2025-02-01", "expected": "554.60", "principal": "304.60", "currency": "EUR",
    "movement_id": 77, "movement": MOVEMENT, "days": 2, "differs": False,
    "split": {"principal": "304.60", "interest": "250.00", "fee": "0.00"},
}  # fmt: skip


ENTRY = {**MOVEMENT, "id": 78, "amount": "30000.00", "split": None}
CHARGE = {
    **MOVEMENT, "id": 79, "amount": "-1000.00",
    "split": {"principal": "1000.00", "interest": "0.00", "fee": "0.00"},
}  # fmt: skip


def event(seq: int, kind: str, state: str | None, **changes: Any) -> dict[str, Any]:
    return {
        "seq": seq, "kind": kind, "on_date": "2025-02-01", "cancels": False, "amount": "30000.00",
        "fee": None, "mode": None, "periods": None, "interest": None, "principal": None,
        "expected": None, "state": state, "movements": [], "missing": None, "difference": None,
        **changes,
    }  # fmt: skip


LOAN_DETAIL["event_links"] = {
    "loan_id": 9, "currency": "EUR", "to_link": 1, "warnings": ["W_LOAN_LINK_TRUNCATED"],
    "events": [
        event(0, "disbursement", "linked", movements=[ENTRY], missing="5.00", link_id=4),
        event(5, "disbursement", "proposed", movements=[ENTRY]),
        event(6, "disbursement", "ambiguous"),
        event(7, "grace", None, amount=None, periods=3),
        event(8, "prepayment", "free", mode="reduce_term", fee="10.00", expected="30010.00"),
        event(10, "disbursement", "proposed", movements=[ENTRY], opening_fee=3),
        event(11, "disbursement", "linked", movements=[ENTRY], withheld="9.00", counted="5.00",
              link_id=6),
        event(9, "prepayment", "linked", movements=[CHARGE, CHARGE], cancels=True, link_id=5,
              difference="-2.00"),
    ],
}  # fmt: skip
PAID = {**CHARGE, "counts": False}


def cost(cid: int, state: str, **changes: Any) -> dict[str, Any]:
    return {
        "id": cid, "kind": "other", "detail": EVIL, "on_date": "2025-02-01", "amount": "600.00",
        "withheld_from": None, "state": state, "movements": [], **changes,
    }  # fmt: skip


def taken(seq: int, linked: bool, counted: str | None = None) -> dict[str, Any]:
    return {
        "seq": seq, "on_date": "2025-02-01", "amount": "30000.00", "linked": linked,
        "counted": counted,
    }  # fmt: skip


PART = {"until_today": "10.00", "expected": "5.00", "total": "15.00"}
LOAN_DETAIL["costs"] = {
    "loan_id": 9, "currency": "EUR", "max": 100, "warnings": ["W_LOAN_LINK_TRUNCATED"],
    "total": dict.fromkeys(("interest", "prepayment_fees", "expenses", "total"), PART),
    "disbursements": [{"seq": 0, "on_date": "2025-01-01", "amount": "132000.00"},
                      {"seq": 5, "on_date": "2025-02-01", "amount": "30000.00"}],
    "costs": [
        cost(1, "linked", movements=[PAID, PAID], paid="612.50", difference="12.50"),
        cost(2, "linked", movements=[PAID], paid="-5.00", difference="-605.00"),
        cost(3, "proposed", movements=[PAID]),
        cost(4, "ambiguous", kind="notary", detail=None),
        cost(5, "free"),
        cost(6, "withheld", withheld_from=0, disbursement=taken(0, False)),
        cost(7, "withheld", withheld_from=5, disbursement=taken(5, True)),
        cost(8, "withheld", withheld_from=5, disbursement=taken(5, True, "400.00")),
    ],
}  # fmt: skip
COST_PAGE = {
    "loan_id": 9, "loan_name": EVIL, "currency": "EUR", "cost": cost(1, "free"),
    "disbursements": LOAN_DETAIL["costs"]["disbursements"],
}  # fmt: skip
CHOICES: dict[str, Any] = {
    "loan_id": 9, "loan_name": EVIL, "currency": "EUR", "event": event(8, "prepayment", None),
    "target": "1010.00", "expected": "1015.00", "max": 10, "truncated": True, "lookups": LOOKUPS,
    "options": [{"movement_ids": [79, 80], "movements": [CHARGE, CHARGE]}],
    "movements": [{**CHARGE, "chosen": True}],
}  # fmt: skip


def links_data(section: str) -> dict[str, Any]:
    row = (
        {**PAIR, "candidates": [{"movement_id": 77, "movement": MOVEMENT, "split": PAIR["split"]}]}
        if section == "ambiguous"
        else PAIR
    )
    return {
        "section": section, "from": "2025-01-01", "to": "2025-03-31", "loan": None,
        "counts": {"proposals": 1, "ambiguous": 1, "applied": 1, "dismissed": 1},
        "rows": [row], "page": 1, "page_size": 50, "total": 1,
        "warnings": ["W_LOAN_LINK_TRUNCATED"], "lookups": LOOKUPS,
    }  # fmt: skip


SERIES = {
    "id": 2, "source": "manual", "code": "demo", "name": EVIL, "frequency": "quarterly",
    "active": True, "last_point": {"date": "2025-01-01", "value": "176.000000"}, "review_count": 1,
    "last_ok_on": None, "last_error": None, "cagr_5": None, "cagr_10": None,
}  # fmt: skip
ADMIN_PAGES: list[tuple[str, dict[str, Any]]] = [
    ("loans/event_movements.html", CHOICES),
    ("loans/event_movements.html", {**CHOICES, "event": event(0, "disbursement", None),
                                    "movements": [], "options": []}),
    ("loans/event_movements.html", {
        **{k: v for k, v in CHOICES.items() if k != "event"}, "cost": cost(1, "free")}),
    ("loans/event_movements.html", {
        **CHOICES, "event": event(0, "disbursement", None), "withheld": "1.00",
        "options": [{"movement_ids": [78], "movements": [ENTRY], "opening_fee": 3}]}),
    ("loans/cost.html", COST_PAGE),
    ("loans/cost.html", {**COST_PAGE, "cost": {}}),
]  # fmt: skip
PAGES: list[tuple[str, dict[str, Any]]] = [
    ("assets/list.html", {"currency": "EUR", "items": [ASSET], "lookups": LOOKUPS}),
    ("assets/detail.html", ASSET_DETAIL),
    ("loans/list.html", {"currency": "EUR", "items": [LOAN], "lookups": LOOKUPS}),
    ("loans/detail.html", LOAN_DETAIL),
    *(("loans/links.html", links_data(s)) for s in ("proposals", "ambiguous", "applied",
                                                    "dismissed")),
    ("indices/list.html", {"items": [SERIES]}),
    ("indices/detail.html", {
        **SERIES, "points": [{"date": "2025-01-01", "value": "176.000000", "origin": "manual"}],
        "review": [{"date": "2025-04-01", "value": "250.000000"}], "page": 1, "page_size": 200,
        "total": 1,
    }),
    ("networth/index.html", {
        "currency": "EUR", "financial": "50000.00", "assets_by_class": {"real_estate": "300000.00"},
        "debts": "218000.00", "net": "132000.00", "holder": None, "lookups": LOOKUPS,
        "assets": [{**ASSET, "over_value": True}],
        "loans": [{"id": 9, "name": "Demo loan", "outstanding": "218000.00",
                   "amortized_pct": "10.00"}],
    }),
]  # fmt: skip


@pytest.mark.parametrize("locale", ["es", "en"])
@pytest.mark.parametrize(
    ("name", "data"), [*PAGES, *ADMIN_PAGES], ids=lambda v: v if isinstance(v, str) else ""
)
def test_wealth_pages_follow_the_rules(name: str, data: dict[str, Any], locale: str) -> None:
    html = render(name, locale=locale, data=data)
    check(html)
    assert "<h1>" in html


@pytest.mark.parametrize(("name", "data"), PAGES, ids=lambda v: v if isinstance(v, str) else "")
def test_a_viewer_gets_no_change_forms(name: str, data: dict[str, Any]) -> None:
    html = render(name, admin=False, data=data)
    assert 'method="post" action="/base/assets' not in html
    assert 'method="post" action="/base/loans' not in html
    assert 'method="post" action="/base/indices' not in html


def test_estimated_values_say_so_in_text() -> None:
    html = render("assets/list.html", data=PAGES[0][1])
    assert "Estimated" in html and "Official index" in html
