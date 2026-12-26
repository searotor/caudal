"""Support for the Portfolio Performance importer tests: environment, mappings and demo files.

Everything is invented (demo/ppxml.py builds the XML from the invented demo ledger).
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import Actor, Role
from app.db.audit import install_audit
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from app.imports.pp.importer import PP_LIMITS, PortfolioPerformanceImporter
from app.imports.pp.types import PpAccountMapping, PpMapping, PpPreview
from app.imports.readers import read_workbook
from app.imports.tmpfiles import TmpFiles
from app.imports.types import (
    FileOptions,
    FileType,
    Limits,
    NewInstitution,
    NewInstrument,
    SourceRef,
    TmpFile,
    Workbook,
)

ADMIN = Actor(kind="user", id="1", role=Role.ADMIN)
VIEWER = Actor(kind="user", id="2", role=Role.VIEWER)
REPO = Path(__file__).resolve().parents[2]


def load_demo_module(name: str) -> ModuleType:
    """Load demo/<name>.py by path (demo/ is not a package)."""
    spec = importlib.util.spec_from_file_location(f"demo_{name}", REPO / "demo" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class InlineSandbox:
    """Reads in-process with the same reader the child process runs."""

    def __init__(self, tmp_dir: Path) -> None:
        self.tmp_dir = tmp_dir

    def run(
        self, tmp_path: TmpFile, file_type: FileType, options: FileOptions, limits: Limits
    ) -> Workbook:
        data = (self.tmp_dir / tmp_path.token).read_bytes()
        return read_workbook(data, file_type, options, limits)


@dataclass
class PpEnv:
    engine: Engine
    factory: sessionmaker[Session]
    tmp: TmpFiles
    importer: PortfolioPerformanceImporter
    tmp_dir: Path

    def upload(self, data: bytes) -> TmpFile:
        return self.tmp.write([data], PP_LIMITS.max_bytes)

    def preview(self, data: bytes) -> PpPreview:
        return self.importer.preview(self.upload(data), ADMIN)


def make_pp_env(tmp_path: Path) -> Iterator[PpEnv]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    engine = create_db_engine(tmp_path / "caudal.db")
    upgrade_to_head(engine)
    factory = make_session_factory(engine)
    install_audit(factory)
    tmp_dir = tmp_path / "tmp"
    tmp = TmpFiles(tmp_dir)
    importer = PortfolioPerformanceImporter(factory, tmp, InlineSandbox(tmp_dir))
    yield PpEnv(engine, factory, tmp, importer, tmp_dir)
    engine.dispose()


def default_mapping(
    preview: PpPreview,
    *,
    deliveries: Mapping[SourceRef, Any] | None = None,
    institution: str = "Entidad PP de prueba",
) -> PpMapping:
    """Cash accounts as ``current``, portfolios as ``brokerage``, every security as new."""
    accounts = {
        a.pp_key: PpAccountMapping(
            institution_id=NewInstitution(institution),
            account_type="current" if a.kind == "cash" else "brokerage",
            holders={},
        )
        for a in preview.accounts
    }
    securities = {
        s.pp_key: NewInstrument(
            name=s.name, isin=s.isin, ticker=s.ticker, other_code=None, currency=s.currency
        )
        for s in preview.securities
    }
    return PpMapping(
        accounts=accounts,
        securities=securities,
        deliveries=dict(deliveries)
        if deliveries is not None
        else {ref: "transfer" for ref in preview.deliveries},
    )


def dec(value: str | Decimal | None) -> Decimal | None:
    return None if value is None else Decimal(value)


# --------------------------------------------------------------------------- invented documents


class Doc:
    """A small invented PP document built with the demo's XML tree (``demo/ppxml.Node``).

    References are written as ``Node.target`` links: ``render`` computes the XStream relative
    paths (or ``id`` attributes), so the tests never type a path by hand.
    """

    def __init__(self, version: int = 70, base: str = "EUR") -> None:
        self.px = load_demo_module("ppxml")
        self.root = self.px.Node("client", is_object=True)
        self.root.leaf("version", str(version))
        self.root.leaf("baseCurrency", base)
        self.securities = self.root.add("securities")
        self.root.add("watchlists")
        self.accounts = self.root.add("accounts")
        self.portfolios = self.root.add("portfolios")
        for tag in ("plans", "taxonomies", "dashboards", "properties", "settings"):
            self.root.add(tag)
        self.count = 0

    def _uuid(self) -> str:
        self.count += 1
        return f"00000000-0000-4000-8000-{self.count:012d}"

    def security(
        self,
        name: str,
        currency: str = "EUR",
        isin: str | None = None,
        ticker: str | None = None,
        prices: tuple[tuple[str, int], ...] = (),
    ) -> Any:
        node = self.securities.add("security")
        node.is_object = True
        node.leaf("uuid", self._uuid())
        node.leaf("name", name)
        node.leaf("currencyCode", currency)
        if isin:
            node.leaf("isin", isin)
        if ticker:
            node.leaf("tickerSymbol", ticker)
        holder = node.add("prices")
        for day, value in prices:
            holder.add("price", attrs=[("t", day), ("v", str(value))])
        return node

    def account(self, name: str, currency: str = "EUR") -> Any:
        node = self.accounts.add("account")
        node.is_object = True
        node.leaf("uuid", self._uuid())
        node.leaf("name", name)
        node.leaf("currencyCode", currency)
        node.leaf("isRetired", "false")
        node.add("transactions")
        return node

    def portfolio(self, name: str, reference: Any | None) -> Any:
        node = self.portfolios.add("portfolio")
        node.is_object = True
        node.leaf("uuid", self._uuid())
        node.leaf("name", name)
        node.leaf("isRetired", "false")
        if reference is not None:
            node.add("referenceAccount").target = reference
        node.add("transactions")
        return node

    def _tx(
        self,
        owner: Any,
        tag: str,
        kind: str,
        when: str,
        currency: str,
        amount: int,
        security: Any | None = None,
        shares: int = 0,
        units: tuple[Any, ...] = (),
    ) -> Any:
        tx = owner.children[-1].add(tag)
        tx.is_object = True
        tx.leaf("uuid", self._uuid())
        tx.leaf("date", when)
        tx.leaf("currencyCode", currency)
        tx.leaf("amount", str(amount))
        if security is not None:
            tx.add("security").target = security
        tx.leaf("shares", str(shares))
        if units:
            holder = tx.add("units")
            for unit in units:
                holder.children.append(unit)
                unit.parent = holder
        tx.leaf("type", kind)
        return tx

    def unit(
        self, kind: str, currency: str, cents: int, forex: tuple[str, int, str] | None = None
    ) -> Any:
        node = self.px.Node("unit", [("type", kind)])
        node.add("amount", attrs=[("currency", currency), ("amount", str(cents))])
        if forex is not None:
            node.add("forex", attrs=[("currency", forex[0]), ("amount", str(forex[1]))])
            node.leaf("exchangeRate", forex[2])
        return node

    def cash(
        self,
        account: Any,
        kind: str,
        when: str,
        cents: int,
        currency: str = "EUR",
        security: Any | None = None,
        units: tuple[Any, ...] = (),
    ) -> Any:
        return self._tx(
            account,
            "account-transaction",
            kind,
            when,
            currency,
            cents,
            security=security,
            units=units,
        )

    def trade(
        self,
        portfolio: Any,
        account: Any,
        security: Any,
        kind: str,
        when: str,
        cents: int,
        shares: int,
        currency: str = "EUR",
        units: tuple[Any, ...] = (),
    ) -> tuple[Any, Any]:
        a_tx = self._tx(
            account, "account-transaction", kind, when, currency, cents, security=security
        )
        p_tx = self._tx(
            portfolio,
            "portfolio-transaction",
            kind,
            when,
            currency,
            cents,
            security=security,
            shares=shares,
            units=units,
        )
        entry = a_tx.add("crossEntry", attrs=[("class", "buysell")])
        entry.is_object = True
        entry.add("portfolio").target = portfolio
        entry.add("portfolioTransaction").target = p_tx
        entry.add("account").target = account
        entry.add("accountTransaction").target = a_tx
        ref = p_tx.add("crossEntry", attrs=[("class", "buysell")])
        ref.target = entry
        # XStream writes the cross entry before `shares`; the order of children is free for us.
        return a_tx, p_tx

    def transfer(
        self,
        kind: str,
        source: Any,
        target: Any,
        out_when: str,
        in_when: str,
        out_cents: int,
        in_cents: int,
        currency: str = "EUR",
        security: Any | None = None,
        shares: int = 0,
    ) -> tuple[Any, Any]:
        """``kind`` is ``account-transfer`` or ``portfolio-transfer``."""
        tag = "account-transaction" if kind == "account-transfer" else "portfolio-transaction"
        t_out = self._tx(
            source,
            tag,
            "TRANSFER_OUT",
            out_when,
            currency,
            out_cents,
            security=security,
            shares=shares,
        )
        t_in = self._tx(
            target,
            tag,
            "TRANSFER_IN",
            in_when,
            currency,
            in_cents,
            security=security,
            shares=shares,
        )
        entry = t_out.add("crossEntry", attrs=[("class", kind)])
        entry.is_object = True
        names = (
            ("accountFrom", "accountTo")
            if kind == "account-transfer"
            else ("portfolioFrom", "portfolioTo")
        )
        entry.add(names[0]).target = source
        entry.add("transactionFrom").target = t_out
        entry.add(names[1]).target = target
        entry.add("transactionTo").target = t_in
        t_in.add("crossEntry", attrs=[("class", kind)]).target = entry
        return t_out, t_in

    def delivery(
        self,
        portfolio: Any,
        security: Any,
        kind: str,
        when: str,
        cents: int,
        shares: int,
        currency: str = "EUR",
    ) -> Any:
        return self._tx(
            portfolio,
            "portfolio-transaction",
            kind,
            when,
            currency,
            cents,
            security=security,
            shares=shares,
        )

    def bytes(self, mode: str = "relative") -> bytes:
        return str(self.px.render(self.root, mode)).encode("utf-8")
