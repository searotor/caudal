"""Templates of the phase 7 screens (SPEC 6.6, 10, 10.1) rendered with invented data.

The routes that feed them are tested elsewhere; here the data keys the templates read are fixed,
so a change of key breaks a test and not the page. Everything is invented (no real data).
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.datastructures import QueryParams

from app.api.render import make_environment
from app.i18n import translations
from tests.web.pagecheck import parse

NONCE = "n0nce"


def render(
    name: str, *, locale: str = "en", admin: bool = True, query: str = "", **ctx: Any
) -> str:
    tr = translations(locale)
    env = make_environment()
    request = SimpleNamespace(
        url=SimpleNamespace(path="/x"),
        query_params=QueryParams(query),
    )
    base = {
        "request": request, "nonce": NONCE, "csrf_token": "tok", "locale": locale,
        "version": "0", "mode": "standalone", "base_path": "", "is_admin": admin,
        "is_viewer": True, "user": {"display_name": "A", "role": "admin" if admin else "viewer"},
        "gettext": tr.gettext, "ngettext": tr.ngettext, "_": tr.gettext,
    }  # fmt: skip
    return env.get_template(name).render(**base, **ctx)


def side(
    mid: int | None, account: int, day: str, amount: str, typ: str, *,
    ref: dict[str, int] | None = None, instrument: int | None = None, desc: str = "",
) -> dict[str, Any]:  # fmt: skip
    return {
        "movement_id": mid, "ref": ref, "account_id": account, "trade_date": day,
        "type": typ, "amount": amount, "currency": "EUR", "description": desc,
        "instrument_id": instrument, "category_id": None,
    }  # fmt: skip


LOOKUPS = {
    "accounts": [{"id": 1, "name": "Checking Demo"}, {"id": 2, "name": "Savings Demo"}],
    "instruments": [{"id": 7, "name": "Demo Fund"}],
}


def transfer_row(**extra: Any) -> dict[str, Any]:
    return {
        "key_text": "transfer:r0.3:m11", "key": SimpleNamespace(kind="transfer"), "action": None,
        "days": 1,
        "first": side(None, 1, "2025-03-03", "-1000.0000", "withdrawal", ref={"sheet": 0, "row": 3}),
        "second": side(11, 2, "2025-03-04", "1000.0000", "contribution", desc="<b>x</b>"),
        **extra,
    }  # fmt: skip


def charge_row(action: str, **extra: Any) -> dict[str, Any]:
    return {
        "key_text": "charge:m8:r0.4", "key": SimpleNamespace(kind="charge"), "action": action,
        "days": 2,
        "first": side(8, 3, "2025-03-07", "-300.0000", "buy", instrument=7),
        "second": side(None, 1, "2025-03-05", "-300.0000", "withdrawal", ref={"sheet": 0, "row": 4}),
        **extra,
    }  # fmt: skip


def page_data(section: str, rows: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {
        "section": section, "rows": rows, "page": 1, "pages": 1, "total": len(rows),
        "truncated": False, "start": date(2025, 3, 1), "end": date(2025, 3, 31), "kind": "all",
        "counts": {"proposals": 3, "ambiguous": 2, "applied": 0, "dismissed": 1},
        "lookups": LOOKUPS, **extra,
    }  # fmt: skip


def assert_clean(html: str) -> None:
    page = parse(html)
    for tag, attrs in page.tags:
        assert "style" not in attrs and "x-html" not in attrs, (tag, attrs)
        assert not any(n.startswith(("hx-on", "on")) for n in attrs), (tag, attrs)
    assert "<script>" not in html.replace('<script type="application/json"', "")
    for form in page.forms:
        if (form["attrs"].get("method") or "get").lower() == "post":
            assert form["csrf"], form["attrs"]


# ----------------------------------------------------------------- Possible transfers screen
def test_candidates_page_proposals_for_admin() -> None:
    data = page_data("proposals", [transfer_row(), charge_row("ignore")])
    html = render("transfers/candidates.html", data=data)
    assert_clean(html)
    assert "Possible transfers" in html and "Checking Demo" in html and "Demo Fund" in html
    # description is escaped, never markup
    assert "&lt;b&gt;x&lt;/b&gt;" in html and "<b>x</b>" not in html
    assert "Ignore this line: the operation already records it." in html
    assert "will go up by 300.00" in html and "this charge was counted twice" in html
    assert 'action="/transfers/candidates/apply"' in html
    assert 'action="/transfers/candidates/dismiss"' in html
    assert 'name="key" value="charge:m8:r0.4"' in html and 'name="action" value="ignore"' in html
    assert 'aria-current="page"' in html and "Proposals (2)" in html and "Dismissed (1)" in html


def test_candidates_link_action_text_and_no_balance_warning() -> None:
    html = render("transfers/_table.html", data=page_data("proposals", [charge_row("link")]))
    assert "Ignore this line and charge the operation to this account." in html
    assert "will go up" not in html
    assert 'name="action" value="link"' in html


def test_candidates_viewer_sees_no_buttons() -> None:
    data = page_data("proposals", [transfer_row(), charge_row("ignore")])
    html = render("transfers/candidates.html", admin=False, data=data)
    assert_clean(html)
    assert "Checking Demo" in html
    assert "/transfers/candidates/apply" not in html and "/transfers/candidates/dismiss" not in html


def test_candidates_applied_and_dismissed_buttons() -> None:
    applied = page_data(
        "applied", [transfer_row(match_id=5, created_at="2026-01-02T10:00:00", origin="import")]
    )
    html = render("transfers/_table.html", data=applied)
    assert 'action="/transfers/matches/5/undo"' in html and "From an import" in html
    assert "/restore" not in html
    dismissed = page_data("dismissed", [transfer_row(match_id=6, origin="screen")])
    html = render("transfers/_table.html", data=dismissed)
    assert 'action="/transfers/matches/6/restore"' in html and "/undo" not in html
    viewer = render("transfers/_table.html", admin=False, data=applied)
    assert "/undo" not in viewer


def test_candidates_ambiguous_groups_candidates_by_leg() -> None:
    leg = side(None, 1, "2025-03-10", "-250.0000", "withdrawal", ref={"sheet": 0, "row": 2})
    rows = []
    for mid, day in ((2, "2025-03-12"), (3, "2025-03-14")):
        rows.append(
            {
                "key_text": f"transfer:r0.2:m{mid}", "key": SimpleNamespace(kind="transfer"),
                "action": None, "days": 2, "first": leg,
                "second": side(mid, 2, day, "250.0000", "contribution"),
            }
        )  # fmt: skip
    other = side(None, 1, "2025-03-17", "-700.0000", "withdrawal", ref={"sheet": 0, "row": 9})
    rows.append(
        {
            "key_text": "transfer:r0.9:m12", "key": SimpleNamespace(kind="transfer"), "action": None,
            "days": 2, "first": other, "second": side(12, 2, "2025-03-19", "700.0000", "contribution"),
        }
    )  # fmt: skip
    rows.append(
        {
            **rows[-1],
            "key_text": "transfer:r0.9:m13",
            "second": side(13, 2, "2025-03-20", "700.0000", "contribution"),
        }
    )
    html = render("transfers/_table.html", data=page_data("ambiguous", rows))
    assert html.count('class="match-group card"') == 2
    assert html.count(">Choose<") == 4 and 'value="transfer:r0.2:m3"' in html


def test_candidates_truncated_and_empty() -> None:
    html = render("transfers/_table.html", data=page_data("proposals", [], truncated=True))
    assert "Choose a shorter window." in html and "match-list" not in html
    html = render("transfers/_table.html", data=page_data("proposals", []))
    assert "Nothing to show in this section." in html


def test_candidates_spanish_texts() -> None:
    html = render(
        "transfers/candidates.html",
        locale="es",
        data=page_data("proposals", [charge_row("ignore")]),
    )
    assert "Posibles traspasos" in html
    assert "Ignorar esta línea: ya la registra la operación." in html
    assert "subirá 300,00" in html and "este cargo estaba contado dos veces" in html


def test_candidates_pagination_keeps_the_window() -> None:
    rows = [transfer_row() for _ in range(2)]
    data = page_data("proposals", rows, total=120, pages=3)
    html = render("transfers/_table.html", data=data)
    assert "Page 1 of 3" in html
    assert re.search(r'hx-get="/transfers/candidates\?[^"]*page=2', html)
    assert "from=2025-03-01" in html and "kind=all" in html


# ----------------------------------------------------------------- import preview
def preview(**extra: Any) -> dict[str, Any]:
    pv: dict[str, Any] = {
        "counts": {"ok": 4, "duplicate": 0, "skipped": 0, "ignored": 0, "error": 0},
        "price_counts": None, "flagged_prices": 0, "needs_dedupe_ack": False, "dedupe_ratio": "0",
        "openings_movable": False, "openings_moved": 0, "totals": {}, "type_mapping": [],
        "unknown_type_texts": [], "issues": [], "issues_omitted": 0, "unresolved_accounts": [],
        "unresolved_instruments": [], "transfer_proposals": [], "ambiguous_transfers": [],
        "accepted_transfer_pairs": [], "reconciliation": None, "categorizable": 0,
        "uncategorized": 0, "category_totals": {}, "can_commit": True, "file_sha256": "ab",
        "profile_id": None, "kind": "cash",
    }  # fmt: skip
    pv.update(extra)
    return pv


def batch(pv: dict[str, Any], rows: list[Any] | None = None) -> str:
    data: dict[str, Any] = {
        "batch_id": 3,
        "source": "profile",
        "kind": "cash",
        "status": "preview",
        "preview": pv,
    }
    if rows is not None:
        data["rows"] = rows
    return render("imports/batch.html", data=data)


def test_preview_without_matches_has_no_matches_card() -> None:
    html = batch(preview())
    assert 'id="import-matches"' not in html


def test_preview_shows_proposals_with_decision_buttons() -> None:
    pv = preview(internal_matches=[transfer_row(), charge_row("link")], categorizable=0)
    html = batch(pv)
    assert_clean(html)
    assert 'id="import-matches"' in html and "Accept all proposals without ambiguity" in html
    assert (
        html.count('data-action="match-accept"') == 2
        and html.count('data-action="match-dismiss"') == 2
    )
    assert 'data-key="charge:m8:r0.4"' in html
    assert "will go up" not in html  # the line is not saved yet: no balance warning in the preview
    assert 'data-action="confirm"' in html


def test_preview_decided_proposals_offer_undo_and_strike_the_absorbed_line() -> None:
    accepted = charge_row("ignore", decision="accept")
    dismissed = transfer_row(decision="dismiss")
    html = batch(preview(internal_matches=[accepted, dismissed]))
    assert html.count('data-action="match-revoke"') == 2
    assert "Accepted" in html and "Dismissed" in html
    assert "Accept all proposals" not in html
    assert 'class="match-side struck"' in html


def test_preview_decisions_can_come_as_a_mapping() -> None:
    pv = preview(
        internal_matches=[charge_row("ignore")], match_decisions={"charge:m8:r0.4": "accept"}
    )
    html = batch(pv)
    assert 'data-action="match-revoke"' in html and 'class="match-side struck"' in html


def test_preview_strikes_the_absorbed_row_in_the_category_table() -> None:
    accepted = charge_row("ignore", decision="accept")  # key_text charge:m8:r0.4
    row = {
        "ref": {"sheet": 0, "row": 4}, "trade_date": "2025-03-05", "amount": "-300.0000",
        "currency": "EUR", "description": "line", "counterparty": None,
        "category": {"category_id": None, "source": None, "rule_id": None},
    }  # fmt: skip
    html = batch(preview(internal_matches=[accepted], categorizable=1, uncategorized=1), rows=[row])
    assert '<tr class="struck">' in html and "This line will be ignored." in html


def test_preview_ambiguous_and_truncated() -> None:
    cands = [transfer_row(), {**transfer_row(), "key_text": "transfer:r0.3:m12"}]
    pv = preview(
        ambiguous_matches=[{"ref": {"sheet": 0, "row": 3}, "candidates": cands}],
        match_truncated=True,
    )
    html = batch(pv)
    assert_clean(html)
    assert html.count('data-action="match-accept"') == 2 and ">Choose<" in html
    assert "no transfers or internal charges are proposed here" in html
    assert 'href="/transfers/candidates"' in html


def test_preview_matches_in_spanish() -> None:
    html = render(
        "imports/batch.html", locale="es",
        data={"batch_id": 3, "source": "profile", "kind": "cash", "status": "preview",
              "preview": preview(internal_matches=[charge_row("ignore")])},
    )  # fmt: skip
    assert (
        "Traspasos y cargos internos" in html
        and "Aceptar todas las propuestas sin ambigüedad" in html
    )


# ----------------------------------------------------------------- instrument page
def instrument_data(**extra: Any) -> dict[str, Any]:
    period = {
        "start": date(2026, 1, 1), "end": date(2026, 6, 22), "value_start": "1000.00",
        "value_end": "1100.00", "net_flows": "0.00", "gain": "100.00", "twr": "0.1",
        "twr_annualized": None, "xirr": "0.21", "xirr_computable": True, "realized": "10.00",
        "income_net": "5.00", "empty": False, "unreliable": False, "flags": {},
    }  # fmt: skip
    change = {
        "period": "1m", "reference_on": date(2026, 5, 22), "reference_price": Decimal("11.50"),
        "end_on": date(2026, 6, 22), "end_price": Decimal("12.00"), "split_factor": Decimal(1),
        "change": Decimal("0.0434782608"), "reason": None, "stale_end": False,
    }  # fmt: skip
    data: dict[str, Any] = {
        "id": 7, "name": "Demo Fund", "isin": None, "ticker": None, "other_code": None,
        "currency": "EUR", "archived": False, "kind": "fund", "asset_class": "equity",
        "pricing": "auto", "watch": False, "prices": [], "markers": [], "positions": [],
        "realized": [], "realized_by_year": [], "movement_count": 3, "sources": [],
        "search_providers": [], "lookups": {"accounts": [], "instruments": [], "categories": [], "holders": []},
        "today": date(2026, 6, 22), "base_currency": "EUR", "foreign_currency": False,
        "fx_error": None,
        "position": {"open": True, "units": Decimal(10), "value_base": Decimal("1100"),
                     "cost_base": Decimal("1000"), "unrealized_base": Decimal("100"),
                     "flags": {"unpriced": False, "stale_price": False, "stale_fx": False}},
        "returns": {"ytd": period, "year": period, "since_start": period},
        "price_changes": [change, {**change, "period": "6m"}, {**change, "period": "ytd"}, {**change, "period": "1y"}],
        "chart": {"enabled": True, "default_range": "1y"},
    }  # fmt: skip
    data.update(extra)
    return data


def instrument(**extra: Any) -> str:
    html = render("instruments/detail.html", data=instrument_data(**extra))
    assert_clean(html)
    return html


def test_instrument_page_blocks() -> None:
    html = instrument()
    for anchor in ('id="position"', 'id="evolution"', 'id="returns"', 'id="price-change"'):
        assert anchor in html
    assert 'data-chart-url="/charts/instrument/7/series.json"' in html
    assert html.count("data-chart-range=") == 6
    assert "+4.35" in html and "Unrealised gain" in html
    assert "Not computable" not in html


def test_instrument_without_position_or_operations() -> None:
    html = instrument(position={"open": False}, movement_count=0, returns={"ytd": None, "year": None, "since_start": None},
                      chart={"enabled": False, "default_range": "1y"})  # fmt: skip
    assert "No open position." in html and "No operations." in html
    assert "data-chart-url" not in html
    assert 'id="price-change"' in html and "+4.35" in html  # the price change stays visible


def test_instrument_no_prices_and_split() -> None:
    nothing = [
        {"period": p, "reference_on": None, "reference_price": None, "end_on": None, "end_price": None,
         "split_factor": Decimal(1), "change": None, "reason": "no_price", "stale_end": False}
        for p in ("1m", "6m", "ytd", "1y")
    ]  # fmt: skip
    html = instrument(price_changes=nothing)
    assert html.count("No data") == 4 and "There are no prices." in html
    split = instrument_data()["price_changes"][0] | {
        "split_factor": Decimal("0.5"),
        "stale_end": True,
    }
    html = instrument(price_changes=[split])
    assert "adjusted for a split" in html and "Old price" in html


def test_instrument_foreign_currency_and_missing_rate() -> None:
    html = instrument(foreign_currency=True, currency="USD")
    assert "Value and returns are in EUR" in html and "the price change is in USD" in html
    html = instrument(fx_error={"code": "E_FX_MISSING", "on": date(2026, 6, 1)}, position={"open": False},
                      returns={"ytd": None, "year": None, "since_start": None})  # fmt: skip
    assert "An exchange rate is missing on" in html and 'role="alert"' in html
    assert 'id="price-change"' in html and "+4.35" in html
    assert 'id="returns"' not in html


def test_instrument_period_without_data_and_xirr() -> None:
    base = instrument_data()["returns"]["ytd"]
    empty = {**base, "empty": True}
    no_xirr = {**base, "xirr": None, "xirr_computable": False, "unreliable": True}
    html = instrument(returns={"ytd": empty, "year": no_xirr, "since_start": None})
    assert "Not computable" in html and "Unreliable" in html and "&mdash;" in html


def test_instrument_annualised_twr_when_long() -> None:
    base = instrument_data()["returns"]["ytd"]
    html = instrument(
        returns={"ytd": base, "year": {**base, "twr_annualized": "0.05"}, "since_start": None}
    )
    assert "per year" in html and "+5.00" in html


# ----------------------------------------------------------------- movements list
def movements_data(linked_key: str | None) -> dict[str, Any]:
    row = {
        "id": 11, "account_id": 1, "type": "contribution", "trade_date": "2025-03-04",
        "value_date": None, "amount": "1000.0000", "currency": "EUR", "instrument_id": None,
        "units": None, "price": None, "fee": None, "tax": None, "amount_base": None,
        "cash_account_id": None, "cost_override": None, "split_from": None, "split_to": None,
        "external_id": None, "description": "d", "counterparty": None, "category_id": None,
        "category_source": None, "transfer_peer_id": 12,
    }  # fmt: skip
    if linked_key:
        row[linked_key] = True if linked_key == "linked" else 5
    return {
        "items": [row], "total": 1, "page": 1, "page_size": 50,
        "lookups": {"accounts": [{"id": 1, "name": "Checking Demo", "currency": "EUR", "archived": False}],
                    "instruments": [], "categories": []},
    }  # fmt: skip


@pytest.mark.parametrize("key", ["linked", "match_id"])
def test_movements_linked_badge_and_locked_actions(key: str) -> None:
    html = render("movements/_results.html", data=movements_data(key))
    assert "Linked" in html and "section=applied" in html and 'data-linked="1"' in html
    assert "/unpair" not in html and "/delete" not in html
    plain = render("movements/_results.html", data=movements_data(None))
    assert "Linked" not in plain and "data-linked" not in plain and "/delete" in plain


def test_preview_proposals_without_key_text_or_side_views() -> None:
    """The service sends bare proposals (key, action, days): the keys are rebuilt from `key`."""
    bare = {
        "key": {"kind": "charge", "first": 8, "second": {"sheet": 0, "row": 4}},
        "action": "ignore", "days": 2, "decision": "accept",
    }  # fmt: skip
    html = batch(preview(internal_matches=[bare]))
    assert 'data-key="charge:m8:r0.4"' in html
    assert "movement #8" in html and "row 4" in html
    row = {
        "ref": {"sheet": 0, "row": 4}, "trade_date": "2025-03-05", "amount": "-300.0000",
        "currency": "EUR", "description": "line", "counterparty": None,
        "category": {"category_id": None, "source": None, "rule_id": None},
    }  # fmt: skip
    html = batch(preview(internal_matches=[bare], categorizable=1, uncategorized=1), rows=[row])
    assert '<tr class="struck">' in html


# ------------------------------------------- older proposals, wrong window, settlement notice
def test_candidates_announce_older_proposals_with_a_link() -> None:
    older = {"start": date(2021, 3, 2), "end": date(2025, 2, 28), "count": 3}
    html = render(
        "transfers/_table.html", data=page_data("proposals", [transfer_row()], older=older)
    )
    assert_clean(html)
    assert "There are 3 more undecided proposals before" in html
    assert "from=2021-03-02" in html and "to=2025-02-28" in html and "section=proposals" in html
    one = render(
        "transfers/_table.html",
        data=page_data("proposals", [], older={**older, "count": 1}),
        locale="es",
    )
    assert "Hay 1 propuesta más sin decidir antes del 28/02/2025" in one
    assert "Ver del 02/03/2021 al 28/02/2025" in one
    for page in (html, one):
        assert "&lt;time" not in page  # the dates inside the sentences are text, not markup
    unknown = render(
        "transfers/_table.html", data=page_data("proposals", [], older={**older, "count": None})
    )
    assert "There are undecided proposals before" in unknown
    assert "undecided" not in render("transfers/_table.html", data=page_data("proposals", []))


def test_candidates_wrong_window_is_a_notice_next_to_the_form() -> None:
    data = page_data("proposals", [], range_error="E_SCAN_RANGE")
    html = render("transfers/candidates.html", data=data)
    assert "it can span at most 30 years" in html and 'id="f-from"' in html


def test_preview_says_when_a_settlement_account_pays_the_operations() -> None:
    sc = {"account_id": 3, "settlement_account_id": 1, "operations": 2,
          "first": "2025-06-02", "last": "2025-12-15"}  # fmt: skip
    html = batch(preview(settled_cash=[sc]))
    assert_clean(html)
    assert "2 purchases and sales of this file take their cash" in html
    assert "not decided yet" in html
    assert "&lt;time" not in html  # the dates of the link are text, not escaped markup
    assert "from 2025-06-02 to 2025-12-15" in html
    assert 'data-account-id="1"' in html
    assert "kind=charge" in html and "from=2025-06-02" in html and "to=2025-12-15" in html
    assert "data-settled-cash" not in batch(preview())
    es = render(
        "imports/batch.html", locale="es",
        data={"batch_id": 3, "source": "profile", "kind": "transactions", "status": "preview",
              "preview": preview(settled_cash=[sc])},
    )  # fmt: skip
    assert "2 compras y ventas de este fichero" in es
    assert "&lt;time" not in es and "del 02/06/2025 al 15/12/2025" in es


def test_operation_units_and_ambiguous_rows_grouped_by_leg() -> None:
    def ch(op: int, line: int, units: str, days: int, leg: str) -> dict[str, Any]:
        first = side(op, 3, "2026-02-10", "-25.0000", "buy", instrument=7)
        first["units"] = Decimal(units)
        second = side(line, 1, "2026-02-10", "-25.0000", "withdrawal")
        return {
            "key_text": f"charge:m{op}:m{line}", "key": SimpleNamespace(kind="charge"),
            "action": "ignore", "days": days, "first": first, "second": second, "leg": leg,
        }  # fmt: skip

    rows = [
        ch(20, 30, "1.25", 0, "m20"),
        ch(20, 31, "1.25", 1, "m20"),
        ch(20, 30, "1.25", 0, "m30"),
        ch(21, 30, "1.3", 1, "m30"),
    ]
    html = render("transfers/_table.html", data=page_data("ambiguous", rows))
    assert html.count('class="match-group card"') == 2  # one per leg, not one for all four
    assert "Units" in html and "1.25" in html and "1.3" in html


# ------------------------------------------------------------------- bulk decisions (6.6.4 bis)
def test_proposals_offer_every_safe_one_and_the_marked_ones() -> None:
    html = render("transfers/_table.html", data=page_data("proposals", [transfer_row()]))
    assert_clean(html)
    assert 'action="/transfers/candidates/apply-many"' in html and 'id="matches-bulk"' in html
    assert 'name="all_safe" value="true"' in html
    assert 'name="from" value="2025-03-01"' in html and 'name="to" value="2025-03-31"' in html
    assert 'name="keys[]"' in html and 'form="matches-bulk"' in html
    assert 'name="ack" data-bool' in html
    es = render("transfers/_table.html", data=page_data("proposals", [transfer_row()]), locale="es")
    assert "Aplicar todas las propuestas seguras de esta ventana" in es
    viewer = render(
        "transfers/_table.html", data=page_data("proposals", [transfer_row()]), admin=False
    )
    assert "apply-many" not in viewer and 'name="keys[]"' not in viewer
    assert "apply-many" not in render("transfers/_table.html", data=page_data("proposals", []))


def test_applied_offers_undoing_the_marked_ones() -> None:
    html = render(
        "transfers/_table.html",
        data=page_data("applied", [transfer_row(match_id=5, origin="screen")]),
    )
    assert_clean(html)
    assert 'action="/transfers/matches/undo-many"' in html
    assert 'name="ids[]" value="5" form="matches-undo-bulk"' in html
    assert "apply-many" not in html


def test_the_import_page_names_what_is_left_undecided() -> None:
    base = {"start": date(2025, 2, 20), "end": date(2025, 4, 10), "truncated": False}
    some = render(
        "transfers/_pending.html",
        data={**base, "safe": 46, "doubtful": 2, "ambiguous": 1},
        locale="es",
    )
    assert_clean(some)
    assert "46 propuestas seguras" in some and "2 dudosas" in some
    assert "Aplicar las 46 propuestas seguras" in some and 'name="all_safe" value="true"' in some
    assert "from=2025-02-20" in some and "to=2025-04-10" in some
    viewer = render(
        "transfers/_pending.html",
        data={**base, "safe": 3, "doubtful": 0, "ambiguous": 0},
        admin=False,
    )
    assert "apply-many" not in viewer and "3 safe proposals" in viewer
    none = render(
        "transfers/_pending.html", data={**base, "safe": 0, "doubtful": 0, "ambiguous": 0}
    )
    assert "No possible transfers are left undecided" in none
    many = render(
        "transfers/_pending.html",
        data={**base, "truncated": True, "safe": 0, "doubtful": 0, "ambiguous": 0},
    )
    assert "too many movements" in many


def test_a_sale_credit_lowers_the_balance_when_ignored() -> None:
    """A sale: +X in the operation and +X in the statement. Ignoring the line removes a credit
    counted twice, so the balance goes down, never up."""
    sale = charge_row(
        "ignore",
        first=side(8, 3, "2025-03-07", "13.3200", "sell", instrument=7),
        second=side(None, 1, "2025-03-07", "13.3200", "contribution", ref={"sheet": 0, "row": 4}),
    )
    html = render("transfers/_table.html", data=page_data("proposals", [sale]))
    assert "will go down by 13.32" in html and "this credit was counted twice" in html
    assert "will go up" not in html
    es = render("transfers/_table.html", data=page_data("proposals", [sale]), locale="es")
    assert "bajará 13,32" in es and "subirá" not in es
