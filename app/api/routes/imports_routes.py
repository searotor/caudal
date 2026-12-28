"""File import: upload, preview, decisions, confirm, discard, rollback (SPEC 9, 6, 6.1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A
from app.api.body import Body, Model, parse, parse_query, read_body, read_upload
from app.api.errors import ApiError
from app.api.render import json_response, respond
from app.api.routes.common import actor_of, me, ok, path_id, run, sv
from app.api.routes.grid_routes import edit_counts_of
from app.api.routes.group_view import group_key, leg_json, parse_ref
from app.api.routes.lookups import reference_names
from app.api.routes.preview_view import preview_view
from app.api.routing import route
from app.core.roles import require_admin
from app.core.textcheck import PlainText
from app.core.types import Actor
from app.db import models as m
from app.imports.matching import parse_match_key
from app.imports.pp.format import PINNED_RELEASE
from app.imports.pp.types import PpAccountMapping, PpMapping
from app.imports.transfer_groups import GROUP_MANUAL_MAX_PCT, GROUP_MAX_LEGS
from app.imports.types import (
    ImportTarget,
    InstrumentKey,
    Limits,
    NewInstitution,
    NewInstrument,
    PreviewDecisions,
    SourceRef,
)

UPLOAD_LIMIT = Limits().max_bytes
PP_LIMIT = 50 * 2**20


class SourceRefM(Model):
    sheet: int = Field(ge=0, le=10_000)
    row: int = Field(ge=0, le=10_000_000)
    column: int | None = Field(default=None, ge=0, le=10_000)

    def build(self) -> SourceRef:
        return SourceRef(self.sheet, self.row, self.column)


class InstrumentKeyM(Model):
    isin: PlainText | None = Field(default=None, max_length=12)
    ticker: PlainText | None = Field(default=None, max_length=20)
    other_code: PlainText | None = Field(default=None, max_length=40)
    name: PlainText | None = Field(default=None, max_length=200)

    def build(self) -> InstrumentKey:
        return InstrumentKey(self.isin, self.ticker, self.other_code, self.name)


class NewInstrumentM(Model):
    name: PlainText = Field(min_length=1, max_length=120)
    isin: PlainText | None = Field(default=None, max_length=12)
    ticker: PlainText | None = Field(default=None, max_length=20)
    other_code: PlainText | None = Field(default=None, max_length=20)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    kind: Literal["fund", "etf", "etc", "stock", "bond", "pension_plan", "other"] = "other"
    asset_class: Literal[
        "equity",
        "fixed_income",
        "money_market",
        "mixed",
        "real_estate",
        "commodity",
        "other",
        "cash",
    ] = "other"

    def build(self) -> NewInstrument:
        return NewInstrument(**self.model_dump())


class InstrumentAliasM(Model):
    key: InstrumentKeyM
    instrument_id: int | None = Field(default=None, ge=1)
    new: NewInstrumentM | None = None


class PairM(Model):
    out: SourceRefM | int
    into: SourceRefM | int


class OverrideM(Model):
    ref: SourceRefM
    category_id: int | None = Field(default=None, ge=1)


PairKey = Annotated[str, Field(pattern=r"^[0-9a-f]{64}:[0-9a-f]{64}$")]


class DecisionsBody(Model):
    account_aliases: dict[str, int] = Field(default_factory=dict, max_length=200)
    instrument_aliases: list[InstrumentAliasM] = Field(default_factory=list, max_length=500)
    accepted_transfer_pairs: list[PairM] = Field(default_factory=list, max_length=2000)
    revoked_transfer_pairs: list[PairM] = Field(default_factory=list, max_length=2000)
    category_overrides: list[OverrideM] = Field(default_factory=list, max_length=500)
    discard_instruments: list[InstrumentKeyM] = Field(default_factory=list, max_length=500)
    acknowledge_dedupe: bool = False
    move_opening: bool | None = None
    same_rows: list[PairKey] = Field(default_factory=list, max_length=500)
    distinct_rows: list[PairKey] = Field(default_factory=list, max_length=500)
    reset_rows: list[PairKey] = Field(default_factory=list, max_length=500)
    accept_match: list[str] = Field(default_factory=list, max_length=500)
    dismiss_match: list[str] = Field(default_factory=list, max_length=500)
    revoke_match: list[str] = Field(default_factory=list, max_length=500)
    accept_all_matches: bool = False
    accept_group: list[str] = Field(default_factory=list, max_length=100)
    dismiss_group: list[str] = Field(default_factory=list, max_length=100)
    revoke_group: list[str] = Field(default_factory=list, max_length=100)
    ack_group: list[str] = Field(default_factory=list, max_length=100)
    composed_group: list[str] = Field(default_factory=list, max_length=100)

    def build(self) -> PreviewDecisions:
        def side(v: SourceRefM | int) -> SourceRef | int:
            return v if isinstance(v, int) else v.build()

        aliases: dict[InstrumentKey, int | NewInstrument] = {}
        for a in self.instrument_aliases:
            if (a.instrument_id is None) == (a.new is None):
                raise ApiError(400, "E_VALIDATION", extra={"fields": ["instrument_aliases"]})
            aliases[a.key.build()] = a.instrument_id if a.new is None else a.new.build()  # type: ignore[assignment]
        return PreviewDecisions(
            account_aliases=dict(self.account_aliases),
            instrument_aliases=aliases,
            accepted_transfer_pairs=[
                (side(p.out), side(p.into)) for p in self.accepted_transfer_pairs
            ],
            category_overrides={o.ref.build(): o.category_id for o in self.category_overrides},
            discard_instruments=[k.build() for k in self.discard_instruments],
            revoked_transfer_pairs=[
                (side(p.out), side(p.into)) for p in self.revoked_transfer_pairs
            ],
            acknowledge_dedupe=self.acknowledge_dedupe,
            move_opening=self.move_opening,
            same_rows=self.same_rows,
            distinct_rows=self.distinct_rows,
            reset_rows=self.reset_rows,
            accept_matches=[parse_match_key(k) for k in self.accept_match],
            dismiss_matches=[parse_match_key(k) for k in self.dismiss_match],
            revoke_matches=[parse_match_key(k) for k in self.revoke_match],
            accept_all_matches=self.accept_all_matches,
            accept_group=[group_key(k) for k in self.accept_group],
            dismiss_group=[group_key(k) for k in self.dismiss_group],
            revoke_group=[group_key(k) for k in self.revoke_group],
            ack_group=[group_key(k) for k in self.ack_group],
            composed_group=[group_key(k) for k in self.composed_group],
        )


class UploadFields(Model):
    profile_id: int | None = Field(default=None, ge=1)
    account_id: int | None = Field(default=None, ge=1)
    as_of: date | None = None
    trial: bool = False


def _notes_of(session: Session, batch_ids: Sequence[int]) -> dict[int, int]:
    """Batch -> how many of its movements have a note, which reverting the batch deletes."""
    rows = session.execute(
        select(m.Movement.import_batch_id, func.count())
        .where(m.Movement.import_batch_id.in_(batch_ids), m.Movement.note.is_not(None))
        .group_by(m.Movement.import_batch_id)
    )
    return {batch: n for batch, n in rows if batch is not None}


@route("GET", "/import", A)
async def import_page(request: Request) -> Response:
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        require_admin(actor)
        with services.factory() as session:
            found = session.scalars(
                select(m.ImportBatch).order_by(m.ImportBatch.id.desc()).limit(100)
            ).all()
            notes = _notes_of(session, [b.id for b in found])
            batches = [
                {
                    "id": b.id,
                    "kind": b.kind.value,
                    "source": b.source.value,
                    "status": b.status.value,
                    "created_at": b.created_at,
                    "file_size": b.file_size,
                    "edit_counts": edit_counts_of(b.edit_counts),
                    "notes": notes.get(b.id, 0),  # written by the user, lost if it is reverted
                }
                for b in found
            ]
            profiles = [
                {"id": p.id, "name": p.name, "kind": p.kind.value}
                for p in session.scalars(
                    select(m.ImportProfile).where(
                        m.ImportProfile.status == m.ProfileStatus.VERIFIED,
                        m.ImportProfile.archived_at.is_(None),
                    )
                )
            ]
        return {"batches": batches, "profiles": profiles}

    return respond(request, await run(load), page="imports/index.html")


@route("GET", "/import/pp", A)
async def import_pp_page(request: Request) -> Response:
    actor = actor_of(request)
    require_admin(actor)
    data = {"max_mib": PP_LIMIT // 2**20, "release": PINNED_RELEASE}
    return respond(request, data, page="imports/pp_upload.html")


def _pp_mapping_lists(services: Any) -> dict[str, Any]:
    """What the mapping form of a Portfolio Performance preview offers."""
    with services.factory() as session:
        return {
            "institutions": [
                {"id": i.id, "name": i.name}
                for i in session.scalars(select(m.Institution).order_by(m.Institution.name))
            ],
            "holders": [
                {"id": h.id, "name": h.display_name}
                for h in session.scalars(
                    select(m.Holder)
                    .where(m.Holder.archived_at.is_(None))
                    .order_by(m.Holder.display_name)
                )
            ],
            "instruments": [
                {
                    "id": i.id,
                    "name": i.name,
                    "isin": i.isin,
                    "ticker": i.ticker,
                    "currency": i.currency,
                }
                for i in session.scalars(select(m.Instrument).order_by(m.Instrument.name))
            ],
        }


def _written(services: Any, batch_id: int) -> dict[str, int]:
    """How many rows a committed Portfolio Performance or price file left in the database."""
    with services.factory() as session:
        return {
            name: session.scalar(
                select(func.count()).select_from(table).where(table.import_batch_id == batch_id)
            )
            or 0
            for name, table in (("movements", m.Movement), ("prices", m.Price))
        }


@route("POST", "/import/upload", A)
async def import_upload(request: Request) -> Response:
    raw = await read_body(request)
    fields = parse(UploadFields, Body(fields=raw.fields))
    data = await read_upload(raw, "file", UPLOAD_LIMIT)
    services, actor = sv(request), actor_of(request)
    if fields.profile_id is None:  # no profile given: propose the ones whose `match` fits
        proposals = await run(services.importer.propose_profiles, data, actor)
        return json_response({"proposals": proposals})
    name = (raw.files["file"].filename or "import")[:255]
    preview = await run(
        services.importer.preview,
        data,
        fields.profile_id,
        ImportTarget(fields.account_id, fields.as_of),
        actor,
        file_name=name,
        trial=fields.trial,
    )
    return json_response(await run(preview_view, services, actor, preview))


@route("POST", "/import/pp/upload", A)
async def import_pp_upload(request: Request) -> Response:
    raw = await read_body(request)
    data = await read_upload(raw, "file", PP_LIMIT)
    services, actor = sv(request), actor_of(request)

    def work() -> Any:
        require_admin(actor)
        tmp = services.tmp.write([data], PP_LIMIT)  # deleted by the importer, also on error
        return services.pp_importer.preview(tmp, actor)

    return json_response(await run(work))


def _batch(services: Any, batch_id: int) -> m.ImportBatch:
    with services.factory() as session:
        batch: m.ImportBatch | None = session.get(m.ImportBatch, batch_id)
        if batch is None:
            raise ApiError(404, "E_BATCH_NOT_FOUND")
        session.expunge(batch)
        return batch


class BatchQuery(Model):
    rows_offset: int | None = Field(default=None, ge=0, le=10_000_000)
    rows_limit: int = Field(default=200, ge=1, le=1000)


@route("GET", "/import/{batch_id:int}", A)
async def import_batch(request: Request) -> Response:
    query = parse_query(BatchQuery, request)
    services, actor, batch_id = sv(request), actor_of(request), path_id(request, "batch_id")

    page = "imports/batch.html"

    def load() -> dict[str, Any]:
        nonlocal page
        require_admin(actor)
        batch = _batch(services, batch_id)
        data: dict[str, Any] = {
            "batch_id": batch.id,
            "kind": batch.kind.value,
            "source": batch.source.value,
            "status": batch.status.value,
            "edit_counts": edit_counts_of(batch.edit_counts),
        }
        if batch.status is m.BatchStatus.COMMITTED:  # SPEC 5.13.7: installments to link
            data["loan_links"] = services.loan_links.pending_for_batch(actor, batch_id)
            data["loan_events"] = services.loan_links.pending_events_for_batch(actor, batch_id)
            with services.factory() as session:
                data["notes"] = _notes_of(session, [batch_id]).get(batch_id, 0)
            data["matches_window"] = services.matches.batch_window(batch_id, actor)
            if batch.source is not m.BatchSource.PROFILE:
                data["written"] = _written(services, batch_id)
        if batch.status is m.BatchStatus.PREVIEW:
            if batch.source is m.BatchSource.PORTFOLIO_PERFORMANCE:
                data["pp"] = services.pp_importer.review(batch_id, actor)
                data.update(_pp_mapping_lists(services))
                page = "imports/pp_preview.html"
            elif batch.source is m.BatchSource.PRICE_CSV:
                data["price_file"] = services.price_csv.review(batch_id, actor)
                page = "prices/import_preview.html"
        if batch.status is m.BatchStatus.PREVIEW and batch.source is m.BatchSource.PROFILE:
            data["preview"] = preview_view(
                services, actor, services.importer.get_preview(batch_id, actor)
            )
            if (iid := data["preview"]["price_instrument_id"]) is not None:
                with services.factory() as session:
                    found = session.get(m.Instrument, iid)
                    data["price_instrument"] = {
                        "name": found.name if found else f"#{iid}",
                        "currency": found.currency if found else "",
                    }
            if query.rows_offset is not None:
                data["rows"] = services.importer.preview_rows(
                    batch_id, actor, offset=query.rows_offset, limit=query.rows_limit
                )
        return data

    data = await run(load)  # first: it chooses the page
    return respond(request, data, page=page)


@route("POST", "/import/{batch_id:int}/resolve", A)
async def import_resolve(request: Request) -> Response:
    body = parse(DecisionsBody, await read_body(request))
    services, actor = sv(request), actor_of(request)
    preview = await run(
        services.importer.resolve, path_id(request, "batch_id"), body.build(), actor
    )
    return json_response(await run(preview_view, services, actor, preview))


class ComposeQuery(Model):
    single: str = Field(min_length=1, max_length=20)


@route("GET", "/import/{batch_id:int}/groups/compose", A)
async def import_groups_compose(request: Request) -> Response:
    query = parse_query(ComposeQuery, request)
    services, actor, batch_id = sv(request), actor_of(request), path_id(request, "batch_id")
    single_ref, locale = parse_ref(query.single), me(request).locale

    def load() -> dict[str, Any]:
        single, candidates = services.importer.group_candidates(batch_id, single_ref, actor)
        return {
            "batch_id": batch_id,
            "single": leg_json(single),
            "shape": "one_to_many" if single.type == "transfer_out" else "many_to_one",
            "candidates": [leg_json(c) for c in candidates],
            "max_legs": GROUP_MAX_LEGS,
            "max_pct": GROUP_MANUAL_MAX_PCT,
            "lookups": reference_names(services, actor, locale),
        }

    return respond(
        request, await run(load), page="imports/_compose.html", fragment="imports/_compose.html"
    )


class PpAccountM(Model):
    institution_id: int | None = Field(default=None, ge=1)
    new_institution: PlainText | None = Field(default=None, min_length=1, max_length=80)
    country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    account_type: str = Field(max_length=30)
    holders: dict[int, Decimal] = Field(default_factory=dict, max_length=20)


class ConfirmBody(Model):
    expected_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    grid_version: int | None = Field(default=None, ge=0)
    pp_accounts: dict[str, PpAccountM] = Field(default_factory=dict, max_length=200)
    pp_securities: dict[str, int | NewInstrumentM] = Field(default_factory=dict, max_length=2000)
    pp_deliveries: list[tuple[SourceRefM, Literal["transfer", "adjustment"]]] = Field(
        default_factory=list, max_length=10_000
    )

    def pp_mapping(self) -> PpMapping:
        accounts: dict[str, PpAccountMapping] = {}
        for key, a in self.pp_accounts.items():
            if (a.institution_id is None) == (a.new_institution is None):
                raise ApiError(400, "E_VALIDATION", extra={"fields": ["pp_accounts"]})
            inst: int | NewInstitution = (
                a.institution_id
                if a.institution_id is not None
                else NewInstitution(a.new_institution or "", a.country)
            )
            accounts[key] = PpAccountMapping(inst, a.account_type, dict(a.holders))
        return PpMapping(
            accounts=accounts,
            securities={
                k: v if isinstance(v, int) else v.build() for k, v in self.pp_securities.items()
            },
            deliveries={r.build(): kind for r, kind in self.pp_deliveries},
        )


@route("POST", "/import/{batch_id:int}/confirm", A)
async def import_confirm(request: Request) -> Response:
    body = parse(ConfirmBody, await read_body(request))
    services, actor, batch_id = sv(request), actor_of(request), path_id(request, "batch_id")

    def work() -> Any:
        require_admin(actor)
        batch = _batch(services, batch_id)
        if batch.source is m.BatchSource.PRICE_CSV:
            return services.price_csv.commit(batch_id, actor)
        if batch.source is m.BatchSource.PORTFOLIO_PERFORMANCE:
            return services.pp_importer.commit(
                batch_id, body.pp_mapping(), actor, expected_sha256=body.expected_sha256
            )
        return services.importer.commit(
            batch_id,
            actor,
            expected_sha256=body.expected_sha256,
            expected_grid_version=body.grid_version,
        )

    return json_response(await run(work))


def _batch_action(name: str) -> Any:
    def work(services: Any, batch_id: int, actor: Actor) -> None:
        require_admin(actor)
        batch = _batch(services, batch_id)
        if batch.source is m.BatchSource.PRICE_CSV:
            target: Any = services.price_csv
        elif batch.source is m.BatchSource.PORTFOLIO_PERFORMANCE:
            target = services.pp_importer
        else:
            target = services.importer
        getattr(target, name)(batch_id, actor)

    return work


@route("POST", "/import/{batch_id:int}/discard", A)
async def import_discard(request: Request) -> Response:
    await read_body(request)
    await run(
        _batch_action("discard"), sv(request), path_id(request, "batch_id"), actor_of(request)
    )
    return ok()


@route("POST", "/import/{batch_id:int}/rollback", A)
async def import_rollback(request: Request) -> Response:
    await read_body(request)
    await run(
        _batch_action("rollback"), sv(request), path_id(request, "batch_id"), actor_of(request)
    )
    return ok()
