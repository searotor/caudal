"""The pages of the portfolios (SPEC 16.4) over stand-ins of their services."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterator
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, update

from app.api.routes import load_all
from app.api.routes.common import EXPORT_GATE
from app.api.routing import ROUTES
from app.auth.modes import Mode
from app.db import models as m
from app.db.engine import write_generation
from app.portfolios.types import Missing, ReportScope
from tests.api.conftest import Harness, build_harness
from tests.portfolios.doubles import Analysis, Planning, Portfolios, World, install
from tests.web.pagecheck import check_page

load_all()
HTML = {"Accept": "text/html"}
JSON = {"Accept": "application/json"}
HX = {"Accept": "text/html", "HX-Request": "true"}
TEMPLATES = Path(__file__).resolve().parents[2] / "app" / "web" / "templates"


class Env:
    def __init__(self, h: Harness) -> None:
        self.h = h
        self.w: World
        self.portfolios: Portfolios
        self.planning: Planning
        self.analysis: Analysis
        self.w, self.portfolios, self.planning, self.analysis = install(h)

    def get(self, path: str, who: str = "viewer") -> Any:
        return self.h.call(who, "GET", path, headers=HTML)

    def post(self, path: str, body: dict[str, Any], who: str = "admin") -> Any:
        return self.h.call(who, "POST", path, json_body=body, headers=JSON)

    def form(self, path: str, data: dict[str, str], who: str = "viewer", **headers: str) -> Any:
        """A simulation, as HTMX or a browser without JavaScript sends it."""
        return self.h.call(
            who,
            "POST",
            path,
            data={**data, "csrf_token": self.h.token(who)},
            headers={**HTML, **headers},
        )


@pytest.fixture(params=[Mode.INGRESS, Mode.STANDALONE], ids=["ha", "sa"])
def env(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Env]:
    h = build_harness(
        tmp_path / "data", request.param, app_options={"today": lambda: date(2026, 1, 15)}
    )
    yield Env(h)
    h.services.engine.dispose()


def _pages(env: Env) -> list[str]:
    reports = "/portfolios/reports"
    return [
        "/portfolios",
        "/portfolios/1",
        reports,
        f"{reports}/result",
        f"{reports}/comparison?scope=portfolio:1",
        f"{reports}/allocation",
        f"{reports}/allocation?scope=portfolio:1&sales=1",
        f"{reports}/sale",
        "/instruments",
        "/settings",
    ]


def test_every_page_renders(env: Env) -> None:
    for path in _pages(env):
        who = "admin" if path == "/settings" else "viewer"
        check_page(env.get(path, who))
        check_page(env.get(path, "admin"))


def test_guest_sees_nothing(env: Env) -> None:
    for path in _pages(env):
        assert env.get(path, "guest").status_code == 403, path
    for path in ("/portfolios/export", "/portfolios/1/export", "/portfolios/reports/result/export"):
        assert env.get(path, "guest").status_code == 403, path
    r = env.form("/portfolios/1/buy", {"amount": "2000"}, who="guest")
    assert r.status_code == 403


def test_three_views(env: Env) -> None:
    for path, current in (("/instruments", "/instruments"), ("/portfolios/1", "/portfolios")):
        text = env.get(path).text
        for tab in ("/instruments", "/portfolios", "/portfolios/reports"):
            assert re.search(rf'<a href="[^"]*{tab}"[ >]', text), (path, tab)
        assert re.search(rf'href="[^"]*{current}" aria-current="page"', text)


def test_the_portfolio_shows_groups_that_change_only_the_view(env: Env) -> None:
    text = env.get("/portfolios/1", "admin").text
    assert "Subtotal: Funds" in text or "Subtotal: Fondos" in text
    # the weights are of the whole portfolio, also inside a group
    data = env.h.call("viewer", "GET", "/portfolios/1", headers=JSON).json()
    assert sum(D(r["pct"]) for r in data["rows"]) == 100
    assert [g["group"] for g in data["detail"]["groups"]] == ["funds", "listed"]
    assert 'data-pf-chart="portfolio"' in text
    assert 'id="targets-form"' in text
    assert 'id="targets-form"' not in env.get("/portfolios/1", "viewer").text
    assert env.get("/portfolios/99").status_code == 404


def test_an_instrument_in_two_accounts_is_one_row() -> None:
    from types import SimpleNamespace

    from app.api.routes.portfolio_routes import _instrument_rows
    from app.portfolios.service import PositionView

    def pos(account: int, value: str | None) -> PositionView:
        v = None if value is None else D(value)
        return PositionView(account, 5, "fund", "funds", D(1), v, D(10), date(2026, 1, 1), v)

    detail = SimpleNamespace(positions=[pos(1, "30"), pos(2, "20")], targets={})
    row = _instrument_rows(detail)[0]  # type: ignore[arg-type]
    assert (row["value"], row["cost"], row["gain"], row["account_ids"]) == (50, 20, 30, [1, 2])
    detail.positions = [pos(1, None), pos(2, "20")]
    row = _instrument_rows(detail)[0]  # type: ignore[arg-type]
    assert row["value"] is None
    assert row["gain"] is None


def test_missing_data_says_what_and_where(env: Env) -> None:
    env.analysis.missing = (Missing("price", env.w.a, None, date(2025, 3, 1)),)
    text = env.get("/portfolios/reports/comparison?scope=portfolio:1").text
    assert f"/prices/{env.w.a}" in text
    assert "Invented Fund A" in text
    assert "comparison-data" not in text  # and no figure
    env.portfolios.missing = (Missing("targets"), Missing("negative_units", env.w.a, env.w.funds))
    text = env.get("/portfolios/1").text
    assert "/portfolios/1#targets" in text
    assert f"account_id={env.w.funds}" in text


def test_writes(env: Env) -> None:
    w, fake = env.w, env.portfolios
    r = env.post("/portfolios", {"name": "Invented", "band_ratio_pct": "20"})
    assert r.status_code == 200
    assert r.json()["id"] == 2
    assert fake.calls[-1][1][0].band_ratio == D("0.2")
    assert env.post("/portfolios", {"name": "taken"}).json()["error"] == "E_PORTFOLIO_NAME"
    env.post("/portfolios/from-account", {"account_id": w.broker, "name": "From account"})
    assert fake.calls[-1] == ("create_from_account", (w.broker, "From account"))
    env.post("/portfolios/1/positions", {"positions": [f"{w.broker}:{w.a}"]})
    assert fake.calls[-1] == ("set_positions", (1, [(w.broker, w.a)]))
    rows = [
        {"instrument_id": w.a, "target_pct": "60", "fractional": False},
        {"instrument_id": w.b, "target_pct": "40", "tax_free_switch": "false"},
        {"fractional": False},  # the empty row to add an instrument
    ]
    assert env.post("/portfolios/1/targets", {"targets": rows}).status_code == 200
    saved = fake.calls[-1][1][1]
    assert [(t.instrument_id, t.target_pct, t.tax_free_switch) for t in saved] == [
        (w.a, D(60), None),
        (w.b, D(40), False),
    ]
    mix = {"name": "Mix", "kind": "mix", "parts": [{"instrument_id": w.a, "weight": "100"}, {}]}
    assert env.post("/portfolios/references", mix).status_code == 200
    assert fake.calls[-1][1][0].parts == {w.a: D(100)}
    assert env.post("/portfolios/references/7", {"name": "R", "kind": "fixed",
                    "annual_rate_pct": "2"}).status_code == 200  # fmt: skip
    env.post("/portfolios/references/7/delete", {})
    env.post("/portfolios/1/archive", {"archived": True})
    env.post("/portfolios/1/delete", {})
    env.post(f"/accounts/{w.broker}/broker-fee", {"fixed": "3", "pct": "0.1"})
    rule = fake.calls[-1][1][1]
    assert (rule.fixed, rule.pct, rule.minimum) == (D(3), D("0.1"), D(0))
    env.post(f"/accounts/{w.broker}/broker-fee", {})
    assert fake.calls[-1] == ("set_broker_fee", (w.broker, None))


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/portfolios", {"name": ""}),
        ("/portfolios", {"name": "x", "band_points": "101"}),
        ("/portfolios", {"name": "x", "unknown": 1}),
        ("/portfolios/from-account", {"name": "x"}),
        ("/portfolios/1", {}),
        ("/portfolios/1/positions", {"positions": ["1-2"]}),
        ("/portfolios/1/targets", {"targets": [{"target_pct": "10"}]}),
        ("/portfolios/1/targets", {"targets": [{"instrument_id": 1, "target_pct": "33.333"}]}),
        ("/portfolios/1/archive", {}),
        ("/portfolios/references", {"name": "x", "kind": "fixed"}),
        ("/portfolios/references", {"name": "x", "kind": "mix", "parts": []}),
        ("/portfolios/references/1", {"name": "x", "kind": "mix", "parts": [{"weight": "5"}]}),
        ("/accounts/1/broker-fee", {"pct": "-1"}),
    ],
)
def test_invalid_input(env: Env, path: str, body: dict[str, Any]) -> None:
    r = env.post(path, body)
    assert r.status_code == 400, (path, r.text)
    assert env.portfolios.calls == []


def test_only_an_administrator_writes(env: Env) -> None:
    for path in ("/portfolios", "/portfolios/1/targets", "/accounts/1/broker-fee"):
        assert env.post(path, {}, who="viewer").status_code == 403


def test_money_to_add(env: Env) -> None:
    before = write_generation()
    r = env.form("/portfolios/1/buy", {"amount": "2000"}, **{"HX-Request": "true"})
    assert r.status_code == 200
    assert "<html" not in r.text
    for figure in ("813[.,]75", "105[.,]50", "875[.,]00", "6[.,]013[.,]75", "1[.,]202[.,]75"):
        assert re.search(figure, r.text), figure
    assert "Invented ETF C" in r.text
    assert re.search("14/01/2026|2026-01-14", r.text)  # the date of the price
    assert env.planning.calls[-1] == ("buy", (1, D("2000")))
    assert write_generation() == before  # nothing written (4.e)
    check_page(env.form("/portfolios/1/buy", {"amount": "2000"}))  # without JavaScript
    env.planning.sold_with_loss = (env.w.c,)
    assert "alert-warning" in env.form("/portfolios/1/buy", {"amount": "5"}).text
    for bad in ({}, {"amount": "0"}, {"amount": "-3"}, {"amount": "1.234"}, {"amount": "x"}):
        assert env.form("/portfolios/1/buy", bad).status_code == 400, bad
    assert env.get("/portfolios/1/buy?amount=2000").status_code == 405  # never in an address


def test_no_simulation_writes_anything() -> None:
    posts = {d.path: d for d in ROUTES if d.method == "POST" and d.path.startswith("/portfolios")}
    for path in ("/portfolios/{id:int}/buy", "/portfolios/reports/sale"):
        assert posts[path].writes is False
        assert posts[path].access.role.value == "viewer"  # type: ignore[union-attr]


def test_money_to_take_out(env: Env) -> None:
    before = write_generation()
    r = env.form(
        "/portfolios/reports/sale",
        {"scope": "portfolio:1", "amount": "300"},
        **{"HX-Request": "true"},
    )
    assert r.status_code == 200
    assert "<html" not in r.text
    assert env.planning.calls[-1][1] == (ReportScope("portfolio", 1), D("300"))
    assert "-40" in r.text
    assert "+100" in r.text
    assert "+200" in r.text
    assert write_generation() == before
    check_page(env.form("/portfolios/reports/sale", {"scope": "all", "amount": "300"}))
    assert env.form("/portfolios/reports/sale", {"scope": "x", "amount": "1"}).status_code == 400


def test_without_a_percentage_there_is_no_tax_figure(env: Env) -> None:
    """4.g: the word and the place to write it, never a number."""
    sale = env.form("/portfolios/reports/sale", {"scope": "all", "amount": "300"}).text
    assert "/settings#portfolios" in sale
    assert "38.00" not in sale
    assert "38,00" not in sale
    page = env.get("/portfolios/reports/allocation?scope=portfolio:1&sales=1").text
    assert "/settings#portfolios" in page
    assert "22,80" not in page
    assert "22.80" not in page
    env.planning.tax = D(19)
    sale = env.form("/portfolios/reports/sale", {"scope": "all", "amount": "300"}).text
    assert re.search(r"38[.,]00", sale)
    page = env.get("/portfolios/reports/allocation?scope=portfolio:1&sales=1").text
    assert re.search(r"22[.,]80", page)


def test_sales_only_when_asked_for(env: Env) -> None:
    text = env.get("/portfolios/reports/allocation?scope=portfolio:1").text
    assert env.planning.calls[-1] == ("rebalance", (1, False))
    assert "sales=1" in text
    assert "pf-pair" not in text
    assert re.search(r"1[.,]125[.,]00", text)
    assert re.search(r"562[.,]50", text)
    assert "pf-pair" in env.get("/portfolios/reports/allocation?scope=portfolio:1&sales=1").text


def test_periods(env: Env) -> None:
    for query, start in (
        ("", date(2025, 1, 16)),
        ("?period=ytd", date(2026, 1, 1)),
        ("?period=custom&from=2025-03-01&to=2025-06-30", date(2025, 3, 1)),
        ("?period=all", date(2026, 1, 15)),  # no movement yet
    ):
        assert env.get(f"/portfolios/reports/result{query}").status_code == 200, query
        assert env.analysis.calls[-1][1][1] == start, query
    for bad in (
        "?period=custom",
        "?period=custom&from=2025-07-01&to=2025-06-30",
        "?scope=account:1",
        "?amount=10",
    ):
        assert env.get(f"/portfolios/reports/result{bad}").status_code == 400, bad
    assert env.get("/portfolios/reports/nothing").status_code == 404


def test_reference_of_the_portfolio(env: Env) -> None:
    env.get("/portfolios/reports/comparison?scope=portfolio:1")
    assert env.analysis.calls[-1][1][1] == 7
    env.get("/portfolios/reports/comparison?scope=portfolio:1&reference_id=8")
    assert env.analysis.calls[-1][1][1] == 8
    calls = len(env.analysis.calls)
    assert "#references" in env.get("/portfolios/reports/comparison").text
    assert len(env.analysis.calls) == calls


def test_exports(env: Env) -> None:
    for path in (
        "/portfolios/export",
        "/portfolios/1/export",
        "/portfolios/reports/result/export",
        "/portfolios/reports/comparison/export?scope=portfolio:1",
    ):
        r = env.get(path)
        assert r.status_code == 200, path
        assert "attachment" in r.headers["content-disposition"], path
        assert len(list(csv.reader(io.StringIO(r.text), delimiter=";"))) >= 2, path
        EXPORT_GATE._ended.clear()  # the pause between two exports of a user
    assert env.get("/portfolios/reports/sale/export").status_code == 404
    EXPORT_GATE._ended.clear()
    empty = env.get("/portfolios/reports/comparison/export")  # no reference: only the header
    assert (empty.status_code, len(empty.text.splitlines())) == (200, 1)
    assert env.get("/portfolios/export?format=pdf").status_code == 400


def test_settings_of_the_portfolios(env: Env) -> None:
    def save(body: dict[str, Any]) -> Any:
        return env.post("/settings", body)

    def holder(name: str) -> int:
        r = env.post("/holders", {"display_name": name})
        assert r.status_code == 201, r.text
        return int(r.json()["id"])

    one = holder("Invented One")
    assert "<legend>Invented One</legend>" not in env.get("/settings", "admin").text
    r = save(
        {
            "tax_estimate_pct": "19",
            "tax_common_regime": "true",
            "repurchase_months_listed": "3",
            "prior_losses": [
                {"holder_id": str(one), "year": "2024", "amount": "800"},
                {"holder_id": str(one), "year": "2025"},
            ],
            "deposit_guarantee_limit": "90000",
            "concentration_limit_pct": "25",
        }
    )
    assert r.status_code == 200, r.text
    from app.portfolios.settings import portfolio_settings

    def now() -> Any:
        with env.h.services.factory() as session:
            return portfolio_settings(session)

    s = now()
    assert (s.tax_estimate_pct, s.tax_common_regime, s.repurchase_months_listed) == (19, True, 3)
    assert s.prior_losses == {one: {2024: D(800)}}
    assert s.concentration_limit_pct == 25
    two = holder("Invented Two")
    text = env.get("/settings", "admin").text
    assert 'value="800"' in text
    assert 'id="settings-portfolios"' in text
    assert "<legend>Invented One</legend>" in text
    assert "<legend>Invented Two</legend>" in text
    # the holders that are not sent keep theirs; a holder sent blank loses them
    assert save({"prior_losses": [{"holder_id": two, "year": 2023, "amount": "5"}]}).is_success
    assert now().prior_losses == {one: {2024: D(800)}, two: {2023: D(5)}}
    assert save({"prior_losses": [{"holder_id": two, "year": 2023}]}).is_success
    assert now().prior_losses == {one: {2024: D(800)}}
    # null takes these three back to «not written»
    r = save({"tax_estimate_pct": None, "tax_common_regime": None, "concentration_limit_pct": None})
    assert r.status_code == 200
    s = now()
    assert (s.tax_estimate_pct, s.tax_common_regime, s.concentration_limit_pct) == (None,) * 3
    assert s.repurchase_months_listed == 3
    check_page(env.get("/settings", "admin"))
    twice = {"holder_id": one, "year": 2024, "amount": "1"}
    for bad in (
        {"tax_estimate_pct": "101"},
        {"tax_estimate_pct": "-1"},
        {"repurchase_months_listed": 25},
        {"prior_losses": [{"holder_id": one, "year": 2024, "amount": "x"}]},
        {"prior_losses": [{"holder_id": 999, "year": 2024, "amount": "1"}]},
        {"prior_losses": [{"year": 2024, "amount": "1"}]},
        {"prior_losses": [twice, twice]},
    ):
        assert save(bad).status_code == 400, bad
    assert now().prior_losses == {one: {2024: D(800)}}


def test_what_the_figures_leave_out_or_suppose(env: Env) -> None:
    w, planning, analysis = env.w, env.planning, env.analysis
    with env.h.services.factory.begin() as session:  # the texts read below are English
        session.execute(update(m.AppUser).values(locale=m.Locale("en")))
        session.execute(delete(m.Setting).where(m.Setting.key == "default_locale"))
        session.add(m.Setting(key="default_locale", value='"en"'))
    planning.no_fee = (w.broker,)
    planning.sold_with_loss = (w.b,)
    planning.prior = D(25)
    analysis.estimated = frozenset({(w.funds, w.a)})
    link = f'/accounts/{w.broker}"'
    buy = env.form("/portfolios/1/buy", {"amount": "2000"}).text
    share = env.get("/portfolios/reports/allocation?scope=portfolio:1&sales=1").text
    sale = env.form("/portfolios/reports/sale", {"amount": "100"}).text
    for text in (buy, share, sale):
        assert "counted as 0" in text
        assert link in text
    assert "recently sold at a loss" in buy
    assert "recently sold at a loss" in share
    assert "Losses of earlier years:" in sale
    assert "without pension plans" in sale
    # the sale option: both gains and the weight left
    assert "order of all your accounts" in share
    assert re.search(r"10[.,]4", share)
    result = env.get("/portfolios/reports/result").text
    assert "Estimated cost" in result
    analysis.estimated = frozenset()
    assert "Estimated cost" not in env.get("/portfolios/reports/result").text


# The words Caudal never says about money (SPEC 16.4.6), as whole words.
FORBIDDEN = {
    "en": r"\b(buy|sell|buys|sells|offset|offsets|advisable|worthwhile|worth it|you should|"
    r"tax to pay|tax due)\b",
    "es": r"\b(compra|vende|compensa|conviene|impuesto a pagar)\b",
}


def _texts() -> set[str]:
    from jinja2 import Environment

    env = Environment(extensions=["jinja2.ext.i18n"], autoescape=True)
    found: set[str] = set()
    for path in sorted((TEMPLATES / "portfolios").glob("*.html")):
        for _line, _function, message in env.extract_translations(path.read_text("utf-8")):
            found.update(m for m in (message if isinstance(message, tuple) else (message,)) if m)
    # and what the other pages say of them
    for name in ("settings/index", "instruments/_annual_cost", "_error_texts"):
        for line in (TEMPLATES / f"{name}.html").read_text("utf-8").splitlines():
            if name == "_error_texts" and not re.search("E_(PORTFOLIO|REFERENCE)_", line):
                continue
            for _line, _function, message in env.extract_translations(_alone(line)):
                found.add(str(message))
    return found


def _alone(line: str) -> str:
    """The texts of a line, as a template that can be read by itself."""
    return "".join(f"{{{{ {x} }}}}" for x in re.findall(r'_\("[^"]*"\)', line))


def _spanish() -> dict[str, str]:
    """The catalogue as it is: what has a translation, by its English text."""
    from babel.messages.pofile import read_po

    po = TEMPLATES.parents[1] / "i18n" / "locale" / "es" / "LC_MESSAGES" / "messages.po"
    with po.open("rb") as handle:
        found: dict[str, str] = {}
        for message in read_po(handle):
            ids = message.id if isinstance(message.id, tuple | list) else (message.id,)
            strings = (
                message.string if isinstance(message.string, tuple | list) else (message.string,)
            )
            found.update({k: v for k, v in zip(ids, strings, strict=False) if k and v})
    return found


@pytest.mark.parametrize("language", ["en", "es"])
def test_no_advice_in_any_language(language: str) -> None:
    """4.k."""
    texts = _texts()
    assert len(texts) > 100
    if language == "es":
        spanish = _spanish()
        assert sorted(texts - spanish.keys()) == []  # nothing is read in English by mistake
        texts = {spanish[t] for t in texts}
    wrong = [t for t in texts if re.search(FORBIDDEN[language], t, re.IGNORECASE)]
    assert not wrong, wrong
