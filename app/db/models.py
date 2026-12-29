"""SQLAlchemy 2 models for the phase 1 schema (SPEC 4.2).

Conventions (SPEC 4.1): money and quantities are fixed-scale TEXT (`DecimalText`); enums are
TEXT + CHECK IN with a StrEnum; booleans are INTEGER 0/1 with CHECK; timestamps are UTC ISO 8601
text with 'Z'; default ON DELETE is RESTRICT.

Phase 4b (migration 0005, SPEC 4.2/4.3/5.10): `category`, `category_rule`,
`account.track_cashflow`, `movement.category_id/category_source/category_rule_id` and
`planned_expense.category_id`. Phase 8a (migration 0009): `planned_item` replaces
`planned_expense`, plus `planned_link` and `forecast_dismissal`. Phase 8c (migration 0011, only
new tables): house price indices, assets, loans and their links to movements (SPEC 4.2, 5.13).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from app.core.types import SPLIT_RATIO_MAX, MovementType, Role
from app.db.types import INDEX_VALUE, MONEY, PCT, PRICE, RATE, UNITS, utc_now_text

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


# --------------------------------------------------------------------------- enums


class AccountType(StrEnum):
    CURRENT = "current"
    SAVINGS = "savings"
    CREDIT_CARD = "credit_card"
    TERM_DEPOSIT = "term_deposit"
    BROKERAGE = "brokerage"
    FUND_ACCOUNT = "fund_account"
    PENSION_PLAN = "pension_plan"
    MANAGED_PORTFOLIO = "managed_portfolio"


class Pricing(StrEnum):
    AUTO = "auto"
    MANUAL = "manual"


class PriceSourceKind(StrEnum):
    MANUAL = "manual"
    CSV = "csv"
    IMPORT = "import"
    PROVIDER = "provider"


class FxSource(StrEnum):
    ECB = "ecb"
    MANUAL = "manual"


class MovementOrigin(StrEnum):
    MANUAL = "manual"
    PROFILE = "profile"
    PORTFOLIO_PERFORMANCE = "portfolio_performance"
    RECONCILIATION = "reconciliation"


class ProfileKind(StrEnum):
    TRANSACTIONS = "transactions"
    POSITIONS = "positions"
    CASH = "cash"
    PRICES = "prices"


class ProfileOrigin(StrEnum):
    USER = "user"
    COMMUNITY = "community"


class ProfileStatus(StrEnum):
    UNVERIFIED = "unverified"
    VERIFIED = "verified"


class BatchSource(StrEnum):
    PROFILE = "profile"
    PORTFOLIO_PERFORMANCE = "portfolio_performance"
    PRICE_CSV = "price_csv"


class BatchKind(StrEnum):
    TRANSACTIONS = "transactions"
    POSITIONS = "positions"
    CASH = "cash"
    PORTFOLIO = "portfolio"
    PRICES = "prices"


class BatchStatus(StrEnum):
    PREVIEW = "preview"
    COMMITTED = "committed"
    DISCARDED = "discarded"
    ROLLED_BACK = "rolled_back"
    EXPIRED = "expired"


class RowStatus(StrEnum):
    OK = "ok"
    DUPLICATE = "duplicate"
    SKIPPED = "skipped"
    IGNORED = "ignored"
    ERROR = "error"


class Recurrence(StrEnum):
    NONE = "none"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEMIANNUAL = "semiannual"
    YEARLY = "yearly"
    MONTHS = "months"


class PlannedDirection(StrEnum):
    INCOME = "income"
    EXPENSE = "expense"


class AmountKind(StrEnum):
    FIXED = "fixed"
    VARIABLE = "variable"


class PlannedOrigin(StrEnum):
    MANUAL = "manual"
    DETECTED = "detected"


class PlannedLinkStatus(StrEnum):
    APPLIED = "applied"
    DISMISSED = "dismissed"


class IndexSource(StrEnum):
    INE = "ine"
    EUROSTAT = "eurostat"
    FHFA = "fhfa"
    MANUAL = "manual"


class IndexFrequency(StrEnum):
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"


class IndexOrigin(StrEnum):
    DOWNLOAD = "download"
    MANUAL = "manual"
    CSV = "csv"


class AssetClass(StrEnum):
    REAL_ESTATE = "real_estate"
    VEHICLE = "vehicle"
    OTHER = "other"


class AssetSubtype(StrEnum):
    HOME = "home"
    SECOND_HOME = "second_home"
    COMMERCIAL = "commercial"
    GARAGE = "garage"
    STORAGE = "storage"
    LAND = "land"
    CAR = "car"
    MOTORCYCLE = "motorcycle"
    BOAT = "boat"
    OTHER = "other"


class ValuationModelKind(StrEnum):
    INDEX = "index"
    AGE_TABLE = "age_table"
    FIXED_RATE = "fixed_rate"
    NONE = "none"


class ValuationOrigin(StrEnum):
    APPRAISAL = "appraisal"
    TRANSACTION = "transaction"
    OWN_ESTIMATE = "own_estimate"


class LoanPurpose(StrEnum):
    MORTGAGE = "mortgage"
    VEHICLE = "vehicle"
    PERSONAL = "personal"
    OTHER = "other"


class LoanFrequency(StrEnum):
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    SEMIANNUAL = "semiannual"
    ANNUAL = "annual"


class LoanSystem(StrEnum):
    FRENCH = "french"
    GERMAN = "german"
    BULLET = "bullet"
    US_FIXED = "us_fixed"
    US_ARM = "us_arm"


class LoanDayCount(StrEnum):
    D30_360 = "30_360"
    ACT_365 = "act_365"
    ACT_360 = "act_360"


class LoanRateType(StrEnum):
    FIXED = "fixed"
    VARIABLE = "variable"
    MIXED = "mixed"


class LoanRateKind(StrEnum):
    INDEX = "index"
    RATE = "rate"


class LoanEventKind(StrEnum):
    PREPAYMENT = "prepayment"
    GRACE = "grace"
    NOVATION = "novation"
    DISBURSEMENT = "disbursement"  # phased disbursement (0.1.0.dev10)


class PrepaymentMode(StrEnum):
    REDUCE_TERM = "reduce_term"
    REDUCE_PAYMENT = "reduce_payment"


class InterestCharge(StrEnum):
    """When the interest up to a partial prepayment between two installments is charged."""

    NEXT_INSTALLMENT = "next_installment"
    DEDUCTED = "deducted"
    SEPARATE = "separate"


class LoanDueKind(StrEnum):
    INSTALLMENT = "installment"
    PREPAYMENT = "prepayment"
    DISBURSEMENT = "disbursement"


class LoanCostKind(StrEnum):
    OPENING_FEE = "opening_fee"
    APPRAISAL = "appraisal"
    NOTARY = "notary"
    REGISTRY = "registry"
    AGENCY = "agency"
    TAXES = "taxes"
    BROKER = "broker"
    OTHER = "other"


class LoanCostPaid(StrEnum):
    CHARGED = "charged"  # with a charge of its own
    WITHHELD = "withheld"  # taken out of a disbursement


class BudgetLineKind(StrEnum):
    USUAL = "usual"  # besides the bills: what was accepted up to 1.1.0
    CONTINGENCY = "contingency"
    LIMIT = "limit"
    TOTAL = "total"  # the whole of a normal month, bills included
    MONTH = "month"  # the whole of that month alone


class BudgetOrigin(StrEnum):
    PROPOSED = "proposed"
    EDITED = "edited"


class BudgetSpecialState(StrEnum):
    POSSIBLE = "possible"
    ACCEPTED = "accepted"
    DECLINED = "declined"


class BudgetMonthLineKind(StrEnum):
    CATEGORY = "category"  # without a category: what nobody has classified
    CONTINGENCY = "contingency"
    LOAN_PRINCIPAL = "loan_principal"


class RecurringGroupKind(StrEnum):
    GROUP = "group"  # a counterparty group
    TEXT = "text"  # a text of its own (`text_key`)


class RecurringReply(StrEnum):
    KEEP = "keep"
    CANCEL = "cancel"
    NOT_RECURRING = "not_recurring"


class ObservationKind(StrEnum):
    GROWTH = "growth"
    OVERRUN = "overrun"
    PRICE_RISE = "price_rise"
    DOUBLE_CHARGE = "double_charge"
    SMALL_PURCHASES = "small_purchases"
    BANK_FEES = "bank_fees"


class AdvanceState(StrEnum):
    OPEN = "open"
    SETTLING = "settling"
    CLOSED = "closed"


class ReferenceKind(StrEnum):
    MIX = "mix"  # instruments with weights
    FIXED = "fixed"  # a yearly rate


class LoanLinkStatus(StrEnum):
    APPLIED = "applied"
    DISMISSED = "dismissed"


class GroupKind(StrEnum):
    COUNTERPARTY = "counterparty"
    CATEGORY = "category"


class CategoryKindEnum(StrEnum):
    INCOME = "income"
    EXPENSE = "expense"
    INTERNAL = "internal"


class CategorySource(StrEnum):
    MANUAL = "manual"
    RULE = "rule"


class RuleField(StrEnum):
    DESCRIPTION = "description"
    COUNTERPARTY = "counterparty"


class RuleOp(StrEnum):
    EQUALS = "equals"
    STARTS_WITH = "starts_with"
    CONTAINS = "contains"


class RuleSign(StrEnum):
    ANY = "any"
    POSITIVE = "positive"
    NEGATIVE = "negative"


class MatchKind(StrEnum):
    TRANSFER = "transfer"
    CHARGE = "charge"
    SECURITY_TRANSFER = "security_transfer"  # 1-to-N / N-to-1 securities (SPEC 6.8, block T)


class MatchStatus(StrEnum):
    APPLIED = "applied"
    DISMISSED = "dismissed"


class MatchAction(StrEnum):
    IGNORE = "ignore"
    LINK = "link"


class Locale(StrEnum):
    ES = "es"
    EN = "en"


class ActorKind(StrEnum):
    USER = "user"
    HA = "ha"
    SYSTEM = "system"


class AuditOutcome(StrEnum):
    OK = "ok"
    DENIED = "denied"
    ERROR = "error"


class InstrumentKindEnum(StrEnum):
    FUND = "fund"
    ETF = "etf"
    ETC = "etc"
    STOCK = "stock"
    BOND = "bond"
    PENSION_PLAN = "pension_plan"
    OTHER = "other"


class InstrumentAssetClass(StrEnum):
    EQUITY = "equity"
    FIXED_INCOME = "fixed_income"
    MONEY_MARKET = "money_market"
    MIXED = "mixed"
    REAL_ESTATE = "real_estate"
    COMMODITY = "commodity"
    OTHER = "other"


class EnumText(TypeDecorator[Any]):
    """StrEnum stored as its value in TEXT (the CHECK IN constraint is declared per column)."""

    impl = Text
    cache_ok = True

    def __init__(self, enum_cls: type[StrEnum]) -> None:
        super().__init__()
        self.enum_cls = enum_cls

    def process_bind_param(self, value: Any, dialect: Any) -> str | None:
        if value is None:
            return None
        return str(self.enum_cls(value).value)

    def process_result_value(self, value: Any, dialect: Any) -> Any:
        return None if value is None else self.enum_cls(value)


# --------------------------------------------------------------------------- CHECK helpers


def _in(col: str, values: type[StrEnum]) -> str:
    return f"{col} IN ({', '.join(repr(str(m.value)) for m in values)})"


def _bool(col: str) -> str:
    return f"{col} IN (0, 1)"


def _len(col: str, lo: int, hi: int) -> str:
    return f"length({col}) BETWEEN {lo} AND {hi}"


def _pos(col: str) -> str:
    return f"CAST({col} AS REAL) > 0"


def _nonneg(col: str) -> str:
    return f"CAST({col} AS REAL) >= 0"


def _hex64(col: str) -> str:
    return f"length({col}) = 64 AND {col} NOT GLOB '*[^0-9a-f]*'"


def _ccy(col: str) -> str:
    return f"length({col}) = 3 AND {col} NOT GLOB '*[^A-Z]*'"


def _split_term(col: str) -> str:
    return f"{col} IS NULL OR (typeof({col}) = 'integer' AND {col} BETWEEN 1 AND {SPLIT_RATIO_MAX})"


def _ck(name: str, sql: str) -> CheckConstraint:
    return CheckConstraint(sql, name=name)


def _fk(target: str, ondelete: str = "RESTRICT") -> ForeignKey:
    return ForeignKey(target, ondelete=ondelete)


def _same_as_created(context: Any) -> str:
    # On insert, updated_at equals created_at (both defaults would otherwise read the clock twice).
    created = context.get_current_parameters().get("created_at")
    return created if isinstance(created, str) else utc_now_text()


class TimestampMixin:
    created_at: Mapped[str] = mapped_column(Text, default=utc_now_text, nullable=False)
    updated_at: Mapped[str] = mapped_column(
        Text, default=_same_as_created, onupdate=utc_now_text, nullable=False
    )


_ID_AUTOINC: dict[str, Any] = {"sqlite_autoincrement": True}


# --------------------------------------------------------------------------- masters


class Institution(TimestampMixin, Base):
    __tablename__ = "institution"
    __table_args__ = (
        _ck("name_len", _len("name", 1, 80)),
        _ck(
            "country_fmt",
            "country IS NULL OR (length(country) = 2 AND country NOT GLOB '*[^A-Z]*')",
        ),
        _ck("notes_len", "notes IS NULL OR length(notes) <= 500"),
        Index("ux_institution_name_lower", func.lower(text("name")), unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    country: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    archived_at: Mapped[str | None] = mapped_column(Text)


class Holder(TimestampMixin, Base):
    __tablename__ = "holder"
    __table_args__ = (
        _ck("display_name_len", _len("display_name", 1, 40)),
        _ck("slug_fmt", f"{_len('sensor_slug', 1, 32)} AND sensor_slug NOT GLOB '*[^a-z0-9_]*'"),
        UniqueConstraint("display_name"),
        UniqueConstraint("sensor_slug"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    sensor_slug: Mapped[str] = mapped_column(Text, nullable=False)
    archived_at: Mapped[str | None] = mapped_column(Text)


# Account types whose cash movements count in income and expense by default (SPEC 4.2, 5.10).
CASHFLOW_DEFAULT_TYPES = frozenset(
    {AccountType.CURRENT, AccountType.SAVINGS, AccountType.CREDIT_CARD}
)


def _track_cashflow_default(context: Any) -> bool:
    params = context.get_current_parameters()
    own_types = {str(t.value) for t in CASHFLOW_DEFAULT_TYPES}
    return str(params.get("type")) in own_types and bool(params.get("cash_tracking", True))


class Account(TimestampMixin, Base):
    __tablename__ = "account"
    __table_args__ = (
        _ck("name_len", _len("name", 1, 80)),
        _ck("type_enum", _in("type", AccountType)),
        _ck("currency_fmt", _ccy("currency")),
        _ck("cash_tracking_bool", _bool("cash_tracking")),
        _ck("counts_as_liquidity_bool", _bool("counts_as_liquidity")),
        _ck("settlement_not_self", "settlement_account_id IS NULL OR settlement_account_id <> id"),
        _ck("number_hint_len", "number_hint IS NULL OR length(number_hint) <= 8"),
        _ck(
            "closed_after_opened",
            "closed_on IS NULL OR opened_on IS NULL OR closed_on >= opened_on",
        ),
        _ck("maturity_only_deposit", "maturity_on IS NULL OR type = 'term_deposit'"),
        _ck(
            "own_cash_types",
            "type NOT IN ('current', 'savings', 'term_deposit') "
            "OR (cash_tracking = 1 AND settlement_account_id IS NULL)",
        ),
        UniqueConstraint("institution_id", "name"),
        Index("ix_account_institution", "institution_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    institution_id: Mapped[int] = mapped_column(_fk("institution.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[AccountType] = mapped_column(EnumText(AccountType), nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    cash_tracking: Mapped[bool] = mapped_column(Boolean, nullable=False)
    settlement_account_id: Mapped[int | None] = mapped_column(_fk("account.id"))
    counts_as_liquidity: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # Inline column CHECKs: migration 0005 adds the column with ALTER TABLE (no table rebuild).
    track_cashflow: Mapped[bool] = mapped_column(
        Boolean,
        _ck(
            "track_cashflow_valid",
            "track_cashflow IN (0, 1) AND (track_cashflow = 0 OR cash_tracking = 1)",
        ),
        nullable=False,
        default=_track_cashflow_default,
        server_default="0",
    )
    # "net": the interest arrives with the withholding taken off; "gross": it does not (0018).
    interest_withholding: Mapped[str] = mapped_column(
        Text,
        _ck("interest_withholding_enum", "interest_withholding IN ('unknown', 'net', 'gross')"),
        nullable=False,
        default="unknown",
        server_default="unknown",
    )
    number_hint: Mapped[str | None] = mapped_column(Text)
    opened_on: Mapped[date | None] = mapped_column(Date)
    closed_on: Mapped[date | None] = mapped_column(Date)
    maturity_on: Mapped[date | None] = mapped_column(Date)
    archived_at: Mapped[str | None] = mapped_column(Text)


class AccountHolder(Base):
    __tablename__ = "account_holder"
    __table_args__ = (
        _ck("share_range", f"{_pos('share_pct')} AND CAST(share_pct AS REAL) <= 100"),
    )

    account_id: Mapped[int] = mapped_column(_fk("account.id", "CASCADE"), primary_key=True)
    holder_id: Mapped[int] = mapped_column(_fk("holder.id"), primary_key=True)
    share_pct: Mapped[Decimal] = mapped_column(PCT, nullable=False)


class Instrument(TimestampMixin, Base):
    __tablename__ = "instrument"
    __table_args__ = (
        _ck("isin_fmt", "isin IS NULL OR (length(isin) = 12 AND isin NOT GLOB '*[^A-Z0-9]*')"),
        _ck(
            "ticker_fmt",
            "ticker IS NULL OR (length(ticker) BETWEEN 1 AND 20 "
            "AND ticker NOT GLOB '*[^A-Z0-9.^=-]*')",
        ),
        _ck("mic_len", "exchange_mic IS NULL OR length(exchange_mic) = 4"),
        _ck("other_code_len", "other_code IS NULL OR length(other_code) <= 20"),
        _ck("name_len", _len("name", 1, 120)),
        _ck("kind_enum", _in("kind", InstrumentKindEnum)),
        _ck("asset_class_enum", _in("asset_class", InstrumentAssetClass)),
        _ck("currency_fmt", _ccy("currency")),
        _ck("pricing_enum", _in("pricing", Pricing)),
        _ck("watch_bool", _bool("watch")),
        _ck(
            "has_identifier",
            "isin IS NOT NULL OR ticker IS NOT NULL OR other_code IS NOT NULL OR kind = 'other'",
        ),
        UniqueConstraint("isin"),
        Index(
            "ux_instrument_ticker_mic",
            "ticker",
            "exchange_mic",
            unique=True,
            sqlite_where=text("ticker IS NOT NULL AND exchange_mic IS NOT NULL"),
        ),
        Index(
            "ux_instrument_ticker",
            "ticker",
            unique=True,
            sqlite_where=text("ticker IS NOT NULL AND exchange_mic IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    isin: Mapped[str | None] = mapped_column(Text)
    ticker: Mapped[str | None] = mapped_column(Text)
    exchange_mic: Mapped[str | None] = mapped_column(Text)
    other_code: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    asset_class: Mapped[str] = mapped_column(Text, nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    pricing: Mapped[Pricing] = mapped_column(
        EnumText(Pricing), nullable=False, default=Pricing.AUTO, server_default="auto"
    )
    watch: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    # What the product itself takes a year, typed by the user; NULL: not known. Inline CHECK:
    # migration 0025 adds the column with ALTER TABLE.
    annual_cost_pct: Mapped[Decimal | None] = mapped_column(
        PCT,
        _ck(
            "annual_cost_range",
            "annual_cost_pct IS NULL OR CAST(annual_cost_pct AS REAL) BETWEEN 0 AND 20",
        ),
    )
    archived_at: Mapped[str | None] = mapped_column(Text)


class InstrumentPriceSource(Base):
    __tablename__ = "instrument_price_source"
    __table_args__ = (
        _ck(
            "symbol_fmt",
            f"{_len('provider_symbol', 1, 40)} AND provider_symbol NOT GLOB '*[^A-Za-z0-9._-]*'",
        ),
        _ck("priority_range", "priority BETWEEN 1 AND 9"),
        _ck("enabled_bool", _bool("enabled")),
        _ck("failures_nonneg", "consecutive_failures >= 0"),
        _ck("last_error_len", "last_error IS NULL OR length(last_error) <= 40"),
        UniqueConstraint("instrument_id", "priority"),
        Index("ix_instrument_price_source_provider", "provider"),
    )

    instrument_id: Mapped[int] = mapped_column(_fk("instrument.id", "CASCADE"), primary_key=True)
    provider: Mapped[str] = mapped_column(Text, primary_key=True)
    provider_symbol: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False)
    confirmed_at: Mapped[str | None] = mapped_column(Text)
    confirmed_by: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    last_ok_on: Mapped[date | None] = mapped_column(Date)
    last_error: Mapped[str | None] = mapped_column(Text)
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Day of the last request to the provider for this source (at most one per day, PRE-D2).
    last_attempt_on: Mapped[date | None] = mapped_column(Date)
    reload_from: Mapped[date | None] = mapped_column(Date)


class ProviderUsage(Base):
    """Requests sent to each provider per day, to enforce its daily budget (PRE-D2).

    Operational telemetry: ids and counts only, not audited.
    """

    __tablename__ = "provider_usage"
    __table_args__ = (_ck("requests_nonneg", "requests >= 0"),)

    provider: Mapped[str] = mapped_column(Text, primary_key=True)
    on_date: Mapped[date] = mapped_column(Date, primary_key=True)
    requests: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class InstrumentAlias(Base):
    __tablename__ = "instrument_alias"
    __table_args__ = (
        _ck("alias_len", _len("alias", 1, 200)),
        UniqueConstraint("alias", "profile_id"),
        Index(
            "ux_instrument_alias_global",
            "alias",
            unique=True,
            sqlite_where=text("profile_id IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[int] = mapped_column(_fk("instrument.id", "CASCADE"), nullable=False)
    alias: Mapped[str] = mapped_column(Text, nullable=False)
    profile_id: Mapped[int | None] = mapped_column(_fk("import_profile.id", "CASCADE"))


class AccountAlias(Base):
    __tablename__ = "account_alias"
    __table_args__ = (
        _ck("alias_len", _len("alias", 1, 200)),
        UniqueConstraint("alias", "profile_id"),
        Index(
            "ux_account_alias_global",
            "alias",
            unique=True,
            sqlite_where=text("profile_id IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(_fk("account.id", "CASCADE"), nullable=False)
    alias: Mapped[str] = mapped_column(Text, nullable=False)
    profile_id: Mapped[int | None] = mapped_column(_fk("import_profile.id", "CASCADE"))


# --------------------------------------------------------------------------- imports


class ImportProfile(TimestampMixin, Base):
    __tablename__ = "import_profile"
    __table_args__ = (
        _ck("name_len", _len("name", 1, 80)),
        _ck("kind_enum", _in("kind", ProfileKind)),
        _ck("origin_enum", _in("origin", ProfileOrigin)),
        _ck("catalog_ref_len", "catalog_ref IS NULL OR length(catalog_ref) <= 120"),
        _ck("catalog_sha_fmt", "catalog_sha256 IS NULL OR (" + _hex64("catalog_sha256") + ")"),
        _ck("revision_min", "revision >= 1"),
        _ck("yaml_size", "length(CAST(yaml AS BLOB)) <= 65536"),
        _ck("sha_fmt", _hex64("sha256")),
        _ck("status_enum", _in("status", ProfileStatus)),
        UniqueConstraint("name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[ProfileKind] = mapped_column(EnumText(ProfileKind), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    origin: Mapped[ProfileOrigin] = mapped_column(
        EnumText(ProfileOrigin), nullable=False, default=ProfileOrigin.USER, server_default="user"
    )
    catalog_ref: Mapped[str | None] = mapped_column(Text)
    catalog_sha256: Mapped[str | None] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    yaml: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[ProfileStatus] = mapped_column(EnumText(ProfileStatus), nullable=False)
    verified_at: Mapped[str | None] = mapped_column(Text)
    verified_by: Mapped[str | None] = mapped_column(Text)
    archived_at: Mapped[str | None] = mapped_column(Text)


class ImportBatch(Base):
    __tablename__ = "import_batch"
    __table_args__ = (
        _ck("source_enum", _in("source", BatchSource)),
        _ck("profile_sha_fmt", "profile_sha256 IS NULL OR (" + _hex64("profile_sha256") + ")"),
        _ck("kind_enum", _in("kind", BatchKind)),
        _ck("file_sha_fmt", _hex64("file_sha256")),
        _ck("file_name_len", _len("file_name", 1, 255)),
        _ck("file_size_nonneg", "file_size >= 0"),
        _ck("status_enum", _in("status", BatchStatus)),
        _ck("counts_json", "json_valid(counts)"),
        Index("ix_import_batch_status_created", "status", "created_at"),
        Index("ix_import_batch_file_sha256", "file_sha256"),
        Index("ix_import_batch_profile_committed", "profile_id", "committed_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_text)
    source: Mapped[BatchSource] = mapped_column(EnumText(BatchSource), nullable=False)
    profile_id: Mapped[int | None] = mapped_column(_fk("import_profile.id", "SET NULL"))
    profile_sha256: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[BatchKind] = mapped_column(EnumText(BatchKind), nullable=False)
    account_id: Mapped[int | None] = mapped_column(_fk("account.id"))
    file_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    file_name: Mapped[str] = mapped_column(Text, nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[BatchStatus] = mapped_column(EnumText(BatchStatus), nullable=False)
    counts: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    committed_at: Mapped[str | None] = mapped_column(Text)
    # Decisions taken in the preview and batch level warnings (JSON text, migration 0003).
    state: Mapped[str] = mapped_column(Text, nullable=False, default="{}", server_default="{}")
    # Phase 8b (migration 0010, SPEC 6.7). Column level checks: the columns are added with
    # ALTER TABLE, without rebuilding a table that others reference with ON DELETE CASCADE.
    grid_status: Mapped[str] = mapped_column(
        Text,
        CheckConstraint(
            "grid_status IN ('none', 'available', 'unavailable')", name="grid_status_enum"
        ),
        nullable=False,
        default="none",
        server_default="none",
    )
    grid_version: Mapped[int] = mapped_column(
        Integer,
        CheckConstraint("grid_version >= 0", name="grid_version_nonneg"),
        nullable=False,
        default=0,
        server_default="0",
    )
    edit_counts: Mapped[str | None] = mapped_column(
        Text,
        CheckConstraint("edit_counts IS NULL OR json_valid(edit_counts)", name="edit_counts_json"),
    )


class ImportRow(Base):
    __tablename__ = "import_row"
    __table_args__ = (
        _ck("status_enum", _in("status", RowStatus)),
        _ck("payload_json", "payload IS NULL OR json_valid(payload)"),
    )

    batch_id: Mapped[int] = mapped_column(_fk("import_batch.id", "CASCADE"), primary_key=True)
    sheet_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    row_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[RowStatus] = mapped_column(EnumText(RowStatus), nullable=False)
    payload: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(Text)
    error_field: Mapped[str | None] = mapped_column(Text)
    position: Mapped[int | None] = mapped_column(Integer)
    record_sha: Mapped[str | None] = mapped_column(
        Text,
        CheckConstraint(
            "record_sha IS NULL OR (" + _hex64("record_sha") + ")", name="record_sha_fmt"
        ),
    )
    record_ord: Mapped[int | None] = mapped_column(
        Integer,
        CheckConstraint(
            "(record_ord IS NULL) = (record_sha IS NULL)"
            " AND (record_ord IS NULL OR record_ord >= 1)",
            name="record_ord_pair",
        ),
    )


class ImportGridRow(Base):
    """One row of the editable grid of a preview (SPEC 4.2, 6.7; migration 0010)."""

    __tablename__ = "import_grid_row"
    __table_args__ = (
        _ck("sheet_index_range", "sheet_index BETWEEN 1 AND 50"),
        _ck("row_key_pos", "row_key >= 1"),
        _ck("origin_enum", "origin IN ('file', 'inserted')"),
        _ck("deleted_bool", _bool("deleted")),
        _ck("orig_iff_file", "(orig_cells IS NOT NULL) = (origin = 'file')"),
        _ck("cells_if_inserted", "origin <> 'inserted' OR cells IS NOT NULL"),
        _ck("orig_cells_json", "orig_cells IS NULL OR json_valid(orig_cells)"),
        _ck("cells_json", "cells IS NULL OR json_valid(cells)"),
        _ck("record_sha_fmt", "record_sha IS NULL OR (" + _hex64("record_sha") + ")"),
        _ck("record_pair", "(record_ord IS NULL) = (record_sha IS NULL)"),
        _ck("record_ord_pos", "record_ord IS NULL OR record_ord >= 1"),
        Index("ux_grid_position", "batch_id", "sheet_index", "position", unique=True),
    )

    batch_id: Mapped[int] = mapped_column(_fk("import_batch.id", "CASCADE"), primary_key=True)
    sheet_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    row_key: Mapped[int] = mapped_column(Integer, primary_key=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    origin: Mapped[str] = mapped_column(Text, nullable=False)
    deleted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    orig_cells: Mapped[str | None] = mapped_column(Text)
    cells: Mapped[str | None] = mapped_column(Text)
    record_sha: Mapped[str | None] = mapped_column(Text)
    record_ord: Mapped[int | None] = mapped_column(Integer)


class ImportEditTombstone(Base):
    """A row of an edited, committed file that did not come in as read (SPEC 6.7.5)."""

    __tablename__ = "import_edit_tombstone"
    __table_args__ = (
        _ck("kind_enum", "kind IN ('transactions', 'cash')"),
        _ck("fp_fmt", _hex64("fp")),
        _ck("reason_enum", "reason IN ('edited', 'deleted')"),
        Index("ix_tombstone_fp", "kind", "fp"),
        Index("ix_tombstone_batch", "batch_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[int] = mapped_column(_fk("import_batch.id", "CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    fp: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_text)


class ImportSameRow(Base):
    """A row of a file the user said is a movement already stored, by their keys (SPEC 6.6.9)."""

    __tablename__ = "import_same_row"
    __table_args__ = (
        _ck("dedupe_key_fmt", _hex64("dedupe_key")),
        _ck("kept_key_fmt", _hex64("kept_key")),
        _ck("two_keys", "kept_key <> dedupe_key"),
        Index("ux_same_row_key", "dedupe_key", "account_id", unique=True),
        Index("ix_same_row_batch", "batch_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[int] = mapped_column(_fk("import_batch.id", "CASCADE"), nullable=False)
    account_id: Mapped[int] = mapped_column(_fk("account.id", "CASCADE"), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(Text, nullable=False)  # of the omitted row
    kept_key: Mapped[str] = mapped_column(Text, nullable=False)  # of the movement it is
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_text)


# --------------------------------------------------------------------------- market data


class Price(Base):
    __tablename__ = "price"
    __table_args__ = (
        _ck("price_pos", _pos("price")),
        _ck("currency_fmt", _ccy("currency")),
        _ck("source_enum", _in("source", PriceSourceKind)),
        _ck("needs_review_bool", _bool("needs_review")),
        UniqueConstraint("instrument_id", "on_date"),
        _ID_AUTOINC,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[int] = mapped_column(_fk("instrument.id", "CASCADE"), nullable=False)
    on_date: Mapped[date] = mapped_column(Date, nullable=False)
    price: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[PriceSourceKind] = mapped_column(EnumText(PriceSourceKind), nullable=False)
    provider: Mapped[str | None] = mapped_column(Text)
    needs_review: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    import_batch_id: Mapped[int | None] = mapped_column(_fk("import_batch.id", "CASCADE"))
    fetched_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_text)


class PriceReplaced(Base):
    """The price an import batch replaced, kept to restore it when the batch is rolled back.

    `prev_batch_id` is the batch that wrote the replaced price (no foreign key: it only decides
    whether the old price may come back). Migration 0003.
    """

    __tablename__ = "price_replaced"
    __table_args__ = (
        _ck("price_pos", _pos("price")),
        _ck("currency_fmt", _ccy("currency")),
        _ck("source_enum", _in("source", PriceSourceKind)),
        _ck("needs_review_bool", _bool("needs_review")),
        UniqueConstraint("batch_id", "instrument_id", "on_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[int] = mapped_column(_fk("import_batch.id", "CASCADE"), nullable=False)
    instrument_id: Mapped[int] = mapped_column(_fk("instrument.id", "CASCADE"), nullable=False)
    on_date: Mapped[date] = mapped_column(Date, nullable=False)
    price: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[PriceSourceKind] = mapped_column(EnumText(PriceSourceKind), nullable=False)
    provider: Mapped[str | None] = mapped_column(Text)
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    prev_batch_id: Mapped[int | None] = mapped_column(Integer)
    fetched_at: Mapped[str] = mapped_column(Text, nullable=False)


class FxRate(Base):
    __tablename__ = "fx_rate"
    __table_args__ = (
        _ck("currency_fmt", _ccy("currency")),
        _ck("per_eur_pos", _pos("per_eur")),
        _ck("source_enum", _in("source", FxSource)),
    )

    currency: Mapped[str] = mapped_column(Text, primary_key=True)
    on_date: Mapped[date] = mapped_column(Date, primary_key=True)
    per_eur: Mapped[Decimal] = mapped_column(RATE, nullable=False)
    source: Mapped[FxSource] = mapped_column(EnumText(FxSource), nullable=False)


# --------------------------------------------------------------------------- movements


class Movement(Base):
    __tablename__ = "movement"
    __table_args__ = (
        _ck("type_enum", _in("type", MovementType)),
        _ck("price_pos", f"price IS NULL OR {_pos('price')}"),
        _ck("currency_fmt", _ccy("currency")),
        _ck("fee_nonneg", f"fee IS NULL OR {_nonneg('fee')}"),
        _ck("tax_nonneg", f"tax IS NULL OR {_nonneg('tax')}"),
        _ck("cost_override_nonneg", f"cost_override IS NULL OR {_nonneg('cost_override')}"),
        _ck("description_len", "description IS NULL OR length(description) <= 500"),
        _ck("counterparty_len", "counterparty IS NULL OR length(counterparty) <= 120"),
        _ck("external_id_len", "external_id IS NULL OR length(external_id) <= 100"),
        _ck("dedupe_key_fmt", "dedupe_key IS NULL OR (" + _hex64("dedupe_key") + ")"),
        _ck("origin_enum", _in("origin", MovementOrigin)),
        _ck("seq_nonneg", "seq >= 0"),
        # Splits (SPEC 4.3, migration 0003): the ratio is set exactly on splits, in range and
        # different from 1:1; a split carries no units, price, cash or pairing.
        _ck(
            "split_ratio_set",
            "(type = 'split') = (split_from IS NOT NULL AND split_to IS NOT NULL)",
        ),
        _ck("split_from_range", _split_term("split_from")),
        _ck("split_to_range", _split_term("split_to")),
        _ck("split_not_one", "split_from IS NULL OR split_to IS NULL OR split_from <> split_to"),
        _ck(
            "split_shape",
            "type <> 'split' OR (instrument_id IS NOT NULL AND units IS NULL AND price IS NULL"
            " AND CAST(amount AS REAL) = 0"
            " AND (amount_base IS NULL OR CAST(amount_base AS REAL) = 0)"
            " AND fee IS NULL AND tax IS NULL AND cost_override IS NULL"
            " AND cash_account_id IS NULL AND transfer_peer_id IS NULL)",
        ),
        # Reconciliation provenance (migration 0004): the kind marks the movements the
        # reconciliation service writes; the snapshot that originated them cannot be deleted.
        _ck(
            "reconciliation_kind_enum",
            "reconciliation_kind IS NULL OR reconciliation_kind IN ('adjust', 'opening')",
        ),
        _ck(
            "reconciliation_origin",
            "(reconciliation_kind IS NULL AND reconciliation_snapshot_id IS NULL)"
            " OR origin = 'reconciliation'",
        ),
        _ck("cost_estimated_bool", _bool("cost_estimated")),
        _ck("cost_estimated_kind", "cost_estimated = 0 OR reconciliation_kind IS NOT NULL"),
        # Categories (migration 0005). Only categorizable movements carry one: application rule.
        _ck(
            "category_source_enum",
            "category_source IS NULL OR " + _in("category_source", CategorySource),
        ),
        _ck("category_source_set", "category_id IS NULL OR category_source IS NOT NULL"),
        _ck("category_rule_source", "category_rule_id IS NULL OR category_source = 'rule'"),
        UniqueConstraint("transfer_peer_id"),
        Index("ix_movement_category_date", "category_id", "trade_date"),
        Index("ix_movement_account_date", "account_id", "trade_date", "seq"),
        Index("ix_movement_instrument_date", "instrument_id", "trade_date"),
        Index("ix_movement_batch", "import_batch_id"),
        Index("ix_movement_recon_snapshot", "reconciliation_snapshot_id"),
        # One opening position per account (defence in depth for the service check).
        Index(
            "ux_movement_opening",
            "account_id",
            text("ifnull(instrument_id, 0)"),
            "currency",
            unique=True,
            sqlite_where=text("reconciliation_kind = 'opening'"),
        ),
        Index(
            "ux_movement_dedupe",
            "account_id",
            "dedupe_key",
            unique=True,
            sqlite_where=text("dedupe_key IS NOT NULL"),
        ),
        _ID_AUTOINC,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(_fk("account.id"), nullable=False)
    instrument_id: Mapped[int | None] = mapped_column(_fk("instrument.id"))
    type: Mapped[MovementType] = mapped_column(EnumText(MovementType), nullable=False)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False)
    value_date: Mapped[date | None] = mapped_column(Date)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    units: Mapped[Decimal | None] = mapped_column(UNITS)
    price: Mapped[Decimal | None] = mapped_column(PRICE)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    amount_base: Mapped[Decimal | None] = mapped_column(MONEY)
    cash_account_id: Mapped[int | None] = mapped_column(_fk("account.id"))
    fee: Mapped[Decimal | None] = mapped_column(MONEY)
    tax: Mapped[Decimal | None] = mapped_column(MONEY)
    cost_override: Mapped[Decimal | None] = mapped_column(MONEY)
    # Migration 0011, block T (SPEC 6.8.2): the value the file declares for a securities
    # transfer. Which types may carry it is an application rule.
    transfer_value: Mapped[Decimal | None] = mapped_column(
        MONEY,
        CheckConstraint(
            "transfer_value IS NULL OR CAST(transfer_value AS REAL) > 0",
            name="transfer_value_pos",
        ),
    )
    description: Mapped[str | None] = mapped_column(Text)
    counterparty: Mapped[str | None] = mapped_column(Text)
    category_id: Mapped[int | None] = mapped_column(_fk("category.id", "SET NULL"))
    category_source: Mapped[CategorySource | None] = mapped_column(EnumText(CategorySource))
    category_rule_id: Mapped[int | None] = mapped_column(_fk("category_rule.id", "SET NULL"))
    # The manual category was accepted from a learned suggestion (migration 0019).
    category_suggested: Mapped[bool] = mapped_column(
        Boolean,
        CheckConstraint("category_suggested IN (0, 1)", name="category_suggested_bool"),
        nullable=False,
        default=False,
        server_default="0",
    )
    # Migration 0023: free text of the user, and whether they set it apart as extraordinary
    # (None: not decided; "no": they said it is not).
    note: Mapped[str | None] = mapped_column(
        Text, CheckConstraint("note IS NULL OR length(note) BETWEEN 1 AND 500", name="note_len")
    )
    extraordinary: Mapped[str | None] = mapped_column(
        Text,
        CheckConstraint(
            "extraordinary IS NULL OR extraordinary IN ('yes', 'no')", name="extraordinary_enum"
        ),
    )
    # Migration 0024: day 1 of the month it counts in for the budget, when the user chose one
    budget_month: Mapped[date | None] = mapped_column(
        Date,
        CheckConstraint(
            "budget_month IS NULL OR substr(budget_month, 9) = '01'", name="budget_month_day"
        ),
    )
    external_id: Mapped[str | None] = mapped_column(Text)
    dedupe_key: Mapped[str | None] = mapped_column(Text)
    transfer_peer_id: Mapped[int | None] = mapped_column(_fk("movement.id", "SET NULL"))
    # Migration 0010: the movement comes from a row the user inserted or changed (SPEC 6.7.6).
    edited_row: Mapped[bool] = mapped_column(
        Boolean,
        CheckConstraint(
            "edited_row IN (0, 1) AND (edited_row = 0 OR import_batch_id IS NOT NULL)",
            name="edited_row",
        ),
        nullable=False,
        default=False,
        server_default="0",
    )
    import_batch_id: Mapped[int | None] = mapped_column(_fk("import_batch.id"))
    origin: Mapped[MovementOrigin] = mapped_column(EnumText(MovementOrigin), nullable=False)
    split_from: Mapped[int | None] = mapped_column(Integer)
    split_to: Mapped[int | None] = mapped_column(Integer)
    reconciliation_kind: Mapped[str | None] = mapped_column(Text)
    reconciliation_snapshot_id: Mapped[int | None] = mapped_column(
        _fk("position_snapshot.id", "RESTRICT")
    )
    cost_estimated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )


class PositionSnapshot(Base):
    __tablename__ = "position_snapshot"
    __table_args__ = (
        _ck("complete_bool", _bool("complete")),
        Index(
            "ux_position_snapshot_batch",
            "account_id",
            "as_of",
            "import_batch_id",
            unique=True,
            sqlite_where=text("import_batch_id IS NOT NULL"),
        ),
        Index(
            "ux_position_snapshot_manual",
            "account_id",
            "as_of",
            unique=True,
            sqlite_where=text("import_batch_id IS NULL"),
        ),
        Index("ix_position_snapshot_account_asof", "account_id", "as_of"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(_fk("account.id"), nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    complete: Mapped[bool] = mapped_column(Boolean, nullable=False)
    import_batch_id: Mapped[int | None] = mapped_column(_fk("import_batch.id", "CASCADE"))
    reviewed_at: Mapped[str | None] = mapped_column(Text)


class DeclaredPosition(Base):
    __tablename__ = "declared_position"
    __table_args__ = (
        _ck("units_nonneg", f"units IS NULL OR {_nonneg('units')}"),
        _ck("currency_fmt", _ccy("currency")),
        _ck("units_or_value", "units IS NOT NULL OR value IS NOT NULL"),
        Index(
            "ux_declared_position_instrument",
            "snapshot_id",
            "instrument_id",
            unique=True,
            sqlite_where=text("instrument_id IS NOT NULL"),
        ),
        Index(
            "ux_declared_position_cash",
            "snapshot_id",
            "currency",
            unique=True,
            sqlite_where=text("instrument_id IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(_fk("position_snapshot.id", "CASCADE"), nullable=False)
    instrument_id: Mapped[int | None] = mapped_column(_fk("instrument.id"))
    units: Mapped[Decimal | None] = mapped_column(UNITS)
    price: Mapped[Decimal | None] = mapped_column(PRICE)
    price_date: Mapped[date | None] = mapped_column(Date)
    value: Mapped[Decimal | None] = mapped_column(MONEY)
    cost: Mapped[Decimal | None] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    # Caudal's own units, accepted all at once instead of typed from the bank's screen
    accepted_bulk: Mapped[bool] = mapped_column(
        Boolean,
        CheckConstraint("accepted_bulk IN (0, 1)", name="accepted_bulk_bool"),
        nullable=False,
        default=False,
        server_default="0",
    )


# `months` is exactly the ascending list of the distinct values 1-12 it names.
_MONTHS_CANONICAL = (
    "months IS NULL OR months = rtrim("
    + " || ".join(
        f"CASE WHEN instr(',' || months || ',', ',{n},') > 0 THEN '{n},' ELSE '' END"
        for n in range(1, 13)
    )
    + ", ',')"
)


class PlannedItem(TimestampMixin, Base):
    """A planned income or expense (SPEC 4.2; migration 0009). At most 500: service limit."""

    __tablename__ = "planned_item"
    __table_args__ = (
        _ck("direction_enum", _in("direction", PlannedDirection)),
        _ck("name_len", _len("name", 1, 80)),
        _ck("amount_pos", _pos("amount")),
        _ck("amount_kind_enum", _in("amount_kind", AmountKind)),
        _ck("amount_min_nonneg", "amount_min IS NULL OR " + _nonneg("amount_min")),
        _ck("amount_max_pos", "amount_max IS NULL OR " + _pos("amount_max")),
        _ck(
            "fixed_without_range",
            "amount_kind <> 'fixed' OR (amount_min IS NULL AND amount_max IS NULL)",
        ),
        _ck("currency_fmt", _ccy("currency")),
        _ck("recurrence_enum", _in("recurrence", Recurrence)),
        _ck("months_iff_recurrence", "(recurrence = 'months') = (months IS NOT NULL)"),
        _ck("months_len", "months IS NULL OR " + _len("months", 1, 26)),
        _ck(
            "months_fmt",
            _MONTHS_CANONICAL,
        ),
        _ck("until_after_first", "until IS NULL OR until >= first_due"),
        _ck(
            "counterparty_key_fmt",
            "counterparty_key IS NULL OR (" + _hex64("counterparty_key") + ")",
        ),
        _ck("origin_enum", _in("origin", PlannedOrigin)),
        _ck("active_bool", _bool("active")),
        Index("ix_planned_item_active", "active", "direction"),
        Index("ix_planned_item_category", "category_id"),
        Index(
            "ix_planned_item_cp",
            "counterparty_key",
            sqlite_where=text("counterparty_key IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    direction: Mapped[PlannedDirection] = mapped_column(EnumText(PlannedDirection), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)  # expected, in `currency`
    amount_kind: Mapped[AmountKind] = mapped_column(
        EnumText(AmountKind), nullable=False, default=AmountKind.FIXED, server_default="fixed"
    )
    amount_min: Mapped[Decimal | None] = mapped_column(MONEY)
    amount_max: Mapped[Decimal | None] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    # Same kind as `direction` and not archived when saved: application rule.
    category_id: Mapped[int | None] = mapped_column(_fk("category.id", "SET NULL"))
    account_id: Mapped[int | None] = mapped_column(_fk("account.id", "SET NULL"))
    holder_id: Mapped[int | None] = mapped_column(_fk("holder.id"))
    first_due: Mapped[date] = mapped_column(Date, nullable=False)
    recurrence: Mapped[Recurrence] = mapped_column(EnumText(Recurrence), nullable=False)
    months: Mapped[str | None] = mapped_column(Text)  # "6,12"
    until: Mapped[date | None] = mapped_column(Date)
    tracked_from: Mapped[date] = mapped_column(Date, nullable=False)
    counterparty_key: Mapped[str | None] = mapped_column(Text)  # HMAC, never the text
    origin: Mapped[PlannedOrigin] = mapped_column(
        EnumText(PlannedOrigin),
        nullable=False,
        default=PlannedOrigin.MANUAL,
        server_default="manual",
    )
    active: Mapped[bool] = mapped_column(Boolean, nullable=False)


class PlannedLink(Base):
    """Accepted or dismissed link of an occurrence with a movement (SPEC 4.2, 5.8.4)."""

    __tablename__ = "planned_link"
    __table_args__ = (
        _ck("status_enum", _in("status", PlannedLinkStatus)),
        Index(
            "ux_plink_movement",
            "movement_id",
            unique=True,
            sqlite_where=text("status = 'applied'"),
        ),
        Index(
            "ux_plink_occurrence",
            "item_id",
            "due_on",
            unique=True,
            sqlite_where=text("status = 'applied'"),
        ),
        Index(
            "ux_plink_dismissed",
            "item_id",
            "due_on",
            "movement_id",
            unique=True,
            sqlite_where=text("status = 'dismissed'"),
        ),
        Index("ix_plink_movement", "movement_id"),
        _ID_AUTOINC,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(_fk("planned_item.id", "CASCADE"), nullable=False)
    due_on: Mapped[date] = mapped_column(Date, nullable=False)
    movement_id: Mapped[int] = mapped_column(_fk("movement.id", "CASCADE"), nullable=False)
    status: Mapped[PlannedLinkStatus] = mapped_column(EnumText(PlannedLinkStatus), nullable=False)
    created_at: Mapped[str] = mapped_column(Text, default=utc_now_text, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)


class ForecastDismissal(Base):
    """A recurring proposal the administrator dismissed (SPEC 4.2, 5.8.3)."""

    __tablename__ = "forecast_dismissal"
    __table_args__ = (
        _ck("direction_enum", _in("direction", PlannedDirection)),
        _ck("group_kind_enum", _in("group_kind", GroupKind)),
        _ck("group_key_len", _len("group_key", 1, 64)),
        UniqueConstraint("direction", "group_kind", "group_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    direction: Mapped[PlannedDirection] = mapped_column(EnumText(PlannedDirection), nullable=False)
    group_kind: Mapped[GroupKind] = mapped_column(EnumText(GroupKind), nullable=False)
    group_key: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, default=utc_now_text, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)


# --------------------------------------------------------------------------- assets and loans
# Migration 0011 (SPEC 4.2, 5.13). Names may hold an address: never in logs, audit or MQTT.


def _pct_between(col: str, lo: int, hi: int) -> str:
    return f"CAST({col} AS REAL) >= {lo} AND CAST({col} AS REAL) <= {hi}"


class ValueSeries(Base):
    __tablename__ = "value_series"
    __table_args__ = (
        _ck("source_enum", _in("source", IndexSource)),
        _ck("code_len", _len("code", 1, 60)),
        _ck("name_len", _len("name", 1, 200)),
        _ck("frequency_enum", _in("frequency", IndexFrequency)),
        _ck("active_bool", _bool("active")),
        UniqueConstraint("source", "code"),
        Index("ix_value_series_source", "source", "active"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[IndexSource] = mapped_column(EnumText(IndexSource), nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    frequency: Mapped[IndexFrequency] = mapped_column(EnumText(IndexFrequency), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    confirmed_at: Mapped[str] = mapped_column(Text, default=utc_now_text, nullable=False)
    confirmed_by: Mapped[str] = mapped_column(Text, nullable=False)
    last_ok_on: Mapped[date | None] = mapped_column(Date)
    last_error: Mapped[str | None] = mapped_column(Text)


class ValueIndex(Base):
    __tablename__ = "value_index"
    __table_args__ = (
        _ck("day_first", "strftime('%d', on_date) = '01'"),
        _ck("value_pos", _pos("value")),
        _ck("origin_enum", _in("origin", IndexOrigin)),
        _ck("needs_review_bool", _bool("needs_review")),
    )

    series_id: Mapped[int] = mapped_column(_fk("value_series.id", "CASCADE"), primary_key=True)
    on_date: Mapped[date] = mapped_column(Date, primary_key=True)
    value: Mapped[Decimal] = mapped_column(INDEX_VALUE, nullable=False)
    origin: Mapped[IndexOrigin] = mapped_column(EnumText(IndexOrigin), nullable=False)
    needs_review: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    fetched_at: Mapped[str] = mapped_column(Text, default=utc_now_text, nullable=False)


class DepreciationTableRow(Base):
    """Reference data shipped with Caudal (`es_vehicle_age`); read only, not user data."""

    __tablename__ = "depreciation_table"
    __table_args__ = (
        _ck(
            "table_key_fmt",
            "length(table_key) BETWEEN 1 AND 40 AND table_key NOT GLOB '*[^a-z0-9_]*'",
        ),
        _ck("norm_len", "length(norm) <= 120"),
        _ck("year_range", "valid_from_year BETWEEN 1990 AND 2100"),
        _ck("min_years_range", "min_years BETWEEN 0 AND 50"),
        _ck("pct_range", f"{_pos('pct')} AND CAST(pct AS REAL) <= 100"),
        UniqueConstraint("table_key", "valid_from_year", "min_years"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    table_key: Mapped[str] = mapped_column(Text, nullable=False)
    norm: Mapped[str] = mapped_column(Text, nullable=False)
    valid_from_year: Mapped[int] = mapped_column(Integer, nullable=False)
    min_years: Mapped[int] = mapped_column(Integer, nullable=False)
    pct: Mapped[Decimal] = mapped_column(PCT, nullable=False)


class Asset(TimestampMixin, Base):
    __tablename__ = "asset"
    __table_args__ = (
        _ck("name_len", _len("name", 1, 80)),
        _ck("asset_class_enum", _in("asset_class", AssetClass)),
        _ck("subtype_enum", _in("subtype", AssetSubtype)),
        _ck("currency_fmt", _ccy("currency")),
        _ck("price_pos", f"acquisition_price IS NULL OR {_pos('acquisition_price')}"),
        _ck("model_enum", _in("model", ValuationModelKind)),
        _ck("series_iff_index", "(model = 'index') = (series_id IS NOT NULL)"),
        _ck("table_iff_age", "(model = 'age_table') = (table_key IS NOT NULL)"),
        _ck("use_start_only_age", "use_start_on IS NULL OR model = 'age_table'"),
        _ck(
            "reference_only_age",
            f"reference_price IS NULL OR (model = 'age_table' AND {_pos('reference_price')})",
        ),
        _ck("rate_iff_fixed", "(model = 'fixed_rate') = (annual_rate_pct IS NOT NULL)"),
        _ck("sold_after_acquired", "sold_on IS NULL OR sold_on >= acquired_on"),
        _ck(
            "sale_price_needs_sale",
            f"sale_price IS NULL OR (sold_on IS NOT NULL AND {_pos('sale_price')})",
        ),
        Index("ux_asset_name", text("lower(name)"), unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    asset_class: Mapped[AssetClass] = mapped_column(EnumText(AssetClass), nullable=False)
    subtype: Mapped[AssetSubtype] = mapped_column(EnumText(AssetSubtype), nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    acquired_on: Mapped[date] = mapped_column(Date, nullable=False)
    acquisition_price: Mapped[Decimal | None] = mapped_column(MONEY)
    model: Mapped[ValuationModelKind] = mapped_column(EnumText(ValuationModelKind), nullable=False)
    series_id: Mapped[int | None] = mapped_column(_fk("value_series.id"))
    table_key: Mapped[str | None] = mapped_column(Text)
    use_start_on: Mapped[date | None] = mapped_column(Date)
    reference_price: Mapped[Decimal | None] = mapped_column(MONEY)
    annual_rate_pct: Mapped[Decimal | None] = mapped_column(PCT)
    sold_on: Mapped[date | None] = mapped_column(Date)
    sale_price: Mapped[Decimal | None] = mapped_column(MONEY)
    archived_at: Mapped[str | None] = mapped_column(Text)


class AssetHolder(Base):
    __tablename__ = "asset_holder"
    __table_args__ = (
        _ck("share_range", f"{_pos('share_pct')} AND CAST(share_pct AS REAL) <= 100"),
    )

    asset_id: Mapped[int] = mapped_column(_fk("asset.id", "CASCADE"), primary_key=True)
    holder_id: Mapped[int] = mapped_column(_fk("holder.id"), primary_key=True)
    share_pct: Mapped[Decimal] = mapped_column(PCT, nullable=False)


class AssetValuation(Base):
    __tablename__ = "asset_valuation"
    __table_args__ = (
        _ck("value_pos", _pos("value")),
        _ck("origin_enum", _in("origin", ValuationOrigin)),
        UniqueConstraint("asset_id", "on_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int] = mapped_column(_fk("asset.id", "CASCADE"), nullable=False)
    on_date: Mapped[date] = mapped_column(Date, nullable=False)
    value: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    origin: Mapped[ValuationOrigin] = mapped_column(EnumText(ValuationOrigin), nullable=False)


class Loan(TimestampMixin, Base):
    __tablename__ = "loan"
    __table_args__ = (
        _ck("name_len", _len("name", 1, 80)),
        _ck("purpose_enum", _in("purpose", LoanPurpose)),
        _ck("currency_fmt", _ccy("currency")),
        _ck("principal_pos", _pos("principal")),
        _ck("n_payments_range", "n_payments BETWEEN 1 AND 600"),
        _ck("frequency_enum", _in("frequency", LoanFrequency)),
        _ck("system_enum", _in("system", LoanSystem)),
        _ck("day_count_enum", _in("day_count", LoanDayCount)),
        _ck("rate_type_enum", _in("rate_type", LoanRateType)),
        _ck("spread_iff_reviewed", "(rate_type <> 'fixed') = (spread_pct IS NOT NULL)"),
        _ck("fixed_months_iff_reviewed", "(rate_type <> 'fixed') = (fixed_months IS NOT NULL)"),
        _ck("review_months_iff_reviewed", "(rate_type <> 'fixed') = (review_months IS NOT NULL)"),
        _ck(
            "fixed_months_range",
            "fixed_months IS NULL OR (fixed_months >= 0"
            " AND (rate_type <> 'mixed' OR fixed_months > 0))",
        ),
        _ck("review_months_range", "review_months IS NULL OR review_months BETWEEN 1 AND 120"),
        _ck("floor_only_reviewed", "floor_pct IS NULL OR rate_type <> 'fixed'"),
        _ck("cap_only_reviewed", "cap_pct IS NULL OR rate_type <> 'fixed'"),
        _ck(
            "arm_caps_iff_arm",
            "(system = 'us_arm') = (arm_initial_cap_pct IS NOT NULL)"
            " AND (system = 'us_arm') = (arm_periodic_cap_pct IS NOT NULL)"
            " AND (system = 'us_arm') = (arm_lifetime_cap_pct IS NOT NULL)",
        ),
        _ck("opening_fee_nonneg", f"opening_fee IS NULL OR {_nonneg('opening_fee')}"),
        _ck(
            "review_notice_range",
            "review_notice_days IS NULL OR review_notice_days BETWEEN 1 AND 90",
        ),
        _ck("include_bool", _bool("include_in_forecast")),
        Index("ux_loan_name", text("lower(name)"), unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    purpose: Mapped[LoanPurpose] = mapped_column(EnumText(LoanPurpose), nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    principal: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    signed_on: Mapped[date] = mapped_column(Date, nullable=False)
    first_payment_on: Mapped[date] = mapped_column(Date, nullable=False)
    # every payment on the last day of its month (0.1.0.dev10, migration 0012)
    month_end: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    n_payments: Mapped[int] = mapped_column(Integer, nullable=False)
    frequency: Mapped[LoanFrequency] = mapped_column(EnumText(LoanFrequency), nullable=False)
    system: Mapped[LoanSystem] = mapped_column(EnumText(LoanSystem), nullable=False)
    day_count: Mapped[LoanDayCount] = mapped_column(
        EnumText(LoanDayCount),
        nullable=False,
        default=LoanDayCount.D30_360,
        server_default="30_360",
    )
    # 0.1.0.dev12: the day count of the interest-only installments; NULL = `day_count`
    grace_day_count: Mapped[LoanDayCount | None] = mapped_column(
        EnumText(LoanDayCount),
        CheckConstraint(  # inline, as migration 0014 adds it with the column
            f"grace_day_count IS NULL OR {_in('grace_day_count', LoanDayCount)}",
            name="ck_loan_grace_day_count_enum",
        ),
    )
    rate_type: Mapped[LoanRateType] = mapped_column(EnumText(LoanRateType), nullable=False)
    initial_rate_pct: Mapped[Decimal] = mapped_column(PCT, nullable=False)
    spread_pct: Mapped[Decimal | None] = mapped_column(PCT)
    fixed_months: Mapped[int | None] = mapped_column(Integer)
    review_months: Mapped[int | None] = mapped_column(Integer)
    floor_pct: Mapped[Decimal | None] = mapped_column(PCT)
    cap_pct: Mapped[Decimal | None] = mapped_column(PCT)
    arm_initial_cap_pct: Mapped[Decimal | None] = mapped_column(PCT)
    arm_periodic_cap_pct: Mapped[Decimal | None] = mapped_column(PCT)
    arm_lifetime_cap_pct: Mapped[Decimal | None] = mapped_column(PCT)
    charge_account_id: Mapped[int | None] = mapped_column(_fk("account.id"))
    # Always NULL since migration 0024, which moved it to `loan_cost`. The column stays: SQLite
    # would have to rebuild `loan`, and that deletes in cascade its events, rates and links.
    opening_fee: Mapped[Decimal | None] = mapped_column(MONEY)
    review_notice_days: Mapped[int | None] = mapped_column(Integer)
    include_in_forecast: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    archived_at: Mapped[str | None] = mapped_column(Text)


class LoanHolder(Base):
    __tablename__ = "loan_holder"
    __table_args__ = (
        _ck("share_range", f"{_pos('share_pct')} AND CAST(share_pct AS REAL) <= 100"),
    )

    loan_id: Mapped[int] = mapped_column(_fk("loan.id", "CASCADE"), primary_key=True)
    holder_id: Mapped[int] = mapped_column(_fk("holder.id"), primary_key=True)
    share_pct: Mapped[Decimal] = mapped_column(PCT, nullable=False)


class LoanAsset(Base):
    __tablename__ = "loan_asset"
    __table_args__ = (
        _ck(
            "share_range",
            f"share_pct IS NULL OR ({_pos('share_pct')} AND CAST(share_pct AS REAL) <= 100)",
        ),
        Index("ix_loan_asset_asset", "asset_id"),
    )

    loan_id: Mapped[int] = mapped_column(_fk("loan.id", "CASCADE"), primary_key=True)
    asset_id: Mapped[int] = mapped_column(_fk("asset.id"), primary_key=True)
    share_pct: Mapped[Decimal | None] = mapped_column(PCT)


class LoanRatePeriod(Base):
    __tablename__ = "loan_rate_period"
    __table_args__ = (
        _ck("kind_enum", _in("kind", LoanRateKind)),
        _ck("value_range", _pct_between("value_pct", -10, 100)),
        UniqueConstraint("loan_id", "effective_from"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    loan_id: Mapped[int] = mapped_column(_fk("loan.id", "CASCADE"), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    kind: Mapped[LoanRateKind] = mapped_column(EnumText(LoanRateKind), nullable=False)
    value_pct: Mapped[Decimal] = mapped_column(PCT, nullable=False)


def _interest_charge(context: Any) -> InterestCharge | None:
    kind = context.get_current_parameters().get("kind")
    return InterestCharge.NEXT_INSTALLMENT if kind == LoanEventKind.PREPAYMENT else None


class LoanEvent(Base):
    __tablename__ = "loan_event"
    __table_args__ = (
        _ck("kind_enum", _in("kind", LoanEventKind)),
        _ck(
            "amount_iff_prepayment",
            "(kind IN ('prepayment', 'disbursement')) = (amount IS NOT NULL)",
        ),
        _ck("amount_pos", f"amount IS NULL OR {_pos('amount')}"),
        _ck("fee_only_prepayment", "fee IS NULL OR kind = 'prepayment'"),
        _ck("fee_nonneg", f"fee IS NULL OR {_nonneg('fee')}"),
        _ck("mode_iff_prepayment", "(kind = 'prepayment') = (mode IS NOT NULL)"),
        _ck("mode_enum", f"mode IS NULL OR {_in('mode', PrepaymentMode)}"),
        _ck(
            "interest_charge_iff_prepayment",
            "(kind = 'prepayment') = (interest_charge IS NOT NULL)",
        ),
        _ck(
            "interest_charge_enum",
            f"interest_charge IS NULL OR {_in('interest_charge', InterestCharge)}",
        ),
        _ck("periods_iff_term_change", "(kind IN ('grace', 'novation')) = (periods IS NOT NULL)"),
        _ck(
            "periods_range",
            "periods IS NULL OR (periods >= 1 AND (kind <> 'grace' OR periods <= 120)"
            " AND periods <= 600)",
        ),
        UniqueConstraint("loan_id", "on_date", "kind"),
        _ID_AUTOINC,  # `loan_payment_link.seq` keeps the id: it is never used again
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    loan_id: Mapped[int] = mapped_column(_fk("loan.id", "CASCADE"), nullable=False)
    kind: Mapped[LoanEventKind] = mapped_column(EnumText(LoanEventKind), nullable=False)
    on_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(MONEY)
    fee: Mapped[Decimal | None] = mapped_column(MONEY)
    mode: Mapped[PrepaymentMode | None] = mapped_column(EnumText(PrepaymentMode))
    # when the interest up to a prepayment between two installments is charged
    interest_charge: Mapped[InterestCharge | None] = mapped_column(
        EnumText(InterestCharge), default=_interest_charge
    )
    periods: Mapped[int | None] = mapped_column(Integer)


class LoanPaymentLink(Base):
    __tablename__ = "loan_payment_link"
    __table_args__ = (
        _ck("kind_enum", _in("kind", LoanDueKind)),
        _ck("seq_nonneg", "seq >= 0"),
        _ck("status_enum", _in("status", LoanLinkStatus)),
        _ck(
            "split_iff_applied",
            "(status = 'applied') = (principal IS NOT NULL)"
            " AND (status = 'applied') = (interest IS NOT NULL)"
            " AND (status = 'applied') = (fee IS NOT NULL)",
        ),
        _ck("principal_nonneg", f"principal IS NULL OR {_nonneg('principal')}"),
        _ck("interest_nonneg", f"interest IS NULL OR {_nonneg('interest')}"),
        _ck("fee_nonneg", f"fee IS NULL OR {_nonneg('fee')}"),
        Index(
            "ux_llink_movement",
            "movement_id",
            unique=True,
            sqlite_where=text("status = 'applied'"),
        ),
        Index(
            "ux_llink_due",
            "loan_id",
            "kind",
            "seq",
            unique=True,
            sqlite_where=text("status = 'applied' AND kind = 'installment'"),
        ),
        Index(
            "ux_llink_dismissed",
            "loan_id",
            "kind",
            "seq",
            "movement_id",
            unique=True,
            sqlite_where=text("status = 'dismissed'"),
        ),
        Index("ix_llink_movement", "movement_id"),
        _ID_AUTOINC,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    loan_id: Mapped[int] = mapped_column(_fk("loan.id", "CASCADE"), nullable=False)
    kind: Mapped[LoanDueKind] = mapped_column(EnumText(LoanDueKind), nullable=False)
    # the number of the installment, or the id of the event (0: the initial disbursement)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    due_on: Mapped[date] = mapped_column(Date, nullable=False)
    movement_id: Mapped[int] = mapped_column(_fk("movement.id", "CASCADE"), nullable=False)
    status: Mapped[LoanLinkStatus] = mapped_column(EnumText(LoanLinkStatus), nullable=False)
    principal: Mapped[Decimal | None] = mapped_column(MONEY)
    interest: Mapped[Decimal | None] = mapped_column(MONEY)
    fee: Mapped[Decimal | None] = mapped_column(MONEY)
    created_at: Mapped[str] = mapped_column(Text, default=utc_now_text, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)


class LoanCost(Base):
    """A fee or an expense of a loan (SPEC 16.3.13). `detail` is text of the user: never in logs,
    audit or MQTT."""

    __tablename__ = "loan_cost"
    __table_args__ = (
        _ck("kind_enum", _in("kind", LoanCostKind)),
        _ck("detail_len", "detail IS NULL OR " + _len("detail", 1, 120)),
        _ck("detail_in_other", "kind <> 'other' OR detail IS NOT NULL"),
        _ck("amount_pos", _pos("amount")),
        _ck("paid_enum", _in("paid", LoanCostPaid)),
        _ck("disbursement_only_withheld", "disbursement_id IS NULL OR paid = 'withheld'"),
        Index("ix_loan_cost_loan", "loan_id"),
        Index("ix_loan_cost_disbursement", "disbursement_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    loan_id: Mapped[int] = mapped_column(_fk("loan.id", "CASCADE"), nullable=False)
    kind: Mapped[LoanCostKind] = mapped_column(EnumText(LoanCostKind), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text)
    on_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    paid: Mapped[LoanCostPaid] = mapped_column(
        EnumText(LoanCostPaid),
        nullable=False,
        default=LoanCostPaid.CHARGED,
        server_default="charged",
    )
    # NULL when withheld: the initial disbursement. NO ACTION, not RESTRICT: deleting the loan
    # deletes both, in any order.
    disbursement_id: Mapped[int | None] = mapped_column(_fk("loan_event.id", "NO ACTION"))


class LoanCostMovement(Base):
    """A movement that paid (or gave back) part of a cost: only a relation, no figure changes."""

    __tablename__ = "loan_cost_movement"
    __table_args__ = (Index("ix_loan_cost_movement_cost", "cost_id"),)

    movement_id: Mapped[int] = mapped_column(_fk("movement.id", "CASCADE"), primary_key=True)
    cost_id: Mapped[int] = mapped_column(_fk("loan_cost.id", "CASCADE"), nullable=False)


# --------------------------------------------------------------------------- advances and budget
# Migration 0024 (SPEC 16.3). Names and entities of the advances: never in logs, audit or MQTT.


def _day_one(col: str) -> str:
    return f"substr({col}, 9) = '01'"


class Advance(Base):
    """Money of someone else that goes through the accounts of the user."""

    __tablename__ = "advance"
    __table_args__ = (
        _ck("name_len", _len("name", 1, 120)),
        _ck("entity_len", "entity IS NULL OR " + _len("entity", 1, 120)),
        _ck("currency_fmt", _ccy("currency")),
        _ck("state_enum", _in("state", AdvanceState)),
        _ck("closed_on_iff_closed", "(state = 'closed') = (closed_on IS NOT NULL)"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    entity: Mapped[str | None] = mapped_column(Text)
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[AdvanceState] = mapped_column(
        EnumText(AdvanceState), nullable=False, default=AdvanceState.OPEN, server_default="open"
    )
    closed_on: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_text)


class AdvanceItem(Base):
    """A whole movement of an advance. What is the user's own, without sign: what they typed and
    what closing the advance added."""

    __tablename__ = "advance_item"
    __table_args__ = (
        _ck("own_nonneg", _nonneg("own_amount")),
        _ck("closing_nonneg", _nonneg("closing_amount")),
        Index("ix_advance_item_advance", "advance_id"),
    )

    movement_id: Mapped[int] = mapped_column(_fk("movement.id", "CASCADE"), primary_key=True)
    advance_id: Mapped[int] = mapped_column(_fk("advance.id", "CASCADE"), nullable=False)
    own_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal(0))
    closing_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal(0))


class BudgetLine(Base):
    """What the user accepted for a category from a month on, in the base currency. A change is
    another row: the past is not rewritten."""

    __tablename__ = "budget_line"
    __table_args__ = (
        _ck("direction_enum", _in("direction", PlannedDirection)),
        _ck("kind_enum", _in("kind", BudgetLineKind)),
        # `usual` without a category: what is not classified
        _ck("contingency_without_category", "kind <> 'contingency' OR category_id IS NULL"),
        _ck("limit_with_category", "kind <> 'limit' OR category_id IS NOT NULL"),
        _ck("amount_nonneg", _nonneg("amount")),
        _ck("origin_enum", _in("origin", BudgetOrigin)),
        _ck("valid_from_day", _day_one("valid_from")),
        Index(
            "ux_budget_line",
            text("coalesce(category_id, 0)"),
            "direction",
            "kind",
            "valid_from",
            unique=True,
        ),
        Index("ix_budget_line_category", "category_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category_id: Mapped[int | None] = mapped_column(_fk("category.id", "CASCADE"))
    direction: Mapped[PlannedDirection] = mapped_column(EnumText(PlannedDirection), nullable=False)
    kind: Mapped[BudgetLineKind] = mapped_column(EnumText(BudgetLineKind), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    origin: Mapped[BudgetOrigin] = mapped_column(EnumText(BudgetOrigin), nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_text)


class BudgetOneOff(Base):
    """Something that is only of one month and nobody can foresee: a trip. In the base currency."""

    __tablename__ = "budget_one_off"
    __table_args__ = (
        _ck("name_len", _len("name", 1, 60)),
        _ck("amount_nonneg", _nonneg("amount")),
        _ck("month_day", _day_one("month")),
        Index("ix_budget_one_off_month", "month"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    month: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_text)


class BudgetOneOffMovement(Base):
    """A movement of a one-off item: in the budget, and only there, it leaves its category."""

    __tablename__ = "budget_one_off_movement"
    __table_args__ = (Index("ix_budget_one_off_movement_one_off", "one_off_id"),)

    movement_id: Mapped[int] = mapped_column(
        _fk("movement.id", "CASCADE"), primary_key=True, autoincrement=False
    )
    one_off_id: Mapped[int] = mapped_column(_fk("budget_one_off.id", "CASCADE"), nullable=False)


class BudgetSpecial(Base):
    """A month of the year that costs (or brings) more, of a category or of a payer."""

    __tablename__ = "budget_special"
    __table_args__ = (
        _ck("category_or_group", "(category_id IS NULL) <> (group_key IS NULL)"),
        _ck("group_key_fmt", "group_key IS NULL OR (" + _hex64("group_key") + ")"),
        _ck("direction_enum", _in("direction", PlannedDirection)),
        _ck(
            "month_range",
            "typeof(month_of_year) = 'integer' AND month_of_year BETWEEN 1 AND 12",
        ),
        _ck("amount_nonneg", _nonneg("amount")),
        _ck("state_enum", _in("state", BudgetSpecialState)),
        _ck("valid_from_day", _day_one("valid_from")),
        Index(
            "ux_budget_special",
            text("coalesce(category_id, 0)"),
            text("coalesce(group_key, '')"),
            "direction",
            "month_of_year",
            "valid_from",
            unique=True,
        ),
        Index("ix_budget_special_category", "category_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category_id: Mapped[int | None] = mapped_column(_fk("category.id", "CASCADE"))
    group_key: Mapped[str | None] = mapped_column(Text)  # HMAC, never the text
    direction: Mapped[PlannedDirection] = mapped_column(EnumText(PlannedDirection), nullable=False)
    month_of_year: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    state: Mapped[BudgetSpecialState] = mapped_column(EnumText(BudgetSpecialState), nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_text)


class BudgetMonth(Base):
    """A finished month whose plan is kept as it was."""

    __tablename__ = "budget_month"
    __table_args__ = (
        _ck("month_day", _day_one("month")),
        _ck("provisional_bool", _bool("provisional")),
    )

    month: Mapped[date] = mapped_column(Date, primary_key=True)
    provisional: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_text)


class BudgetMonthLine(Base):
    """The plan of a finished month, by category, in the base currency."""

    __tablename__ = "budget_month_line"
    __table_args__ = (
        _ck("kind_enum", _in("kind", BudgetMonthLineKind)),
        _ck("category_only_in_category", "kind = 'category' OR category_id IS NULL"),
        _ck("direction_enum", _in("direction", PlannedDirection)),
        Index(
            "ux_budget_month_line",
            "month",
            "kind",
            text("coalesce(category_id, 0)"),
            "direction",
            unique=True,
        ),
        Index("ix_budget_month_line_category", "category_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    month: Mapped[date] = mapped_column(_fk("budget_month.month", "CASCADE"), nullable=False)
    kind: Mapped[BudgetMonthLineKind] = mapped_column(EnumText(BudgetMonthLineKind), nullable=False)
    category_id: Mapped[int | None] = mapped_column(_fk("category.id", "CASCADE"))
    direction: Mapped[PlannedDirection] = mapped_column(EnumText(PlannedDirection), nullable=False)
    receipts: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    usual: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    special: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)


class RecurringAnswer(Base):
    """What the user said about something that repeats, and its price that day."""

    __tablename__ = "recurring_answer"
    __table_args__ = (
        _ck("direction_enum", _in("direction", PlannedDirection)),
        _ck("group_kind_enum", _in("group_kind", RecurringGroupKind)),
        _ck("group_key_fmt", _hex64("group_key")),
        _ck("currency_fmt", _ccy("currency")),
        _ck("answer_enum", _in("answer", RecurringReply)),
        _ck("amount_nonneg", _nonneg("amount")),
        UniqueConstraint("direction", "group_kind", "group_key", "currency"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    direction: Mapped[PlannedDirection] = mapped_column(EnumText(PlannedDirection), nullable=False)
    group_kind: Mapped[RecurringGroupKind] = mapped_column(
        EnumText(RecurringGroupKind), nullable=False
    )
    group_key: Mapped[str] = mapped_column(Text, nullable=False)  # HMAC, never the text
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[RecurringReply] = mapped_column(EnumText(RecurringReply), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    answered_on: Mapped[date] = mapped_column(Date, nullable=False)


class ObservationDismissal(Base):
    """An observation not to be shown again unless its figure gets worse."""

    __tablename__ = "observation_dismissal"
    __table_args__ = (
        _ck("kind_enum", _in("kind", ObservationKind)),
        # an id or an HMAC, never a text of a movement
        _ck("subject_fmt", _len("subject", 1, 64) + " AND subject NOT GLOB '*[^0-9a-f]*'"),
        _ck("amount_nonneg", _nonneg("amount")),
        UniqueConstraint("kind", "subject"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[ObservationKind] = mapped_column(EnumText(ObservationKind), nullable=False)
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_text)


class AccountUpToDate(Base):
    """The user said an account has nothing newer to load up to this day."""

    __tablename__ = "account_up_to_date"

    account_id: Mapped[int] = mapped_column(_fk("account.id", "CASCADE"), primary_key=True)
    on_date: Mapped[date] = mapped_column(Date, nullable=False)


# --------------------------------------------------------------------------- portfolios
# Migration 0025 (SPEC 16.4). Names of portfolios and references: never in logs, audit or MQTT.


class Reference(TimestampMixin, Base):
    """Something simpler to compare a portfolio with: a mix of instruments or a yearly rate."""

    __tablename__ = "reference"
    __table_args__ = (
        _ck("name_len", _len("name", 1, 80)),
        _ck("kind_enum", _in("kind", ReferenceKind)),
        _ck("rate_iff_fixed", "(kind = 'fixed') = (annual_rate_pct IS NOT NULL)"),
        _ck(
            "rate_range",
            "annual_rate_pct IS NULL OR CAST(annual_rate_pct AS REAL) BETWEEN -20 AND 100",
        ),
        UniqueConstraint("name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[ReferenceKind] = mapped_column(EnumText(ReferenceKind), nullable=False)
    annual_rate_pct: Mapped[Decimal | None] = mapped_column(PCT)


class ReferencePart(Base):
    """An instrument of a mix. The weights of a mix add up to 100 (the service checks it)."""

    __tablename__ = "reference_part"
    __table_args__ = (
        _ck("weight_range", f"{_pos('weight_pct')} AND CAST(weight_pct AS REAL) <= 100"),
        Index("ix_reference_part_instrument", "instrument_id"),
    )

    reference_id: Mapped[int] = mapped_column(_fk("reference.id", "CASCADE"), primary_key=True)
    instrument_id: Mapped[int] = mapped_column(_fk("instrument.id"), primary_key=True)
    weight_pct: Mapped[Decimal] = mapped_column(PCT, nullable=False)


class Portfolio(TimestampMixin, Base):
    """Positions of one or more accounts that are looked at, and balanced, together."""

    __tablename__ = "portfolio"
    __table_args__ = (
        _ck("name_len", _len("name", 1, 80)),
        _ck("band_points_range", _pct_between("band_points", 0, 100)),
        _ck("band_ratio_range", _pct_between("band_ratio", 0, 1)),
        _ck("max_sale_cost_nonneg", _nonneg("max_sale_cost")),
        _ck("price_buffer_range", _pct_between("price_buffer_pct", 0, 20)),
        UniqueConstraint("name"),
        Index("ix_portfolio_reference", "reference_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # Nothing is proposed within the smaller of these points and this part of the target
    band_points: Mapped[Decimal] = mapped_column(
        PCT, nullable=False, default=Decimal(5), server_default="5.0000"
    )
    band_ratio: Mapped[Decimal] = mapped_column(
        PCT, nullable=False, default=Decimal("0.25"), server_default="0.2500"
    )
    # Tax and fees, in the base currency, above which a sale is not proposed
    max_sale_cost: Mapped[Decimal] = mapped_column(
        MONEY, nullable=False, default=Decimal(0), server_default="0.0000"
    )
    # Added to the last price of what is bought in whole units
    price_buffer_pct: Mapped[Decimal] = mapped_column(
        PCT, nullable=False, default=Decimal(0), server_default="0.0000"
    )
    reference_id: Mapped[int | None] = mapped_column(_fk("reference.id", "SET NULL"))
    archived_at: Mapped[str | None] = mapped_column(Text)


class PortfolioPosition(Base):
    """A position is in one portfolio at most: the key is the account and the instrument."""

    __tablename__ = "portfolio_position"
    __table_args__ = (
        Index("ix_portfolio_position_portfolio", "portfolio_id"),
        Index("ix_portfolio_position_instrument", "instrument_id"),
    )

    account_id: Mapped[int] = mapped_column(_fk("account.id", "CASCADE"), primary_key=True)
    instrument_id: Mapped[int] = mapped_column(_fk("instrument.id", "CASCADE"), primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(_fk("portfolio.id", "CASCADE"), nullable=False)


class PortfolioTarget(Base):
    """What the user wants of an instrument in a portfolio, held or not. The targets are all
    NULL or add up to 100 (the service checks it)."""

    __tablename__ = "portfolio_target"
    __table_args__ = (
        _ck("target_range", "target_pct IS NULL OR " + _pct_between("target_pct", 0, 100)),
        _ck("min_buy_nonneg", _nonneg("min_buy")),
        _ck("fractional_bool", _bool("fractional")),
        _ck("tax_free_switch_bool", "tax_free_switch IS NULL OR " + _bool("tax_free_switch")),
        Index("ix_portfolio_target_instrument", "instrument_id"),
        Index("ix_portfolio_target_account", "buy_account_id"),
    )

    portfolio_id: Mapped[int] = mapped_column(_fk("portfolio.id", "CASCADE"), primary_key=True)
    instrument_id: Mapped[int] = mapped_column(_fk("instrument.id"), primary_key=True)
    target_pct: Mapped[Decimal | None] = mapped_column(PCT)
    min_buy: Mapped[Decimal] = mapped_column(
        MONEY, nullable=False, default=Decimal(0), server_default="0.0000"
    )
    # The broker sells parts of a unit. Funds always do.
    fractional: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    # Switched without being taxed then; NULL: what the country and the kind say
    tax_free_switch: Mapped[bool | None] = mapped_column(Boolean)
    buy_account_id: Mapped[int | None] = mapped_column(_fk("account.id", "SET NULL"))


class AccountBrokerFee(Base):
    """What an order costs in a securities account, in its currency: the fixed part plus the
    percentage, and never less than the minimum. Typed by the user."""

    __tablename__ = "account_broker_fee"
    __table_args__ = (
        _ck("fixed_nonneg", _nonneg("fixed")),
        _ck("pct_range", _pct_between("pct", 0, 100)),
        _ck("minimum_nonneg", _nonneg("minimum")),
    )

    account_id: Mapped[int] = mapped_column(_fk("account.id", "CASCADE"), primary_key=True)
    fixed: Mapped[Decimal] = mapped_column(
        MONEY, nullable=False, default=Decimal(0), server_default="0.0000"
    )
    pct: Mapped[Decimal] = mapped_column(
        PCT, nullable=False, default=Decimal(0), server_default="0.0000"
    )
    minimum: Mapped[Decimal] = mapped_column(
        MONEY, nullable=False, default=Decimal(0), server_default="0.0000"
    )


# --------------------------------------------------------------------------- categories


class Category(Base):
    __tablename__ = "category"
    __table_args__ = (
        _ck("kind_enum", _in("kind", CategoryKindEnum)),
        _ck(
            "system_key_fmt",
            "system_key IS NULL OR (length(system_key) BETWEEN 1 AND 40"
            " AND system_key NOT GLOB '*[^a-z0-9_.]*')",
        ),
        _ck("name_len", "name IS NULL OR length(name) BETWEEN 1 AND 60"),
        _ck("name_or_key", "name IS NOT NULL OR system_key IS NOT NULL"),
        _ck("parent_not_self", "parent_id IS NULL OR parent_id <> id"),
        UniqueConstraint("system_key"),
        # One own name per parent (the seeded names come from the translation catalog).
        Index(
            "ux_category_name",
            text("coalesce(parent_id, 0)"),
            text("lower(name)"),
            unique=True,
            sqlite_where=text("name IS NOT NULL"),
        ),
        Index("ix_category_parent", "parent_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Two levels at most and the same kind as the parent: application rule.
    parent_id: Mapped[int | None] = mapped_column(_fk("category.id"))
    kind: Mapped[CategoryKindEnum] = mapped_column(EnumText(CategoryKindEnum), nullable=False)
    system_key: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    archived_at: Mapped[str | None] = mapped_column(Text)


class CounterpartyGroup(Base):
    """Texts of movements that are the same counterparty for the user (SPEC 16.2)."""

    __tablename__ = "counterparty_group"
    __table_args__ = (
        _ck("name_len", _len("name", 1, 120)),
        _ck("parent_not_self", "parent_id IS NULL OR parent_id <> id"),
        Index("ix_counterparty_group_parent", "parent_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_text)
    # the group it was joined into, which counts instead of this one until it is undone
    parent_id: Mapped[int | None] = mapped_column(_fk("counterparty_group.id", "SET NULL"))


class CounterpartyGroupKey(Base):
    """A text of a group, by its `text_key`: the text itself is not kept."""

    __tablename__ = "counterparty_group_key"
    __table_args__ = (
        _ck("text_key_fmt", _hex64("text_key")),
        Index("ix_counterparty_group_key_group", "group_id"),
    )

    text_key: Mapped[str] = mapped_column(Text, primary_key=True)
    group_id: Mapped[int] = mapped_column(_fk("counterparty_group.id", "CASCADE"), nullable=False)


class CounterpartyDismissal(Base):
    """Two texts the user said are not the same counterparty: not proposed again."""

    __tablename__ = "counterparty_dismissal"
    __table_args__ = (
        _ck("key_a_fmt", _hex64("key_a")),
        _ck("key_b_fmt", _hex64("key_b")),
        _ck("ordered", "key_a < key_b"),
    )

    key_a: Mapped[str] = mapped_column(Text, primary_key=True)
    key_b: Mapped[str] = mapped_column(Text, primary_key=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_text)


class CategoryRule(Base):
    """Literal categorization rule (SPEC 4.2). At most 500 per installation: service limit."""

    __tablename__ = "category_rule"
    __table_args__ = (
        _ck("priority_range", "typeof(priority) = 'integer' AND priority BETWEEN 1 AND 100000"),
        _ck("field_enum", _in("field", RuleField)),
        _ck("op_enum", _in("op", RuleOp)),
        _ck("value_len", _len("value", 1, 100)),
        _ck("sign_enum", _in("sign", RuleSign)),
        _ck("active_bool", _bool("active")),
        Index("ix_category_rule_order", "active", "priority", "id"),
        Index("ix_category_rule_category", "category_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False)
    field: Mapped[RuleField] = mapped_column(EnumText(RuleField), nullable=False)
    op: Mapped[RuleOp] = mapped_column(EnumText(RuleOp), nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    sign: Mapped[RuleSign] = mapped_column(
        EnumText(RuleSign), nullable=False, default=RuleSign.ANY, server_default="any"
    )
    account_id: Mapped[int | None] = mapped_column(_fk("account.id", "CASCADE"))
    category_id: Mapped[int] = mapped_column(_fk("category.id"), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class MovementMatch(Base):
    """Accepted or dismissed internal transfer / investment charge (SPEC 4.2, 6.6; migration 0008).

    `original` is JSON validated with `MatchOriginal` (8 KiB at most); the application rules that
    SQL cannot express (one applied row per movement, paired legs) live in `MatchService`.
    """

    __tablename__ = "movement_match"
    __table_args__ = (
        _ck("kind_enum", _in("kind", MatchKind)),
        _ck("status_enum", _in("status", MatchStatus)),
        _ck("action_enum", "action IS NULL OR " + _in("action", MatchAction)),
        _ck(
            "action_iff_applied_charge",
            "(action IS NOT NULL) = (kind = 'charge' AND status = 'applied')",
        ),
        # Block T (SPEC 6.8.10): what only a security_transfer carries.
        _ck(
            "shape_enum",
            "shape IS NULL OR shape IN ('one_to_many', 'many_to_one')",
        ),
        _ck(
            "quality_enum",
            "quality IS NULL OR quality IN ('exact', 'near', 'estimated', 'cross', 'manual')",
        ),
        _ck("compare_currency_fmt", f"compare_currency IS NULL OR ({_ccy('compare_currency')})"),
        _ck("legs_key_fmt", "legs_key IS NULL OR (" + _hex64("legs_key") + ")"),
        _ck(
            "group_fields",
            "(kind = 'security_transfer') = (shape IS NOT NULL)"
            " AND (kind = 'security_transfer') = (quality IS NOT NULL)"
            " AND (kind = 'security_transfer') = (legs_key IS NOT NULL)",
        ),
        _ck(
            "group_no_second",
            "kind <> 'security_transfer' OR (second_id IS NULL AND action IS NULL)",
        ),
        _ck(
            "group_applied_values",
            "NOT (kind = 'security_transfer' AND status = 'applied') OR"
            " (compare_currency IS NOT NULL AND residual IS NOT NULL AND original IS NOT NULL)",
        ),
        _ck(
            "second_id_rules",
            "(kind <> 'transfer' OR second_id IS NOT NULL)"
            " AND (NOT (kind = 'charge' AND status = 'dismissed') OR second_id IS NOT NULL)"
            " AND (NOT (kind = 'charge' AND status = 'applied') OR second_id IS NULL)",
        ),
        _ck(
            "original_iff_applied",
            "(original IS NOT NULL) = (status = 'applied')"
            " AND (original IS NULL OR (json_valid(original) AND length(original) <= 8192))",
        ),
        _ck(
            "absorbed_dedupe_key_fmt",
            "absorbed_dedupe_key IS NULL OR (" + _hex64("absorbed_dedupe_key") + ")",
        ),
        Index(
            "ux_match_dismissed",
            "kind",
            "first_id",
            "second_id",
            unique=True,
            sqlite_where=text("status = 'dismissed'"),
        ),
        Index(
            "ux_match_charge_applied",
            "first_id",
            unique=True,
            sqlite_where=text("kind = 'charge' AND status = 'applied'"),
        ),
        Index(
            "ux_match_group_applied",
            "first_id",
            unique=True,
            sqlite_where=text("kind = 'security_transfer' AND status = 'applied'"),
        ),
        Index(
            "ux_match_group_dismissed",
            "first_id",
            "legs_key",
            unique=True,
            sqlite_where=text("kind = 'security_transfer' AND status = 'dismissed'"),
        ),
        Index("ix_match_second", "second_id"),
        Index("ix_match_batch", "import_batch_id"),
        Index("ix_match_absorbed_batch", "absorbed_batch_id"),
        Index(
            "ix_match_tombstone",
            "absorbed_account_id",
            "absorbed_dedupe_key",
            sqlite_where=text("absorbed_dedupe_key IS NOT NULL"),
        ),
        _ID_AUTOINC,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[MatchKind] = mapped_column(EnumText(MatchKind), nullable=False)
    status: Mapped[MatchStatus] = mapped_column(EnumText(MatchStatus), nullable=False)
    action: Mapped[MatchAction | None] = mapped_column(EnumText(MatchAction))
    first_id: Mapped[int] = mapped_column(_fk("movement.id", "CASCADE"), nullable=False)
    second_id: Mapped[int | None] = mapped_column(_fk("movement.id", "CASCADE"))
    original: Mapped[str | None] = mapped_column(Text)
    absorbed_account_id: Mapped[int | None] = mapped_column(_fk("account.id", "CASCADE"))
    absorbed_dedupe_key: Mapped[str | None] = mapped_column(Text)
    absorbed_batch_id: Mapped[int | None] = mapped_column(_fk("import_batch.id"))
    import_batch_id: Mapped[int | None] = mapped_column(_fk("import_batch.id"))
    created_at: Mapped[str] = mapped_column(Text, nullable=False, default=utc_now_text)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    # Block T (migration 0011); only for kind security_transfer, where first_id is the single leg.
    shape: Mapped[str | None] = mapped_column(Text)
    quality: Mapped[str | None] = mapped_column(Text)
    compare_currency: Mapped[str | None] = mapped_column(Text)
    residual: Mapped[Decimal | None] = mapped_column(MONEY)
    legs_key: Mapped[str | None] = mapped_column(Text)


class MovementMatchLeg(Base):
    """Legs of an applied security_transfer with their frozen weights (SPEC 6.8.10)."""

    __tablename__ = "movement_match_leg"
    __table_args__ = (
        _ck("role_enum", "role IN ('out', 'in')"),
        _ck("ordinal_range", "ordinal BETWEEN 0 AND 12"),
        _ck("weight_pos", _pos("weight")),
        _ck("value_source_enum", "value_source IN ('declared', 'estimated')"),
        UniqueConstraint("match_id", "ordinal"),
        Index("ux_match_leg_movement", "movement_id", unique=True),
    )

    match_id: Mapped[int] = mapped_column(_fk("movement_match.id", "CASCADE"), primary_key=True)
    movement_id: Mapped[int] = mapped_column(_fk("movement.id", "RESTRICT"), primary_key=True)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    weight: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    value_source: Mapped[str] = mapped_column(Text, nullable=False)


# --------------------------------------------------------------------------- users


class AppUser(TimestampMixin, Base):
    __tablename__ = "app_user"
    __table_args__ = (
        _ck("username_len", _len("username", 3, 64)),
        _ck("role_enum", _in("role", Role)),
        _ck("locale_enum", _in("locale", Locale)),
        _ck("failed_logins_nonneg", "failed_logins >= 0"),
        _ck("must_change_password_bool", _bool("must_change_password")),
        _ck("disabled_bool", _bool("disabled")),
        UniqueConstraint("username"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Stored in its normalised form (NFKC + casefold); uniqueness is therefore on that form.
    username: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    initial_password_expires_at: Mapped[str | None] = mapped_column(Text)
    role: Mapped[Role] = mapped_column(
        EnumText(Role), nullable=False, default=Role.GUEST, server_default="guest"
    )
    locale: Mapped[Locale] = mapped_column(EnumText(Locale), nullable=False)
    failed_logins: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    next_attempt_at: Mapped[str | None] = mapped_column(Text)
    # Windowed counter of the persistent login delay (last 24 h) and time of its last failure.
    slow_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    last_failed_at: Mapped[str | None] = mapped_column(Text)
    must_change_password: Mapped[bool] = mapped_column(Boolean, nullable=False)
    disabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    last_login_at: Mapped[str | None] = mapped_column(Text)
    password_changed_at: Mapped[str] = mapped_column(Text, nullable=False)


class UserSession(Base):
    __tablename__ = "user_session"
    __table_args__ = (
        _ck("token_fmt", _hex64("token_sha256")),
        _ck("public_id_fmt", "length(public_id) = 32 AND public_id NOT GLOB '*[^0-9a-f]*'"),
        _ck("ua_len", "user_agent_family IS NULL OR length(user_agent_family) <= 40"),
        UniqueConstraint("public_id"),
        Index("ix_user_session_user", "user_id"),
        Index("ix_user_session_absolute_expires", "absolute_expires_at"),
    )

    token_sha256: Mapped[str] = mapped_column(Text, primary_key=True)
    public_id: Mapped[str] = mapped_column(Text, nullable=False)
    user_id: Mapped[int] = mapped_column(_fk("app_user.id", "CASCADE"), nullable=False)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    last_seen_at: Mapped[str] = mapped_column(Text, nullable=False)
    reauth_at: Mapped[str | None] = mapped_column(Text)
    idle_expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    absolute_expires_at: Mapped[str] = mapped_column(Text, nullable=False)
    user_agent_family: Mapped[str | None] = mapped_column(Text)


class HaUser(Base):
    __tablename__ = "ha_user"
    __table_args__ = (
        _ck("ha_user_id_fmt", "length(ha_user_id) = 32 AND ha_user_id NOT GLOB '*[^0-9a-f]*'"),
        _ck("username_len", "ha_username IS NULL OR length(ha_username) <= 64"),
        _ck("display_name_len", "display_name IS NULL OR length(display_name) <= 64"),
        _ck("looks_like_len", "looks_like IS NULL OR length(looks_like) <= 64"),
        _ck("plain_bool", _bool("plain")),
        _ck("assigned_role_enum", _in("assigned_role", Role)),
        UniqueConstraint("ha_user_id"),
        UniqueConstraint("bound_admin_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ha_user_id: Mapped[str] = mapped_column(Text, nullable=False)
    ha_username: Mapped[str | None] = mapped_column(Text)  # as shown (escaped, shortened)
    # Decided at each visit from the whole header (audit H4-1): what the username looks like and
    # whether it may bind an admin or take a grant.
    looks_like: Mapped[str | None] = mapped_column(Text)
    plain: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    display_name: Mapped[str | None] = mapped_column(Text)
    assigned_role: Mapped[Role] = mapped_column(
        EnumText(Role), nullable=False, default=Role.GUEST, server_default="guest"
    )
    bound_admin_name: Mapped[str | None] = mapped_column(Text)
    first_seen_at: Mapped[str] = mapped_column(Text, nullable=False)
    last_seen_at: Mapped[str] = mapped_column(Text, nullable=False)


class HaGrant(Base):
    """A level given in advance (0.1.0.dev14) to a Home Assistant user who has never opened
    Caudal: by its id (stable) or by its username (bound to the first id that presents it). It is
    used, and deleted, on that first access. Only «viewer»: an administrator is never given in
    advance, so a grant never counts as one."""

    __tablename__ = "ha_grant"
    __table_args__ = (
        _ck(
            "ha_user_id_fmt",
            "ha_user_id IS NULL OR (length(ha_user_id) = 32 AND ha_user_id NOT GLOB '*[^0-9a-f]*')",
        ),
        _ck("username_len", "ha_username IS NULL OR length(ha_username) BETWEEN 1 AND 64"),
        _ck("one_key", "(ha_user_id IS NULL) <> (ha_username IS NULL)"),
        _ck("role_viewer", "role = 'viewer'"),
        UniqueConstraint("ha_user_id"),
        UniqueConstraint("ha_username"),
        _ID_AUTOINC,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ha_user_id: Mapped[str | None] = mapped_column(Text)
    ha_username: Mapped[str | None] = mapped_column(Text)  # HA form (`ha_name_key`)
    role: Mapped[Role] = mapped_column(EnumText(Role), nullable=False)
    created_at: Mapped[str] = mapped_column(Text, default=utc_now_text, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)


# --------------------------------------------------------------------------- deposits


class Deposit(Base):
    """A term deposit taken from a cash account (0.1.0.dev13): a card joined to the withdrawal
    that opens it and, once it matures, to the entry that closes it (principal plus net
    interest). The money is still the household's while it lasts (SPEC 5.2)."""

    __tablename__ = "deposit"
    __table_args__ = (
        _ck("currency_fmt", _ccy("currency")),
        _ck("principal_pos", _pos("principal")),
        _ck("dates_order", "matures_on > opened_on"),
        _ck("rate_range", "rate_pct IS NULL OR CAST(rate_pct AS REAL) BETWEEN 0 AND 100"),
        _ck("gross_nonneg", f"gross_interest IS NULL OR {_nonneg('gross_interest')}"),
        _ck("not_renewal_of_self", "renewed_from_id IS NULL OR renewed_from_id <> id"),
        UniqueConstraint("open_movement_id"),
        UniqueConstraint("close_movement_id"),
        UniqueConstraint("renewed_from_id"),
        Index("ix_deposit_account", "account_id", "opened_on"),
        _ID_AUTOINC,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(_fk("account.id"), nullable=False)
    # deleting the withdrawal deletes the deposit; deleting the closing entry reopens it
    open_movement_id: Mapped[int] = mapped_column(_fk("movement.id", "CASCADE"), nullable=False)
    close_movement_id: Mapped[int | None] = mapped_column(_fk("movement.id", "SET NULL"))
    currency: Mapped[str] = mapped_column(Text, nullable=False)
    principal: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    opened_on: Mapped[date] = mapped_column(Date, nullable=False)
    matures_on: Mapped[date] = mapped_column(Date, nullable=False)
    rate_pct: Mapped[Decimal | None] = mapped_column(PCT)
    gross_interest: Mapped[Decimal | None] = mapped_column(MONEY)
    # the withholding of this deposit; NULL = none estimated (0020). Inline CHECK: ADD COLUMN.
    withholding_pct: Mapped[Decimal | None] = mapped_column(
        PCT,
        _ck(
            "withholding_range",
            "withholding_pct IS NULL OR CAST(withholding_pct AS REAL) BETWEEN 0 AND 100",
        ),
    )
    renewed_from_id: Mapped[int | None] = mapped_column(_fk("deposit.id", "SET NULL"))
    created_at: Mapped[str] = mapped_column(Text, default=utc_now_text, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)


# --------------------------------------------------------------------------- withholding


class WithholdingRule(Base):
    """One bracket of what an institution withholds when it pays an income (0020). The rows that
    share country or account, kind and `effective_from` make one schedule; `basis` and
    `withholds` are the same in all of them."""

    __tablename__ = "withholding_rule"
    __table_args__ = (
        _ck(
            "one_scope",
            "(country IS NULL AND account_id IS NOT NULL) "
            "OR (country IS NOT NULL AND account_id IS NULL)",
        ),
        _ck(
            "country_fmt",
            "country IS NULL OR (length(country) = 2 AND country NOT GLOB '*[^A-Z]*')",
        ),
        _ck("kind_enum", "kind IN ('interest', 'dividend', 'fund', 'government_debt')"),
        _ck("basis_enum", "basis IN ('payment', 'year')"),
        _ck("withholds_bool", _bool("withholds")),
        _ck("from_nonneg", _nonneg("from_amount")),
        _ck("rate_range", "CAST(rate_pct AS REAL) BETWEEN 0 AND 100"),
        Index(
            "ux_withholding_rule_key",
            func.coalesce(text("country"), ""),
            func.coalesce(text("account_id"), 0),
            "kind",
            "effective_from",
            "from_amount",
            unique=True,
        ),
        _ID_AUTOINC,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    country: Mapped[str | None] = mapped_column(Text)
    account_id: Mapped[int | None] = mapped_column(_fk("account.id", "CASCADE"))
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    basis: Mapped[str] = mapped_column(Text, nullable=False)
    withholds: Mapped[bool] = mapped_column(Boolean, nullable=False)
    from_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    rate_pct: Mapped[Decimal] = mapped_column(PCT, nullable=False)
    created_at: Mapped[str] = mapped_column(Text, default=utc_now_text, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)


class InterestLink(Base):
    """What the user decided about the withholding charge of one interest (0020): that charge,
    or none (`charge_movement_id` NULL). The automatic matching never touches either movement."""

    __tablename__ = "interest_link"
    __table_args__ = (
        _ck(
            "not_itself",
            "charge_movement_id IS NULL OR charge_movement_id <> interest_movement_id",
        ),
        UniqueConstraint("interest_movement_id"),
        UniqueConstraint("charge_movement_id"),
        _ID_AUTOINC,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    interest_movement_id: Mapped[int] = mapped_column(_fk("movement.id", "CASCADE"), nullable=False)
    charge_movement_id: Mapped[int | None] = mapped_column(_fk("movement.id", "CASCADE"))
    created_at: Mapped[str] = mapped_column(Text, default=utc_now_text, nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)


# --------------------------------------------------------------------------- audit, settings


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (
        _ck("actor_kind_enum", _in("actor_kind", ActorKind)),
        _ck("actor_id_len", "actor_id IS NULL OR length(actor_id) <= 64"),
        _ck("action_len", _len("action", 1, 64)),
        _ck("outcome_enum", _in("outcome", AuditOutcome)),
        _ck(
            "detail_json",
            "detail IS NULL OR (json_valid(detail) AND length(CAST(detail AS BLOB)) <= 2048)",
        ),
        Index("ix_audit_log_at", "at"),
        _ID_AUTOINC,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[str] = mapped_column(Text, nullable=False)
    actor_kind: Mapped[ActorKind] = mapped_column(EnumText(ActorKind), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    object_type: Mapped[str | None] = mapped_column(Text)
    object_id: Mapped[int | None] = mapped_column(Integer)
    outcome: Mapped[AuditOutcome] = mapped_column(EnumText(AuditOutcome), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text)


class Setting(Base):
    __tablename__ = "setting"
    __table_args__ = (_ck("value_json", "json_valid(value)"),)

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)


# --------------------------------------------------------------------------- derived cache


class DailyAccountValue(Base):
    __tablename__ = "daily_account_value"

    account_id: Mapped[int] = mapped_column(_fk("account.id", "CASCADE"), primary_key=True)
    on_date: Mapped[date] = mapped_column(Date, primary_key=True)
    value_base: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cost_base: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    flags: Mapped[int] = mapped_column(Integer, nullable=False)


class DailyFlow(Base):
    __tablename__ = "daily_flow"
    __table_args__ = (
        _ck("value_pos", _pos("value_base")),
        _ck("has_account", "from_account_id IS NOT NULL OR to_account_id IS NOT NULL"),
        _ck("distinct_accounts", "from_account_id IS NOT to_account_id"),
        Index(
            "ux_daily_flow_key",
            "on_date",
            func.coalesce(text("from_account_id"), 0),
            func.coalesce(text("to_account_id"), 0),
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    on_date: Mapped[date] = mapped_column(Date, nullable=False)
    from_account_id: Mapped[int | None] = mapped_column(_fk("account.id", "CASCADE"))
    to_account_id: Mapped[int | None] = mapped_column(_fk("account.id", "CASCADE"))
    value_base: Mapped[Decimal] = mapped_column(MONEY, nullable=False)


# Tables whose rows are covered by the audit listener (app/db/audit.py).
AUDITED_TABLES: tuple[type[Base], ...] = (
    Institution,
    Holder,
    Account,
    AccountHolder,
    Instrument,
    InstrumentPriceSource,
    InstrumentAlias,
    AccountAlias,
    Price,
    FxRate,
    Movement,
    PositionSnapshot,
    DeclaredPosition,
    ImportProfile,
    ImportBatch,
    PlannedItem,
    PlannedLink,
    ForecastDismissal,
    Category,
    CategoryRule,
    CounterpartyGroup,
    MovementMatch,
    MovementMatchLeg,
    ValueSeries,
    Asset,
    AssetHolder,
    AssetValuation,
    Loan,
    LoanHolder,
    LoanAsset,
    LoanRatePeriod,
    LoanEvent,
    LoanPaymentLink,
    LoanCost,
    LoanCostMovement,
    Advance,
    AdvanceItem,
    BudgetLine,
    BudgetSpecial,
    BudgetOneOff,
    BudgetOneOffMovement,
    RecurringAnswer,
    ObservationDismissal,
    AccountUpToDate,
    Reference,
    ReferencePart,
    Portfolio,
    PortfolioPosition,
    PortfolioTarget,
    AccountBrokerFee,
    Deposit,
    WithholdingRule,
    InterestLink,
    AppUser,
    HaUser,
    HaGrant,
    Setting,
)
