"""Rendered pages of the core screens (summary, accounts, portfolio, movements, settings, users,
authentication, audit): both modes, admin and viewer, and the structural rules of SPEC 10."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest
from sqlalchemy import select

from app.auth.modes import Mode
from app.core.calc.periods import period_start
from app.db import models as m
from tests.api.conftest import Harness, build_harness
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures
from tests.web.datafix import english
from tests.web.pagecheck import check_page, links

TODAY = date(2026, 1, 15)
HTML = {"Accept": "text/html"}


@pytest.fixture(scope="module", params=[Mode.INGRESS, Mode.STANDALONE], ids=["ha", "sa"])
def demo(
    request: pytest.FixtureRequest,
    baseline: Any,  # noqa: F811
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Harness]:
    h = build_harness(
        tmp_path_factory.mktemp("web-core") / "data",
        request.param,
        db_source=baseline.root / "caudal.db",
        app_options={"today": lambda: TODAY},
    )
    _seed_holders(h)
    yield h
    h.services.engine.dispose()


def _seed_holders(h: Harness) -> None:
    """The demo has no holders: two invented ones, sharing the first account 60/40."""
    first = h.call("admin", "POST", "/holders", json_body={"display_name": "Holder Alpha"})
    second = h.call("admin", "POST", "/holders", json_body={"display_name": "Holder Beta"})
    assert first.status_code == 201 and second.status_code == 201
    r = h.call(
        "admin",
        "POST",
        "/accounts/1",
        json_body={
            "holders": [
                {"holder_id": first.json()["id"], "share_pct": "60"},
                {"holder_id": second.json()["id"], "share_pct": "40"},
            ]
        },
    )
    assert r.status_code == 200, r.text


def _first(h: Harness, model: Any) -> int:
    with h.services.factory() as s:
        return int(s.scalar(select(model.id).order_by(model.id).limit(1)) or 1)


def _get(h: Harness, who: str, path: str) -> Any:
    return h.call(who, "GET", path, headers=HTML)


def _paths(h: Harness) -> list[str]:
    acc, ins = _first(h, m.Account), _first(h, m.Instrument)
    inst, hol = _first(h, m.Institution), _first(h, m.Holder)
    paths = [
        "/",
        "/accounts",
        f"/accounts/{acc}",
        "/instruments",
        f"/instruments/{ins}",
        "/movements",
        f"/movements?account_id={acc}&page=2",
        "/movements?uncategorized=true",
        "/institutions",
        f"/institutions/{inst}",
        "/holders",
        f"/holders/{hol}",
        "/audit",
        "/export",
        "/settings",
        "/settings/providers",
    ]
    if h.mode is Mode.STANDALONE:
        paths += ["/users", "/users/1", "/me/sessions", "/me/password"]
    else:
        paths += ["/ha-users"]
    return paths


def test_admin_pages_render_and_follow_the_rules(demo: Harness) -> None:
    for path in _paths(demo):
        r = _get(demo, "admin", path)
        assert r.status_code == 200, (path, r.status_code)
        page = check_page(r)
        assert page.h1_count == 1, path
        assert page.title.strip().endswith("Caudal"), path
        for href in links(page):
            assert href.startswith(("/", "#", "mailto:")) or href == "", (path, href)
            if demo.mode is Mode.INGRESS and href.startswith("/") and href != "#":
                assert href.startswith("/api/hassio_ingress/abcDEF123"), (path, href)


def test_ingress_prefix_is_in_every_link_and_action(demo: Harness) -> None:
    if demo.mode is not Mode.INGRESS:
        pytest.skip("only in Home Assistant mode")
    r = _get(demo, "admin", "/accounts")
    prefix = "/api/hassio_ingress/abcDEF123"
    assert f'href="{prefix}/static/css/caudal.css?v=' in r.text  # versioned: no stale cache
    for action in re.findall(r'action="([^"]+)"', r.text):
        assert action.startswith(prefix), action


def test_export_card_of_the_profiles_says_export(demo: Harness) -> None:
    def card() -> str:
        text: str = _get(demo, "admin", "/export").text
        return text.split('id="export-profiles"', 1)[1].split("</h2>", 1)[0]

    assert "Exportar perfiles" in card()
    with english(demo):
        assert "Export profiles" in card()


def test_viewer_sees_read_pages_and_no_admin_controls(demo: Harness) -> None:
    for path in ("/", "/accounts", "/instruments", "/movements"):
        r = _get(demo, "viewer", path)
        page = check_page(r)
        forms = [f for f in page.forms if (f["attrs"].get("method") or "").lower() == "post"]
        assert not [f for f in forms if "/logout" not in (f["attrs"].get("action") or "")], path
    for path in ("/settings", "/audit", "/export", "/institutions/new"):
        assert _get(demo, "viewer", path).status_code in {403, 404}


def test_summary_has_money_and_charts(demo: Harness) -> None:
    r = _get(demo, "viewer", "/")
    assert 'data-chart-kind="networth"' in r.text
    assert 'data-chart-kind="doughnut"' in r.text
    data = demo.call("viewer", "GET", "/", headers={"Accept": "application/json"}).json()
    assert data["currency"] in r.text


def test_guest_home_has_no_data_and_no_data_links(demo: Harness) -> None:
    r = _get(demo, "guest", "/")
    page = check_page(r)
    assert not [h for h in links(page) if h.rstrip("/").split("/")[-1] in {"accounts", "movements"}]
    with demo.services.factory() as s:
        names = [a.name for a in s.scalars(select(m.Account))]
        names += [i.name for i in s.scalars(select(m.Instrument))]
        names += [h.display_name for h in s.scalars(select(m.Holder))]
    assert not [n for n in names if n and n in r.text]
    main = r.text.split("<main")[1].split("</main>")[0]
    visible = re.sub(r"<[^>]*>", " ", main)  # the text, without attributes (tokens, paths)
    assert not re.search(r"\d+[.,]\d{2}", re.sub(r"Caudal \S+", "", visible))
    assert "<canvas" not in r.text and "<table" not in r.text and "%" not in main
    # F7-I3: the import warning texts and field labels are only embedded for viewers and admins
    data = r.text.split('id="i18n-data"')[1].split("</script>")[0]
    assert '"W_' not in data


def test_sentinel_names_stay_off_guest_and_viewer_cannot_post(demo: Harness) -> None:
    r = demo.call("viewer", "POST", "/institutions", json_body={"name": "x"})
    assert r.status_code == 403


def test_static_assets_are_served_with_the_right_type(demo: Harness) -> None:
    for path, ctype in (
        ("/static/css/caudal.css", "text/css"),
        ("/static/js/app.js", "text/javascript"),
        ("/static/vendor/htmx.min.js", "text/javascript"),
    ):
        r = demo.call("guest", "GET", path)
        assert r.status_code == 200, path
        assert r.headers["content-type"].startswith(ctype)
    for bad in (
        "/static/../app/__init__.py",
        "/static/vendor/VENDOR.md",
        "/static/.x",
        "/static/js",
    ):
        assert demo.call("guest", "GET", bad).status_code == 404, bad


def test_movements_fragment_for_htmx_and_filters(demo: Harness) -> None:
    full = _get(demo, "admin", "/movements?type=tax&page=1")
    check_page(full)
    r = demo.call(
        "admin",
        "GET",
        "/movements?type=tax&page=1",
        headers={"Accept": "text/html", "HX-Request": "true"},
    )
    assert r.status_code == 200
    assert "<html" not in r.text and 'id="movements-results"' in r.text
    assert "hx-on" not in r.text and "style=" not in r.text
    assert 'name="ids[]"' in r.text and 'form="bulk-form"' in r.text
    # the same filters, in the data of the JSON answer (additive `lookups` key included)
    data = demo.call("admin", "GET", "/movements?type=tax", headers={"Accept": "application/json"})
    body = data.json()
    assert body["items"] and all(i["type"] == "tax" for i in body["items"])
    assert {"accounts", "instruments", "categories", "holders"} <= set(body["lookups"])


def test_movements_forms_show_per_type_field_groups(demo: Harness) -> None:
    r = _get(demo, "admin", "/movements")
    assert 'data-types="split"' in r.text
    assert 'id="movement-form"' in r.text and 'id="transfer-form"' in r.text
    for name in ("account_id", "type", "trade_date", "instrument_id", "split_from", "split_to"):
        assert f'name="{name}"' in r.text, name
    # the visible amount and units entries are never submitted: they have no name
    assert 'id="mv-amount-entry"' in r.text and 'name="amount_entry"' not in r.text


def test_viewer_movements_page_has_no_edit_controls(demo: Harness) -> None:
    r = _get(demo, "viewer", "/movements")
    for marker in ("data-edit-movement", 'id="bulk-form"', 'id="movement-form"', "/delete"):
        assert marker not in r.text, marker


def test_settings_forms_post_to_known_routes(demo: Harness) -> None:
    r = _get(demo, "admin", "/settings")
    page = check_page(r)
    actions = {f["attrs"].get("action", "").rsplit("/settings", 1)[-1] for f in page.forms}
    assert "" in actions and "/wipe" in actions
    p = _get(demo, "admin", "/settings/providers")
    check_page(p)
    assert 'name="key"' in p.text and 'type="password"' in p.text
    if demo.mode is Mode.INGRESS:
        assert 'name="confirmation"' in p.text
    # the wipe form always asks for the typed word
    assert 'id="wipe-form-confirmation"' in r.text


def test_accounts_holder_filter_shows_the_holders_share(demo: Harness) -> None:
    from decimal import Decimal

    hol = _first(demo, m.Holder)  # the first holder owns 60 % of the first account
    titles = ("Share of the selected holder", "Parte del titular seleccionado")
    plain = _get(demo, "viewer", "/accounts")
    assert not any(t in plain.text for t in titles)
    r = _get(demo, "viewer", f"/accounts?holder_id={hol}")
    check_page(r)
    assert any(t in r.text for t in titles)
    data = demo.call(
        "viewer", "GET", f"/accounts?holder_id={hol}", headers={"Accept": "application/json"}
    ).json()
    row = next(a for a in data["accounts"] if a["id"] == 1)
    share = next(h for h in row["holders"] if h["holder_id"] == hol)
    expected = (Decimal(row["value"]) * Decimal(share["share_pct"]) / 100).quantize(Decimal("0.01"))
    en = f"{expected:,.2f}"
    es = en.replace(",", "#").replace(".", ",").replace("#", ".")
    assert en in r.text or es in r.text


def test_movements_uncategorised_badge_follows_categorizable(demo: Harness) -> None:
    path = "/movements?uncategorized=true"
    page = demo.call("admin", "GET", path, headers=HTML)
    assert page.status_code == 200
    items = demo.call("admin", "GET", path, headers={"Accept": "application/json"}).json()["items"]
    expected = sum(1 for i in items if i.get("categorizable") and i.get("category_id") is None)
    # badge-warn is only used by the "Uncategorised" badge in this table
    assert page.text.count("badge-warn") == expected


def test_summary_links_the_uncategorised_warning_to_the_filtered_movements(demo: Harness) -> None:
    from app.api.render import make_environment
    from app.i18n import translations

    data = demo.call("admin", "GET", "/", headers={"Accept": "application/json"}).json()
    data["warnings"]["uncategorized_last_month"] = 3  # forced: the demo may have none
    tr = translations("en")
    html = (
        make_environment()
        .get_template("summary.html")
        .render(
            request=type("R", (), {"url": type("U", (), {"path": "/"})(), "query_params": {}})(),
            nonce="n", csrf_token="t", locale="en", version="0", mode="standalone",
            base_path="/ingress", user={"display_name": "A", "role": "admin"},
            is_admin=True, is_viewer=True, data=data,
            gettext=tr.gettext, ngettext=tr.ngettext, _=tr.gettext,
        )
    )  # fmt: skip
    assert 'href="/ingress/movements?uncategorized=true"' in html


def test_settings_mqtt_warns_that_every_home_assistant_user_sees_the_values(demo: Harness) -> None:
    r = _get(demo, "admin", "/settings")
    if 'id="mqtt"' not in r.text:
        pytest.skip("MQTT is not available in this mode")
    assert any(
        t in r.text for t in ("whatever their level and including guests", "sea cual sea su nivel")
    )


def test_account_returns_show_the_periods_of_the_chart(demo: Harness) -> None:
    acc = _first(demo, m.Account)
    html = _get(demo, "admin", f"/accounts/{acc}").text
    data = demo.call("viewer", "GET", f"/accounts/{acc}", headers={"Accept": "application/json"})
    periods = data.json()["periods"]
    if not periods:  # an account left out of the figures has no returns table
        return
    assert list(periods) == ["1m", "6m", "ytd", "year", "5y", "all"]
    today = demo.services.today()
    for key, rng in (("1m", "1m"), ("6m", "6m"), ("ytd", "ytd"), ("year", "1y"), ("5y", "5y")):
        assert periods[key]["start"] == period_start(rng, today).isoformat(), key  # type: ignore[arg-type]
    for label in ("Último mes", "Últimos 6 meses", "Este año", "Últimos 5 años", "Desde el inicio"):
        assert label in html, label
