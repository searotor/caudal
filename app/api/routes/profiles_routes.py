"""Import profiles: list, assistant, save, test, verify, export, import and catalog (SPEC 9)."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import select
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A
from app.api.body import Body, Model, parse, read_body, read_upload
from app.api.deps import principal_of
from app.api.errors import ApiError
from app.api.render import json_response, respond
from app.api.routes.common import actor_of, created, ok, path_id, run, sv
from app.api.routing import route
from app.api.serialize import to_jsonable
from app.community.fetch import CatalogFetchError
from app.core.roles import require_admin
from app.db import models as m
from app.db.audit import acting_as
from app.db.types import utc_now_text
from app.imports.assistant import ProfileAssistant
from app.imports.batch import parse_records
from app.imports.catalog import (
    ExportNeedsConfirmation,
    export_profile,
    import_profile_yaml,
    verify_profile,
)
from app.imports.community import (
    CheckFailed,
    ManualSample,
    Prepared,
    Submission,
    build_sample,
    prepare,
)
from app.imports.extract import ExtractStats, TableExtractor, file_options
from app.imports.profile import ImportProfile
from app.imports.readers.csv_detect import detect_csv
from app.imports.readers.sniff import TAIL_BYTES, sniff
from app.imports.type_rules import RULES_PER_CALL, add_type_rules
from app.imports.types import FileOptions, FileType, Limits, SheetSelector

LIMIT = Limits().max_bytes
HEAD_BYTES = 8192


def _row_view(p: m.ImportProfile, *, with_yaml: bool = False) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": p.id,
        "name": p.name,
        "kind": p.kind.value,
        "origin": p.origin.value,
        "status": p.status.value,
        "sha256": p.sha256,
        "revision": p.revision,
        "catalog_ref": p.catalog_ref,
        "archived": p.archived_at is not None,
    }
    if with_yaml:
        data["yaml"] = p.yaml
    return data


def _profile(session: Any, profile_id: int) -> m.ImportProfile:
    row: m.ImportProfile | None = session.get(m.ImportProfile, profile_id)
    if row is None:
        raise ApiError(404, "E_PROFILE_NOT_FOUND")
    return row


@route("GET", "/profiles", A)
async def profiles_list(request: Request) -> Response:
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        require_admin(actor)
        with services.factory() as session:
            rows = session.scalars(select(m.ImportProfile).order_by(m.ImportProfile.name))
            return {"profiles": [_row_view(p) for p in rows]}

    return respond(request, await run(load), page="profiles/index.html")


@route("GET", "/profiles/new", A)
async def profiles_new_page(request: Request) -> Response:
    step = request.query_params.get("step", "1")
    if step not in {"1", "2", "3", "4", "5", "6", "7"}:
        raise ApiError(400, "E_VALIDATION", extra={"fields": ["step"]})
    return respond(
        request,
        {"step": int(step), "kinds": ["transactions", "positions", "cash", "prices"]},
        page="profiles/wizard.html",
    )


class NewFields(Model):
    kind: Literal["transactions", "positions", "cash", "prices"] = "transactions"
    sheet: int = Field(default=1, ge=1, le=50)
    # the header the user chose; absent = detect. ``header_rows`` 0 = no header
    header_row: int | None = Field(default=None, ge=1, le=200)
    header_rows: int | None = Field(default=None, ge=0, le=4)
    # CSV only; absent = detect (delimiter, encoding) or the default (quote)
    delimiter: Literal[",", ";", "\t", "|"] | None = None
    encoding: (
        Literal["utf-8", "utf-8-sig", "utf-16", "cp1252", "iso-8859-1", "iso-8859-15"] | None
    ) = None
    quote: Literal['"', "'", "none"] | None = None


@route("POST", "/profiles/new", A)
async def profiles_new(request: Request) -> Response:
    """Wizard step: observations about the uploaded sample (nothing is saved)."""
    raw = await read_body(request)
    fields = parse(NewFields, Body(fields=raw.fields))
    data = await read_upload(raw, "file", LIMIT)
    services, actor = sv(request), actor_of(request)

    def work() -> dict[str, Any]:
        require_admin(actor)
        with services.tmp.scoped([data], LIMIT) as tmp:
            file_type = sniff(data[:HEAD_BYTES], data[-TAIL_BYTES:])
            options = FileOptions(sheets=SheetSelector(all=True))
            if file_type is FileType.CSV:
                delimiter, encoding = detect_csv(data, encoding=fields.encoding, quote=fields.quote)
                options = FileOptions(
                    encoding=encoding,
                    delimiter=fields.delimiter or delimiter,
                    quote=fields.quote,
                    sheets=SheetSelector(all=True),
                )
            book = services.sandbox.run(tmp, file_type, options, Limits())
        assistant = ProfileAssistant(book, sheet=fields.sheet)
        proposal = assistant.propose(
            fields.kind, header_row=fields.header_row, header_rows=fields.header_rows
        )
        if file_type is FileType.CSV:
            proposal = replace(proposal, delimiter=options.delimiter, encoding=options.encoding)
        return {
            "sheets": [{"name": s.name, "rows": len(s.rows)} for s in book.sheets],
            "proposal": proposal,
            "draft": assistant.draft(),
        }

    return json_response(await run(work))


class SaveBody(Model):
    yaml: str = Field(min_length=1, max_length=65536)


@route("POST", "/profiles", A)
async def profile_save(request: Request) -> Response:
    body = parse(SaveBody, await read_body(request))
    pid = await run(import_profile_yaml, sv(request).factory, body.yaml, actor_of(request))
    return created(id=pid, status="unverified")


class TestBody(Model):
    yaml: str = Field(min_length=1, max_length=65536)


@route("POST", "/profiles/test", A, writes=False)
async def profile_test(request: Request) -> Response:
    raw = await read_body(request)
    body = parse(TestBody, Body(fields=raw.fields))
    data = await read_upload(raw, "file", LIMIT)
    services, actor = sv(request), actor_of(request)

    def work() -> dict[str, Any]:
        require_admin(actor)
        profile = ImportProfile.from_yaml(body.yaml)
        with services.tmp.scoped([data], LIMIT) as tmp:
            book = services.sandbox.run(
                tmp, sniff(data[:HEAD_BYTES], data[-TAIL_BYTES:]), file_options(profile), Limits()
            )
        stats = ExtractStats()
        items = list(TableExtractor().extract(book, profile, stats))
        batch = parse_records(items, profile)
        return {
            "rows": len(batch.rows),
            "ignored": len(batch.ignored),
            "errors": len(batch.errors),
            "unknown_type_texts": batch.unknown_type_texts[:50],
            "issues": batch.issues[:200],
        }

    return json_response(await run(work))


@route("POST", "/profiles/import", A)
async def profile_import(request: Request) -> Response:
    raw = await read_body(request)
    if "file" in raw.files:
        try:
            text = (await read_upload(raw, "file", 65536)).decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            raise ApiError(400, "E_PROFILE_ENCODING") from None
    else:
        text = parse(SaveBody, Body(fields=raw.fields)).yaml
    pid = await run(import_profile_yaml, sv(request).factory, text, actor_of(request))
    return created(id=pid, status="unverified")


@route("POST", "/profiles/{id:int}/adapt", A)
async def profile_adapt(request: Request) -> Response:
    """A copy of the profile for the type of the uploaded file (IMPORT_PROFILES § 17 ter); it is
    ``unverified``, so the next step is its verification screen with a trial preview."""
    raw = await read_body(request)
    data = await read_upload(raw, "file", LIMIT)
    services, actor, pid = sv(request), actor_of(request), path_id(request)
    new_id = await run(services.importer.adapt_profile, data, pid, actor)
    return created(id=new_id, status="unverified")


@route("GET", "/profiles/catalog", A)
async def catalog_list(request: Request) -> Response:
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        require_admin(actor)
        catalog = services.catalog
        with services.factory() as session:
            rows = session.execute(
                select(m.ImportProfile.catalog_ref, m.ImportProfile.catalog_sha256).where(
                    m.ImportProfile.catalog_ref.is_not(None),
                    m.ImportProfile.archived_at.is_(None),
                )
            ).all()
        added = {(ref, sha) for ref, sha in rows}
        refs = {ref for ref, _sha in rows}
        entries = []
        for e in catalog.list():
            state = "same" if (e.ref, e.sha256) in added else "other" if e.ref in refs else None
            entries.append({**to_jsonable(e), "added": state})
        return {
            "entries": entries,
            "skipped": catalog.skipped,
            "last_check": catalog.last_check.model_dump() if catalog.last_check else None,
        }

    return respond(request, await run(load), page="catalog/index.html")


class CatalogAdd(Model):
    ref: str = Field(min_length=1, max_length=120)
    # required for a downloaded entry: what the administrator saw is what is added
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


@route("POST", "/profiles/catalog/add", A)
async def catalog_add(request: Request) -> Response:
    body = parse(CatalogAdd, await read_body(request))
    services, actor = sv(request), actor_of(request)

    def work() -> Any:
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            return services.catalog.add_to_installation(session, body.ref, actor, body.sha256)

    return json_response(await run(work))


class NoFields(Model):
    pass


_FETCH_STATUS = {"E_CATALOG_FETCH_BUSY": 409, "E_CATALOG_CACHE": 500}


@route("POST", "/profiles/catalog/check", A, writes=False)
async def catalog_check(request: Request) -> Response:
    """«Look for new profiles»: the only request of the application that makes this download."""
    parse(NoFields, await read_body(request))
    services, actor = sv(request), actor_of(request)
    require_admin(actor)
    try:
        await services.catalog_fetch.check()
    except CatalogFetchError as exc:
        raise ApiError(_FETCH_STATUS.get(exc.code, 424), exc.code) from None
    last = services.catalog.last_check
    return json_response(last.model_dump() if last else {})


@route("POST", "/profiles/catalog/clear", A, writes=False)
async def catalog_clear(request: Request) -> Response:
    """Forget what was downloaded. Profiles already added stay."""
    parse(NoFields, await read_body(request))
    services, actor = sv(request), actor_of(request)

    def work() -> None:
        require_admin(actor)
        services.catalog_fetch.clear()

    try:
        await run(work)
    except CatalogFetchError as exc:
        raise ApiError(_FETCH_STATUS.get(exc.code, 424), exc.code) from None
    return ok()


@route("GET", "/profiles/{id:int}", A)
async def profile_detail(request: Request) -> Response:
    services, actor, pid = sv(request), actor_of(request), path_id(request)

    def load() -> dict[str, Any]:
        require_admin(actor)
        with services.factory() as session:
            return _row_view(_profile(session, pid), with_yaml=True)

    return respond(request, await run(load), page="profiles/detail.html")


@route("POST", "/profiles/{id:int}", A)
async def profile_edit(request: Request) -> Response:
    """A hand edit: the profile goes back to ``unverified`` (IMPORT_PROFILES 17 bis)."""
    body = parse(SaveBody, await read_body(request))
    services, actor, pid = sv(request), actor_of(request), path_id(request)

    def work() -> None:
        require_admin(actor)
        profile = ImportProfile.from_yaml(body.yaml)
        with acting_as(actor), services.factory.begin() as session:
            row = _profile(session, pid)
            row.yaml = profile.to_yaml()
            row.sha256 = profile.sha256()
            row.kind = m.ProfileKind(profile.kind)
            row.status = m.ProfileStatus.UNVERIFIED
            row.verified_at = None
            row.verified_by = None
            row.revision += 1

    await run(work)
    return ok(status="unverified")


class TypeRuleBody(Model):
    text: str = Field(min_length=1, max_length=100)
    type: Literal[
        "contribution", "withdrawal", "buy", "sell", "transfer_in", "transfer_out", "dividend",
        "interest", "fee", "tax", "adjustment", "fee_refund", "tax_refund", "ignore",
    ]  # fmt: skip


class TypeRulesBody(Model):
    rules: list[TypeRuleBody] = Field(min_length=1, max_length=RULES_PER_CALL)
    revision: int = Field(ge=0)  # of the profile the user saw: another one is a 409


@route("POST", "/profiles/{id:int}/type-rules", A)
async def profile_type_rules(request: Request) -> Response:
    """Rules for the type texts without one, from the trial preview (IMPORT_PROFILES 17 bis).
    Like a hand edit, the profile goes back to ``unverified``."""
    body = parse(TypeRulesBody, await read_body(request))
    services, actor, pid = sv(request), actor_of(request), path_id(request)

    def work() -> int:
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            row = _profile(session, pid)
            if row.revision != body.revision:
                raise ApiError(409, "E_PROFILE_CHANGED")
            profile = add_type_rules(
                ImportProfile.from_yaml(row.yaml), [(r.text, r.type) for r in body.rules]
            )
            row.yaml = profile.to_yaml()
            row.sha256 = profile.sha256()
            row.status = m.ProfileStatus.UNVERIFIED
            row.verified_at = None
            row.verified_by = None
            row.revision += 1
            return row.revision

    return ok(status="unverified", revision=await run(work))


class ArchiveBody(Model):
    archived: bool = True


@route("POST", "/profiles/{id:int}/archive", A)
async def profile_archive(request: Request) -> Response:
    body = parse(ArchiveBody, await read_body(request))
    services, actor, pid = sv(request), actor_of(request), path_id(request)

    def work() -> None:
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            _profile(session, pid).archived_at = utc_now_text() if body.archived else None

    await run(work)
    return ok()


@route("GET", "/profiles/{id:int}/verify", A)
async def profile_verify_page(request: Request) -> Response:
    services, actor, pid = sv(request), actor_of(request), path_id(request)

    def load() -> dict[str, Any]:
        require_admin(actor)
        with services.factory() as session:
            return _row_view(_profile(session, pid), with_yaml=True)

    return respond(request, await run(load), page="profiles/verify.html")


class VerifyBody(Model):
    preview_batch_id: int = Field(ge=1)


@route("POST", "/profiles/{id:int}/verify", A)
async def profile_verify(request: Request) -> Response:
    body = parse(VerifyBody, await read_body(request))
    services, actor, pid = sv(request), actor_of(request), path_id(request)

    def work() -> str:
        with acting_as(actor), services.factory.begin() as session:
            return verify_profile(session, pid, actor, preview_batch_id=body.preview_batch_id)

    return ok(status=await run(work))


class ExportBody(Model):
    confirm_personal: bool = False


@route("POST", "/profiles/{id:int}/export", A, writes=False)
async def profile_export(request: Request) -> Response:
    body = parse(ExportBody, await read_body(request))
    services, actor, pid = sv(request), actor_of(request), path_id(request)

    def work() -> str:
        require_admin(actor)
        with services.factory() as session:
            row = _profile(session, pid)
            yaml_text = row.yaml
            holders = [h.display_name for h in session.scalars(select(m.Holder))]
        try:
            text, _hits = export_profile(
                ImportProfile.from_yaml(yaml_text), holders, confirm=body.confirm_personal
            )
        except ExportNeedsConfirmation as exc:
            raise ApiError(
                409, "E_EXPORT_NEEDS_CONFIRMATION", extra={"findings": len(exc.hits)}
            ) from None
        return text

    text = await run(work)
    return Response(
        text,
        media_type="application/yaml",
        headers={"Content-Disposition": 'attachment; filename="caudal-profile.yaml"'},
    )


# --------------------------------------------------------------- "Prepare for the community"


def _manual_texts(reasons: Sequence[str], _: Callable[[str], str]) -> list[str]:
    texts = {
        "blocks": _("It has several tables one after another (blocks)."),
        "sections": _("It has section rows."),
        "metadata": _("It takes values from cells outside the table."),
        "match_cells": _("It recognises the file by the text of a particular cell."),
        "formula": _(
            "A column name, a rule text or the sheet name starts with =, +, - or @, and a "
            "spreadsheet could run it as a formula."
        ),
        "end_before": _("The table ends at a particular row, such as a totals row."),
        "footer": _("It skips rows at the end of the table."),
        "ignore_rows": _("It has conditions to ignore rows."),
        "sheets_all": _("It reads every sheet of the file."),
        "header_rows": _("Its header takes more than one row."),
        "cash_rows": _("It tells the cash lines apart with a condition."),
        "sheet": _("It chooses its sheet in a way that cannot be reproduced."),
        "layout": _("Its columns or its header cannot be written in a sample."),
        "types": _("No sample row can be built from its type rules."),
    }
    return [texts[r] for r in reasons]


# "meta.yaml:institution (iban)": the file, the key inside it and what was seen there
_PERSONAL_WHERE = re.compile(r"(profile|meta)\.yaml:(.+) \(([a-z_]+)\)")


def _check_texts(
    problems: Sequence[tuple[str, str]], _: Callable[[str], str]
) -> tuple[list[str], list[str]]:
    """What is wrong with the folder, one sentence each (personal data: one per field, with the
    codes after it), and the fields of the form to highlight."""
    texts = {
        "E_COM_PERSONAL_DATA": _("Possible personal data (a name, a number, an e-mail address)."),
        "E_COM_MATCH_WEAK": _(
            "The profile does not recognise its file precisely enough: add more column headers "
            "to «match»."
        ),
        "E_COM_MATCH_SELF": _("The profile does not recognise its own sample."),
        "E_COM_IMPORT_ERRORS": _("The invented sample does not import without errors."),
    }
    kinds = {
        "iban": _("an IBAN"),
        "nif_nie": _("an identity document number"),
        "email": _("an e-mail address"),
        "digits": _("a long number"),
        "holder_alias": _("the name of a person"),
    }
    other = _("A check of the catalog failed.")
    seen: dict[str, tuple[list[str], list[str]]] = {}  # field -> what was seen, the codes
    plain: list[str] = []
    fields: list[str] = []
    for code, where in problems:
        hit = _PERSONAL_WHERE.fullmatch(where) if code == "E_COM_PERSONAL_DATA" else None
        if hit is None or hit[3] not in kinds:
            plain.append(f"{texts.get(code, other)} [{code}: {where}]")
            continue
        file, key, kind = hit.groups()
        if file == "meta" and key in ("institution", "document"):
            label = _("Institution") if key == "institution" else _("Document it covers")
            fields.append(key)
        else:
            label = _("Profile, %(key)s") % {"key": key}
        what, codes = seen.setdefault(label, ([], []))
        what.append(kinds[kind])
        codes.append(f"{code}: {where}")
    grouped = [
        _("%(field)s: it seems to contain %(what)s.")
        % {"field": label, "what": ", ".join(dict.fromkeys(what))}
        + f" [{'; '.join(codes)}]"
        for label, (what, codes) in seen.items()
    ]
    return grouped + plain, list(dict.fromkeys(fields))


@route("GET", "/profiles/{id:int}/community", A)
async def profile_community_page(request: Request) -> Response:
    services, actor, pid = sv(request), actor_of(request), path_id(request)
    translate = services.translations(principal_of(request).locale).gettext

    def load() -> dict[str, Any]:
        require_admin(actor)
        with services.factory() as session:
            row = _profile(session, pid)
            data: dict[str, Any] = {"id": row.id, "name": row.name, "manual": []}
            try:
                build_sample(ImportProfile.from_yaml(row.yaml))  # built and thrown away
            except ManualSample as exc:
                data["manual"] = _manual_texts(exc.reasons, translate)
            return data

    return respond(request, await run(load), page="profiles/community.html")


class CommunityBody(Model):
    institution: str = Field(min_length=1, max_length=80)
    country: str = Field(pattern=r"^[A-Za-z]{2}$")
    document: str = Field(min_length=1, max_length=200)
    tested_with: str = Field(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")


@route("POST", "/profiles/{id:int}/community", A, writes=False)
async def profile_community(request: Request) -> Response:
    """The catalog folder of a profile as a zip (only if it passes the catalog checks). It is a
    download: nothing is sent anywhere, and nothing comes from imported files or movements."""
    body = parse(CommunityBody, await read_body(request))
    services, actor, pid = sv(request), actor_of(request), path_id(request)
    translate = services.translations(principal_of(request).locale).gettext

    def work() -> Prepared:
        require_admin(actor)
        today = services.today()
        if body.tested_with > today.isoformat()[:7]:
            raise ApiError(400, "E_VALIDATION", extra={"fields": ["tested_with"]})
        with services.factory() as session:
            yaml_text = _profile(session, pid).yaml
            holders = [h.display_name for h in session.scalars(select(m.Holder))]
        try:
            return prepare(
                ImportProfile.from_yaml(yaml_text),
                Submission(body.institution, body.country, body.document, body.tested_with),
                today=today,
                workdir=services.tmp.tmp_dir,
                holder_names=holders,
            )
        except ManualSample as exc:
            raise ApiError(
                400,
                "E_COMMUNITY_MANUAL",
                extra={"problems": _manual_texts(exc.reasons, translate)},
            ) from None
        except CheckFailed as exc:
            found, fields = _check_texts(exc.problems, translate)
            raise ApiError(
                400, "E_COMMUNITY_CHECKS", extra={"problems": found, "fields": fields}
            ) from None

    prepared = await run(work)
    return Response(
        prepared.zip_bytes(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{prepared.zip_name()}"'},
    )
