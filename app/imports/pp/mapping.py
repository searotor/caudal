"""Mapping of the Portfolio Performance document to canonical movements (SPEC 6.1).

Pure: no database. Account keys are the ``pp_key`` of the file; the importer turns them into
account ids. Rules (SPEC 6.1 "Mapeo"):

* A buy or sell (cross entry portfolio <-> cash account) is ONE movement in the portfolio; the
  cash box is the portfolio's reference account unless the entry is booked to another cash
  account, which is then ``cash_account_id``.
* Dividends, interest, fees and taxes that name a security go to the one portfolio that holds that
  security and has the booking account as its reference account (so the income belongs to the
  portfolio); otherwise to the cash account.
* Cash transfers and portfolio transfers become paired ``transfer_out``/``transfer_in``. The time
  of the day is dropped; ``seq`` is the order by time, then document order, within each account
  and day. Money is in the currency of the cash box; ``price`` in the currency of the security.
* Deliveries are classified by the user: unpaired transfer or adjustment.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Final

from app.core.types import MovementType
from app.imports.pp.model import PpAccount, PpDocument, PpSecurity, PpTx
from app.imports.pp.reader import SHEET_TRANSACTIONS
from app.imports.types import RowIssue, SourceRef

PRICE_STEP: Final = Decimal("0.00000001")
MIN_DATE: Final = date(1900, 1, 1)
MAX_DATE: Final = date(2100, 12, 31)
DELIVERY_DESCRIPTION: Final = "Portfolio Performance"

# account-transaction type -> (movement type, sign of the movement amount)
_CASH_TYPES: Final[dict[str, tuple[MovementType, int]]] = {
    "DEPOSIT": (MovementType.CONTRIBUTION, 1),
    "REMOVAL": (MovementType.WITHDRAWAL, -1),
    "INTEREST": (MovementType.INTEREST, 1),
    "INTEREST_CHARGE": (MovementType.FEE, -1),
    "DIVIDENDS": (MovementType.DIVIDEND, 1),
    "FEES": (MovementType.FEE, -1),
    "FEES_REFUND": (MovementType.FEE, 1),
    "TAXES": (MovementType.TAX, -1),
    "TAX_REFUND": (MovementType.TAX, 1),
}
_SECURITY_BOUND: Final = frozenset({"DIVIDENDS"})
_ATTRIBUTED: Final = frozenset(
    {"DIVIDENDS", "INTEREST", "FEES", "FEES_REFUND", "TAXES", "TAX_REFUND"}
)


@dataclass(slots=True)
class Draft:
    tx: PpTx
    account_key: str
    type: MovementType
    amount: Decimal
    currency: str
    units: Decimal | None = None
    price: Decimal | None = None
    fee: Decimal | None = None
    tax: Decimal | None = None
    cost_override: Decimal | None = None
    description: str | None = None
    instrument_key: str | None = None
    cash_account_key: str | None = None
    peer: int | None = None  # index in ``Mapped.drafts`` of the paired leg
    seq: int = 0

    @property
    def day(self) -> date:
        return self.tx.when.date()


@dataclass(slots=True)
class Mapped:
    drafts: list[Draft] = field(default_factory=list)
    issues: list[RowIssue] = field(default_factory=list)
    deliveries: list[int] = field(default_factory=list)  # transaction numbers
    counts: dict[str, int] = field(default_factory=dict)


def _price(gross: Decimal, units: Decimal) -> Decimal | None:
    if units <= 0 or gross <= 0:
        return None
    with localcontext() as ctx:
        ctx.prec = 34
        value = (gross / units).quantize(PRICE_STEP, rounding=ROUND_HALF_EVEN)
    return value if value > 0 else None


class _Mapper:
    def __init__(self, doc: PpDocument, choices: Mapping[int, str] | None) -> None:
        self.doc = doc
        self.choices = choices or {}
        self.out = Mapped()
        self.accounts: dict[str, PpAccount] = {a.key: a for a in doc.accounts}
        self.securities: dict[str, PpSecurity] = {s.key: s for s in doc.securities}
        self.txs: dict[str, PpTx] = {t.key: t for t in doc.txs}
        self.holders: dict[str, set[str]] = {}
        for t in doc.txs:
            owner = self.accounts.get(t.owner)
            if t.security is not None and owner is not None and owner.kind == "portfolio":
                self.holders.setdefault(t.security, set()).add(owner.key)
        self.claimed: set[str] = set()

    # -- helpers
    def issue(self, tx: PpTx, code: str, field_name: str | None = None) -> None:
        self.out.issues.append(RowIssue(SourceRef(SHEET_TRANSACTIONS, tx.number), code, field_name))

    def skip(self) -> None:
        self.out.counts["skipped"] = self.out.counts.get("skipped", 0) + 1

    def add(self, draft: Draft) -> int:
        self.out.drafts.append(draft)
        return len(self.out.drafts) - 1

    def valid_common(self, tx: PpTx) -> bool:
        if not MIN_DATE <= tx.when.date() <= MAX_DATE:
            self.issue(tx, "E_PP_DATE", "date")
            return False
        if tx.fee < 0 or tx.tax < 0:
            self.issue(tx, "E_PP_AMOUNT", "units")
            return False
        return True

    def peer_of(self, tx: PpTx) -> PpTx | None:
        peer = self.txs.get(tx.peer) if tx.peer is not None else None
        if peer is None or peer.peer != tx.key or peer.key == tx.key:
            return None
        return peer

    # -- dispatch
    def run(self) -> Mapped:
        for tx in self.doc.txs:
            owner = self.accounts.get(tx.owner)
            if owner is None or not self.valid_common(tx):
                if owner is None:
                    self.issue(tx, "E_PP_REF", "owner")
                continue
            if owner.kind == "cash":
                self.cash(tx, owner)
            else:
                self.portfolio(tx, owner)
        for tx in self.doc.txs:
            owner = self.accounts.get(tx.owner)
            if (
                owner is not None
                and owner.kind == "cash"
                and tx.type in ("BUY", "SELL")
                and tx.key not in self.claimed
            ):
                self.issue(tx, "E_PP_CROSS_ENTRY", "crossEntry")
        self.assign_seq()
        counts = self.out.counts
        for draft in self.out.drafts:
            counts[draft.type.value] = counts.get(draft.type.value, 0) + 1
        counts["prices"] = sum(len(v) for v in self.doc.prices.values())
        for name, n in sorted(self.doc.ignored.items()):
            counts[f"ignored:{name}"] = n
        return self.out

    def assign_seq(self) -> None:
        groups: dict[tuple[str, date], list[Draft]] = {}
        for draft in self.out.drafts:
            groups.setdefault((draft.account_key, draft.day), []).append(draft)
        for drafts in groups.values():
            drafts.sort(key=lambda d: (d.tx.when, d.tx.number))
            for rank, draft in enumerate(drafts):
                draft.seq = rank

    # -- cash accounts
    def attributed(self, tx: PpTx, owner: PpAccount) -> str:
        if tx.security is None or tx.type not in _ATTRIBUTED:
            return owner.key
        candidates = [
            key
            for key in self.holders.get(tx.security, ())
            if self.accounts[key].reference == owner.key
        ]
        return candidates[0] if len(candidates) == 1 else owner.key

    def cash(self, tx: PpTx, owner: PpAccount) -> None:
        if tx.type in ("BUY", "SELL"):
            return  # the portfolio side maps the pair
        if tx.type in ("TRANSFER_OUT", "TRANSFER_IN"):
            self.cash_transfer(tx)
            return
        spec = _CASH_TYPES.get(tx.type)
        if spec is None:
            self.issue(tx, "E_PP_TYPE", "type")
            return
        mtype, sign = spec
        if tx.amount < 0:
            self.issue(tx, "E_PP_AMOUNT", "amount")
            return
        if tx.amount == 0:
            self.skip()
            return
        if tx.type in _SECURITY_BOUND and (
            tx.security is None or tx.security not in self.securities
        ):
            self.issue(tx, "E_PP_REF", "security")
            return
        draft = Draft(
            tx=tx,
            account_key=self.attributed(tx, owner),
            type=mtype,
            amount=sign * tx.amount,
            currency=tx.currency,
            instrument_key=tx.security,
        )
        if mtype in (MovementType.DIVIDEND, MovementType.INTEREST):
            draft.fee = tx.fee if tx.fee > 0 else None
            draft.tax = tx.tax if tx.tax > 0 else None
        self.add(draft)

    def cash_transfer(self, tx: PpTx) -> None:
        peer = self.peer_of(tx)
        if peer is None or tx.cross != "account-transfer":
            self.issue(tx, "E_PP_CROSS_ENTRY", "crossEntry")
            return
        if tx.type == "TRANSFER_IN":
            if peer.type != "TRANSFER_OUT":
                self.issue(tx, "E_PP_CROSS_ENTRY", "crossEntry")
            return  # mapped together with its TRANSFER_OUT
        peer_owner = self.accounts.get(peer.owner)
        if peer.type != "TRANSFER_IN" or peer_owner is None or peer_owner.kind != "cash":
            self.issue(tx, "E_PP_CROSS_ENTRY", "crossEntry")
            return
        if tx.amount < 0 or peer.amount < 0 or not self.valid_common(peer):
            self.issue(tx, "E_PP_AMOUNT", "amount")
            return
        if tx.amount == 0 and peer.amount == 0:
            self.skip()
            return
        out = self.add(
            Draft(
                tx=tx,
                account_key=tx.owner,
                type=MovementType.TRANSFER_OUT,
                amount=-tx.amount,
                currency=tx.currency,
            )
        )
        inn = self.add(
            Draft(
                tx=peer,
                account_key=peer.owner,
                type=MovementType.TRANSFER_IN,
                amount=peer.amount,
                currency=peer.currency,
            )
        )
        self.out.drafts[out].peer = inn
        self.out.drafts[inn].peer = out

    # -- portfolios
    def portfolio(self, tx: PpTx, owner: PpAccount) -> None:
        kind = tx.type
        if kind in ("BUY", "SELL"):
            self.buy_sell(tx, owner)
        elif kind in ("TRANSFER_OUT", "TRANSFER_IN"):
            self.portfolio_transfer(tx)
        elif kind in ("DELIVERY_INBOUND", "DELIVERY_OUTBOUND"):
            self.delivery(tx, owner)
        else:
            self.issue(tx, "E_PP_TYPE", "type")

    def security_of(self, tx: PpTx) -> PpSecurity | None:
        security = self.securities.get(tx.security) if tx.security is not None else None
        if security is None:
            self.issue(tx, "E_PP_REF", "security")
        return security

    def share_count(self, tx: PpTx) -> Decimal | None:
        if tx.shares <= 0:
            self.issue(tx, "E_PP_SHARES", "shares")
            return None
        return tx.shares

    def quote(
        self, tx: PpTx, security: PpSecurity, gross: Decimal, units: Decimal
    ) -> Decimal | None:
        """Price per unit in the currency of the security (SPEC 6.1 "Divisas")."""
        if tx.currency == security.currency:
            return _price(gross, units)
        if tx.gross_currency == security.currency and tx.gross_amount is not None:
            return _price(tx.gross_amount, units)
        return None

    def buy_sell(self, tx: PpTx, owner: PpAccount) -> None:
        peer = self.peer_of(tx)
        cash = self.accounts.get(peer.owner) if peer is not None else None
        if (
            peer is None
            or cash is None
            or cash.kind != "cash"
            or peer.type != tx.type
            or tx.cross != "buysell"
        ):
            self.issue(tx, "E_PP_CROSS_ENTRY", "crossEntry")
            return
        self.claimed.add(peer.key)
        if (
            peer.amount != tx.amount
            or peer.currency != tx.currency
            or peer.when.date() != tx.when.date()
        ):
            self.issue(tx, "E_PP_CROSS_ENTRY", "amount")  # both sides must book the same
            return
        security = self.security_of(tx)
        units = self.share_count(tx)
        if security is None or units is None:
            return
        if tx.amount < 0:
            self.issue(tx, "E_PP_AMOUNT", "amount")
            return
        buying = tx.type == "BUY"
        gross = tx.amount - tx.fee - tx.tax if buying else tx.amount + tx.fee + tx.tax
        draft = Draft(
            tx=tx,
            account_key=owner.key,
            type=MovementType.BUY if buying else MovementType.SELL,
            amount=-tx.amount if buying else tx.amount,
            currency=tx.currency,
            units=units if buying else -units,
            price=self.quote(tx, security, gross, units),
            fee=tx.fee if tx.fee > 0 else None,
            tax=tx.tax if tx.tax > 0 else None,
            instrument_key=security.key,
            cash_account_key=None if owner.reference == cash.key else cash.key,
        )
        self.add(draft)

    def portfolio_transfer(self, tx: PpTx) -> None:
        peer = self.peer_of(tx)
        peer_owner = self.accounts.get(peer.owner) if peer is not None else None
        if (
            peer is None
            or peer_owner is None
            or peer_owner.kind != "portfolio"
            or tx.cross != "portfolio-transfer"
        ):
            self.issue(tx, "E_PP_CROSS_ENTRY", "crossEntry")
            return
        if tx.type == "TRANSFER_IN":
            if peer.type != "TRANSFER_OUT":
                self.issue(tx, "E_PP_CROSS_ENTRY", "crossEntry")
            return
        if peer.type != "TRANSFER_IN" or peer.security != tx.security or peer.shares != tx.shares:
            self.issue(tx, "E_PP_CROSS_ENTRY", "crossEntry")
            return
        security = self.security_of(tx)
        units = self.share_count(tx)
        if security is None or units is None or not self.valid_common(peer):
            return
        out = self.add(
            Draft(
                tx=tx,
                account_key=tx.owner,
                type=MovementType.TRANSFER_OUT,
                amount=Decimal(0),
                currency=tx.currency,
                units=-units,
                instrument_key=security.key,
                price=self.quote(tx, security, tx.amount, units),
            )
        )
        inn = self.add(
            Draft(
                tx=peer,
                account_key=peer.owner,
                type=MovementType.TRANSFER_IN,
                amount=Decimal(0),
                currency=peer.currency,
                units=units,
                instrument_key=security.key,
                price=self.quote(peer, security, peer.amount, units),
            )
        )
        self.out.drafts[out].peer = inn
        self.out.drafts[inn].peer = out

    def delivery(self, tx: PpTx, owner: PpAccount) -> None:
        security = self.security_of(tx)
        units = self.share_count(tx)
        if security is None or units is None:
            return
        if tx.amount < 0:
            self.issue(tx, "E_PP_AMOUNT", "amount")
            return
        self.out.deliveries.append(tx.number)
        inbound = tx.type == "DELIVERY_INBOUND"
        as_transfer = self.choices.get(tx.number, "transfer") == "transfer"
        gross = tx.amount - tx.fee - tx.tax if inbound else tx.amount + tx.fee + tx.tax
        if as_transfer:
            mtype = MovementType.TRANSFER_IN if inbound else MovementType.TRANSFER_OUT
        else:
            mtype = MovementType.ADJUSTMENT
        self.add(
            Draft(
                tx=tx,
                account_key=owner.key,
                type=mtype,
                amount=Decimal(0),
                currency=tx.currency,
                units=units if inbound else -units,
                price=self.quote(tx, security, gross, units),
                cost_override=tx.amount if inbound and tx.amount > 0 else None,
                description=None if as_transfer else DELIVERY_DESCRIPTION,
                instrument_key=security.key,
            )
        )


def map_document(doc: PpDocument, choices: Mapping[int, str] | None = None) -> Mapped:
    """Canonical drafts of a document. ``choices`` maps a delivery's transaction number to
    ``"transfer"`` or ``"adjustment"`` (default ``"transfer"``)."""
    return _Mapper(doc, choices).run()
