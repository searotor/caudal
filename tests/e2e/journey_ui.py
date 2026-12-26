"""Browser helpers of the end-to-end journeys: navigation that respects the Ingress prefix and
the import wizard (upload, resolve, preview, confirm) driven through the real screens."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from tests.e2e.conftest import Watch, wait_js
from tests.e2e.journey_env import Deployment


class Ui:
    """One browser page signed in as one identity, on one deployment."""

    def __init__(self, dep: Deployment, page: Any, watch: Watch) -> None:
        self.dep = dep
        self.page = page
        self.watch = watch

    # ------------------------------------------------------------------ navigation

    def go(self, path: str) -> None:
        self.page.goto(self.dep.url_of(path))
        self.page.wait_for_load_state("networkidle")

    @property
    def path(self) -> str:
        """The path of the current page below the Ingress prefix (``/`` + rest)."""
        url = self.page.url[len(self.dep.url) :]
        return url or "/"

    def reveal(self, panel: str) -> None:
        """Press the "New ..." button that opens a create form (it stays hidden until then)."""
        self.page.click(f'[data-reveal-toggle][aria-controls="{panel}"]')
        self.page.wait_for_selector(f"#{panel}:not([hidden])")

    def submit_and_wait(self, selector: str) -> None:
        """Click a button that makes the page navigate or reload, and let it settle."""
        with self.page.expect_navigation():
            self.page.click(selector)
        self.page.wait_for_load_state("networkidle")

    def select_by_label(self, selector: str, text: str) -> None:
        """Choose the option of a (possibly lazily filled) select whose label contains ``text``."""
        wait_js(
            self.page,
            "(s) => document.querySelector(s) && document.querySelector(s).options.length > 1",
            selector,
        )
        value = self.page.locator(f"{selector} option", has_text=text).first.get_attribute("value")
        assert value is not None, (selector, text)
        self.page.select_option(selector, value)

    # ------------------------------------------------------------------ names instead of ids

    def ids_by_name(self, path: str, key: str, field: str = "name") -> dict[str, int]:
        """``{name: id}`` of a list route, read as JSON with this session."""
        return {row[field]: int(row["id"]) for row in json_of(self, path)[key]}

    def accounts(self) -> dict[str, int]:
        return self.ids_by_name("/accounts", "accounts")

    def instruments(self) -> dict[str, int]:
        return self.ids_by_name("/instruments", "instruments")

    def institutions(self) -> dict[str, int]:
        return self.ids_by_name("/institutions", "institutions")

    def holders(self) -> dict[str, int]:
        return self.ids_by_name("/holders", "holders", "display_name")

    # ------------------------------------------------------------------ first steps

    def step_state(self, step: int) -> str:
        """The badge of a first-steps item: Hecho, Pendiente or Opcional (Spanish screens)."""
        self.go("/welcome")
        badge = self.page.locator(f"#step-{step} .badge")
        assert badge.count() == 1, step
        return str(badge.inner_text()).strip()

    # ------------------------------------------------------------------ reconciliation

    def recon_state(self, account_id: int) -> str:
        """The badge of the latest snapshot of an account: Coincide, Difiere or Revisado."""
        self.go("/reconciliation")
        badge = self.page.locator(f"tr:has([data-account-id='{account_id}']) .badge")
        assert badge.count() == 1, account_id
        return str(badge.inner_text()).strip()

    def open_snapshot_of(self, account_id: int) -> None:
        self.go("/reconciliation")
        self.page.click(f"tr:has([data-account-id='{account_id}']) a")
        self.page.wait_for_url(re.compile(r"/reconciliation/\d+"))
        self.page.wait_for_load_state("networkidle")

    def check_clean(self) -> None:
        self.watch.check()

    # ------------------------------------------------------------------ structure

    def create_institution(self, name: str) -> None:
        self.go("/institutions")
        self.reveal("new-institution-panel")
        self.page.fill("#institution-create #f-name", name)
        self.submit_and_wait("#institution-create button[type=submit]")
        assert self.page.locator("table a", has_text=name).count() == 1

    def create_holder(self, name: str) -> None:
        self.go("/holders")
        self.reveal("new-holder-panel")
        self.page.fill("#holder-create #f-display_name", name)
        self.submit_and_wait("#holder-create button[type=submit]")
        assert self.page.locator("table a", has_text=name).count() == 1

    def create_account(
        self,
        institution: str,
        name: str,
        kind: str,
        holders: list[tuple[str, str]],
        *,
        liquidity: bool | None = None,
    ) -> None:
        self.go("/accounts")
        self.reveal("new-account-panel")
        self.select_by_label("#account-create select[name=institution_id]", institution)
        self.page.fill("#account-create #f-name", name)
        self.page.select_option("#account-create select[name=type]", kind)
        self.page.fill("#account-create #f-currency", "EUR")
        if liquidity is not None:
            self.page.select_option(
                "#account-create select[name=counts_as_liquidity]", "true" if liquidity else "false"
            )
        for i, (holder, pct) in enumerate(holders):
            self.select_by_label(f"#new-holder-{i}", holder)
            self.page.fill(f"#new-share-{i}", pct)
        with self.page.expect_navigation():
            self.page.click("#account-create button[type=submit]")
        self.page.wait_for_load_state("networkidle")
        assert re.search(r"/accounts/\d+$", self.page.url), self.page.url

    # ------------------------------------------------------------------ import wizard

    def upload(
        self,
        name: str,
        data: bytes,
        profile: str | None,
        *,
        account: str | None = None,
        as_of: str | None = None,
    ) -> None:
        """Step 1 of the import: file, profile, account and date; lands on the preview."""
        self.go("/import")
        self.page.set_input_files(
            "#import-file", files=[{"name": name, "mimeType": "text/plain", "buffer": data}]
        )
        if profile:
            option = self.page.locator("#import-profile option", has_text=profile).first
            self.page.select_option("#import-profile", option.get_attribute("value"))
        if account:
            self.select_by_label("#import-account", account)
        if as_of:
            self.page.fill("#import-as-of", as_of)
        self.page.click("#import-submit")
        self.page.wait_for_url(re.compile(r"/import/\d+"))
        self.page.wait_for_load_state("networkidle")

    def counts(self) -> dict[str, int]:
        """The rows-by-state card of the preview: ok, duplicate, skipped, ignored, error."""
        texts = self.page.locator("#import-counts dd").all_inner_texts()
        keys = ["ok", "duplicate", "skipped", "ignored", "error"]
        return {k: int(re.sub(r"\D", "", t) or 0) for k, t in zip(keys, texts, strict=False)}

    def resolve(self, accounts: dict[str, str] | None = None, new_instruments: bool = True) -> None:
        """Decide the accounts and instruments the file names, then refresh the preview.

        ``accounts`` maps the label the file uses to a text contained in the account name.
        """
        accounts = accounts or {}
        for _ in range(4):  # the transfer proposals only appear once the accounts are known
            page = self.page
            dirty = False
            for sel in page.locator("select[data-decision=account-alias]").all():
                ref = sel.get_attribute("data-ref") or ""
                wanted = next((v for k, v in accounts.items() if k == ref), ref)
                value = sel.locator("option", has_text=wanted).first.get_attribute("value")
                assert value, f"no account for the file label {ref!r}"
                sel.select_option(value)
                dirty = True
            if new_instruments:
                for box in page.locator("fieldset[data-decision=instrument-alias]").all():
                    box.locator("[data-role=target]").select_option("new")
                    dirty = True
            if not dirty:
                return
            with page.expect_navigation():
                page.click("[data-action=apply-decisions]")
            page.wait_for_load_state("networkidle")
            if not page.locator("#import-resolve").count():
                return

    def confirm(self) -> None:
        page = self.page
        ack = page.locator("#ack-dedupe")
        if ack.count():  # many duplicates: the acknowledgement is saved with the decisions
            ack.check()
            self.submit_and_wait("[data-action=apply-decisions]")
        wait_js(page, "() => !document.querySelector('[data-action=confirm]').disabled", timeout=10)
        with page.expect_navigation():
            page.click("[data-action=confirm]")
        page.wait_for_selector("#import-result")
        page.wait_for_load_state("networkidle")
        assert page.locator("#import-result .badge").count() >= 1

    def accept_transfers(self) -> int:
        """Tick every proposed transfer pair of the preview; returns how many pairs there are."""
        boxes = self.page.locator("input[data-decision=pair]")
        total = int(boxes.count())
        pending = [b for b in boxes.all() if not b.is_checked()]
        for box in pending:
            box.check()
        if pending:
            self.submit_and_wait("[data-action=apply-decisions]")
        assert self.page.locator("input[data-decision=pair]:not(:checked)").count() == 0
        return total

    def import_file(
        self,
        name: str,
        data: bytes,
        profile: str | None,
        *,
        account: str | None = None,
        as_of: str | None = None,
        aliases: dict[str, str] | None = None,
    ) -> dict[str, int]:
        """Upload, resolve, accept the proposed transfers, confirm.

        Returns the counts of the preview that was confirmed plus ``pairs``, the number of
        transfer pairs that were proposed (and accepted).
        """
        self.upload(name, data, profile, account=account, as_of=as_of)
        self.resolve(aliases)
        pairs = self.accept_transfers()
        counts = self.counts()
        assert counts["error"] == 0, (name, counts)
        self.confirm()
        return {**counts, "pairs": pairs}

    def movements(self, **query: Any) -> list[dict[str, Any]]:
        """Every movement of a query (all its pages), as JSON."""
        from urllib.parse import urlencode

        out: list[dict[str, Any]] = []
        page = 1
        while True:
            data = json_of(self, "/movements?" + urlencode({**query, "page": page}))
            out += data["items"]
            if len(out) >= data["total"] or not data["items"]:
                return out
            page += 1


def json_of(ui: Ui, path: str) -> Any:
    """The JSON of a read route, fetched with the session of the browser (same cookies,
    same identity header)."""
    response = ui.page.context.request.get(
        ui.dep.url_of(path), headers={"Accept": "application/json"}
    )
    assert response.status == 200, (path, response.status)
    return response.json()


def cents(value: Any) -> int:
    """An amount of the JSON (text) in whole cents, half-even like the application."""
    return int((Decimal(str(value)) * 100).to_integral_value(ROUND_HALF_EVEN))


def shown_es(value: Any) -> str:
    """The amount as the Spanish screens print it: ``12.345,60`` (two decimals)."""
    text = f"{Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_EVEN):,.2f}"
    return text.replace(",", "_").replace(".", ",").replace("_", ".")
