"""Private owner submission and staff verification API; no automatic legal certification."""

import base64
import binascii
import hashlib
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import Field, field_validator, model_validator
from sqlalchemy import select

from backend.api.v1.dependencies import DB, Actor
from backend.api.v1.schemas import Input
from backend.application.common import add, audit, now, scoped
from backend.domain.rules import BusinessError
from backend.modules.compliance import service as c
from backend.modules.compliance.catalog import (
    CATALOG,
    PRIVACY_VERSION,
    STATE_CODES,
    STATE_NAMES,
    TERMS_VERSION,
)
from backend.persistence import models as m
from backend.persistence.foundations import FOUNDATION_MODELS as F
from backend.persistence.repositories import Repository

router = APIRouter(prefix="/api/v1/compliance", tags=["Compliance"])
Kind = Literal["partner", "restaurant"]


class SaveIn(Input):
    expected_version: int = Field(ge=0)
    values: dict[str, str] = Field(max_length=100)
    accept_notices: bool = False
    privacy_version: str | None = None
    terms_version: str | None = None


class DocumentIn(Input):
    expected_version: int = Field(ge=0)
    field_key: str = Field(max_length=80)
    filename: str = Field(min_length=1, max_length=150, pattern=r"^[^/\\]+$")
    content_type: Literal["application/pdf", "image/jpeg", "image/png", "video/mp4"]
    content_base64: str = Field(min_length=4, max_length=5592408)
    valid_from: date | None = None
    expires_on: date | None = None
    perpetual: bool = False
    masked_identity_confirmed: bool = False

    @model_validator(mode="after")
    def period(self):
        if self.perpetual and self.expires_on:
            raise ValueError("Perpetual evidence cannot also have an expiry date")
        if self.valid_from and self.expires_on and self.valid_from > self.expires_on:
            raise ValueError("Validity start must precede expiry")
        return self


class DecisionIn(Input):
    expected_version: int = Field(ge=1)
    decision: Literal["verified", "rejected", "approved", "changes_requested"]
    reason: str = Field(min_length=5, max_length=1000)
    verification_method: (
        Literal["official_portal", "issuer_confirmation", "manual_original_review"] | None
    ) = None
    verification_reference: str | None = Field(default=None, max_length=300)


class VersionIn(Input):
    expected_version: int = Field(ge=0)


class CityPolicyIn(Input):
    expected_revision: int = Field(ge=0)
    state_code: str
    authority_code: Literal["AP_ULB", "TS_GHMC", "TS_ULB", "DL_MCD", "DL_NDMC", "DL_OTHER", "OTHER"]
    additional_required: dict[Kind, list[str]] = Field(default_factory=dict)
    legal_review_reference: str = Field(min_length=10, max_length=1000)
    source_urls: list[str] = Field(min_length=1, max_length=10)
    effective_from: date
    review_due_on: date
    published: bool = False

    @field_validator("state_code")
    @classmethod
    def state(cls, value):
        value = value.upper().removeprefix("IN-")
        if value not in STATE_CODES:
            raise ValueError("Use a recognised Indian state/UT code")
        return value

    @field_validator("source_urls")
    @classmethod
    def urls(cls, values):
        if any(not v.startswith("https://") or len(v) > 1000 for v in values):
            raise ValueError("Use HTTPS authority source URLs")
        return values

    @model_validator(mode="after")
    def rules(self):
        if self.review_due_on > self.effective_from + timedelta(days=366):
            raise ValueError("Quickbuddy requires a jurisdiction policy review at least annually")
        if self.review_due_on < self.effective_from:
            raise ValueError("Policy review date must follow the effective date")
        if self.state_code in ("AP", "TS", "DL"):
            if not self.authority_code.startswith(self.state_code + "_"):
                raise ValueError("Authority and state do not match")
        elif self.authority_code != "OTHER":
            raise ValueError("Use OTHER for this state's local authority")
        for kind, keys in self.additional_required.items():
            if "aadhaar_last_four" in keys:
                raise ValueError(
                    "Aadhaar cannot be made mandatory for ordinary identity verification"
                )
            available = {f["key"] for f in CATALOG[kind]}
            if len(keys) > 100 or len(set(keys)) != len(keys) or not set(keys) <= available:
                raise ValueError("Choose unique known compliance field keys")
        return self


async def subject_id(db, actor, kind, key):
    if kind == "partner" and key == "me":
        pilot = await db.scalar(select(m.Pilot).where(m.Pilot.user_id == UUID(actor.subject)))
        if not pilot:
            raise BusinessError("pilot_profile_required", "Create a partner profile first", 403)
        return pilot.id
    try:
        return UUID(key)
    except ValueError as exc:
        raise BusinessError("invalid_subject", "Use a valid subject ID", 422) from exc


def check_version(dossier, expected):
    actual = dossier.version if dossier else 0
    if actual != expected:
        raise BusinessError(
            "version_conflict", "Compliance record changed; reload before continuing", 409
        )


async def entry(db, actor, kind, key, review=False):
    ident = await subject_id(db, actor, kind, key)
    await c.authorise(db, actor, kind, ident, review)
    return ident


@router.get("/catalog")
async def catalog(actor: Actor):
    return {
        "state_names": STATE_NAMES,
        "requirement_mode": "common",
        "fields": {
            kind: [
                dict(field, basis="quickbuddy_policy", requirement_scope="common")
                for field in fields
            ]
            for kind, fields in CATALOG.items()
        },
        "privacy_version": PRIVACY_VERSION,
        "terms_version": TERMS_VERSION,
    }


@router.get("/cities/{city_id}/policy")
async def city_policy(city_id: UUID, actor: Actor, db: DB):
    await scoped(db, actor, "merchant.approve")
    city = await Repository(db).require(m.City, city_id)
    policy = await db.scalar(
        select(m.ComplianceCityPolicy).where(m.ComplianceCityPolicy.city_id == city_id)
    )
    return {
        "city_id": city.id,
        "city_name": city.name,
        "revision": policy.revision if policy else 0,
        "policy": {
            key: getattr(policy, key)
            for key in CityPolicyIn.model_fields
            if key != "expected_revision"
        }
        if policy
        else None,
    }


@router.post("/cities/{city_id}/policy")
async def publish_city_policy(
    city_id: UUID, body: CityPolicyIn, actor: Actor, request: Request, db: DB
):
    await scoped(db, actor, "merchant.approve")
    city = await Repository(db).require(m.City, city_id, lock=True)
    country = await db.get(m.Country, city.country_id)
    if country.code != "IN":
        raise BusinessError("wrong_country", "This policy catalog covers India", 422)
    policy = await db.scalar(
        select(m.ComplianceCityPolicy)
        .where(m.ComplianceCityPolicy.city_id == city_id)
        .with_for_update()
    )
    if (policy.revision if policy else 0) != body.expected_revision:
        raise BusinessError("version_conflict", "City policy changed; reload first", 409)
    State = F["geo.states_provinces"]
    state = await db.scalar(
        select(State).where(
            State.country_id == city.country_id,
            State.code.in_([body.state_code, "IN-" + body.state_code]),
        )
    )
    if state is None:
        state = await add(
            db,
            State,
            country_id=city.country_id,
            code=body.state_code,
            name=STATE_NAMES[body.state_code],
        )
    city.state_province_id = state.id
    values = body.model_dump(exclude={"expected_revision"})
    if policy is None:
        policy = await add(
            db,
            m.ComplianceCityPolicy,
            city_id=city.id,
            reviewed_by=UUID(actor.subject),
            revision=1,
            **values,
        )
    else:
        for key, value in values.items():
            setattr(policy, key, value)
        policy.revision += 1
        policy.reviewed_by = UUID(actor.subject)
    await add(
        db,
        m.ComplianceReview,
        city_id=city.id,
        reviewer_id=UUID(actor.subject),
        action="city_policy_published" if body.published else "city_policy_draft",
        version=policy.revision,
        reason=body.legal_review_reference,
    )
    await audit(
        db,
        actor,
        "compliance.city_policy",
        city.id,
        request.state.request_id,
        version=policy.revision,
        current="published" if body.published else "draft",
    )
    return {"revision": policy.revision}


@router.get("/review-queue")
async def review_queue(
    actor: Actor,
    db: DB,
    kind: Kind = "restaurant",
    city_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
):
    await scoped(
        db, actor, "merchant.approve" if kind == "restaurant" else "pilot.verify", city_id=city_id
    )
    Subject = m.Pilot if kind == "partner" else m.Branch
    key = m.ComplianceDossier.pilot_id if kind == "partner" else m.ComplianceDossier.branch_id
    stmt = select(m.ComplianceDossier, Subject.id, Subject.city_id).join(Subject, Subject.id == key)
    if city_id:
        stmt = stmt.where(Subject.city_id == city_id)
    rows = (
        await db.execute(stmt.order_by(m.ComplianceDossier.updated_at.desc()).limit(limit))
    ).all()
    return {
        "items": [
            {
                "id": dossier.id,
                "subject_id": ident,
                "kind": kind,
                "city_id": city,
                "status": dossier.status,
                "version": dossier.version,
                "updated_at": dossier.updated_at,
            }
            for dossier, ident, city in rows
        ]
    }


@router.get("/{kind}/{key}")
async def owner_profile(kind: Kind, key: str, actor: Actor, db: DB):
    ident = await entry(db, actor, kind, key)
    return await c.readiness(db, kind, ident)


@router.get("/{kind}/{key}/review")
async def review_profile(kind: Kind, key: str, actor: Actor, db: DB):
    ident = await entry(db, actor, kind, key, review=True)
    result = await c.readiness(db, kind, ident)
    if result.get("dossier_id"):
        rows = (
            await db.scalars(
                select(m.ComplianceReview)
                .where(m.ComplianceReview.dossier_id == result["dossier_id"])
                .order_by(m.ComplianceReview.created_at.desc())
                .limit(100)
            )
        ).all()
        result["review_history"] = [
            {
                "action": r.action,
                "version": r.version,
                "reason": r.reason,
                "reviewer_id": r.reviewer_id,
                "created_at": r.created_at,
            }
            for r in rows
        ]
    return result


@router.post("/{kind}/{key}/data")
async def save_profile(kind: Kind, key: str, body: SaveIn, actor: Actor, request: Request, db: DB):
    ident = await entry(db, actor, kind, key)
    if kind == "partner" and (await db.get(m.Pilot, ident)).state in ("assigned", "offer_pending"):
        raise BusinessError(
            "pilot_busy", "Finish active delivery work before editing compliance", 409
        )
    dossier = await c.dossier_for(db, kind, ident, lock=True)
    check_version(dossier, body.expected_version)
    fields = {f["key"]: f for f in CATALOG[kind] if f["kind"] != "document"}
    if not set(body.values) <= fields.keys():
        raise BusinessError(
            "invalid_fields",
            "Unknown fields or document references cannot be submitted as profile data",
            422,
        )
    values = {k: v.strip() for k, v in body.values.items()}
    for name, value in values.items():
        try:
            c.validate_value(fields[name], value, c.compliance_today())
        except ValueError as exc:
            raise BusinessError("invalid_compliance_field", name + ": " + str(exc), 422) from exc
    if body.accept_notices and (
        body.privacy_version != PRIVACY_VERSION or body.terms_version != TERMS_VERSION
    ):
        raise BusinessError("notice_version", "Accept the current notices", 409)
    if dossier is None:
        dossier = await c.dossier_for(db, kind, ident, lock=True, create=True)
    previous = c.decode(dossier)
    changed = {key for key in set(previous) | set(values) if previous.get(key) != values.get(key)}
    matching = {
        "bank_proof": {"bank_holder", "bank_account", "bank_ifsc"},
        "identity_document": {"identity_type", "full_name", "date_of_birth", "address"},
        "fssai_document": {
            "fssai_number",
            "fssai_activities",
            "legal_name",
            "operating_address",
            "fssai_authorisation_type",
            "fssai_holder_name",
            "fssai_premises_address",
            "fssai_issuing_authority",
            "fssai_issued_on",
            "fssai_status",
            "fssai_modification_reference",
        },
        "accident_policy": {
            "insurer",
            "policy_number",
            "insured_member_id",
            "coverage_amount",
            "coverage_scope",
            "nominee_name",
            "nominee_relationship",
            "nominee_dob",
        },
        "gst_certificate": {"gst_status", "gstin", "pan"},
        "government_registration_ack": {"government_worker_id", "full_name", "date_of_birth"},
        "engagement_agreement": {"worker_type", "joining_date", "full_name"},
        "signatory_identity": {"authorised_signatory", "entity_type"},
        "signatory_authorisation": {"authorised_signatory", "entity_type"},
    }
    for key in (
        "vehicle_rc",
        "motor_insurance",
        "puc",
        "driving_licence",
        "vehicle_permission",
        "vehicle_exemption",
    ):
        matching[key] = {
            "vehicle_mode",
            "vehicle_number",
            "vehicle_fuel",
            "vehicle_ownership",
            "full_name",
        }
    await c.invalidate(db, dossier)
    for document in (
        await db.scalars(
            select(m.ComplianceDocument).where(
                m.ComplianceDocument.dossier_id == dossier.id,
                m.ComplianceDocument.current.is_(True),
                m.ComplianceDocument.status == "verified",
            )
        )
    ).all():
        if changed & matching.get(document.field_key, set()):
            document.status = "pending"
            document.review_reason = (
                "Related profile information changed; evidence matching requires review"
            )
    dossier.encrypted_values = c.encode(values)
    if body.accept_notices:
        if (
            not dossier.consent_at
            or dossier.privacy_version != PRIVACY_VERSION
            or dossier.terms_version != TERMS_VERSION
        ):
            await add(
                db,
                m.ComplianceReview,
                dossier_id=dossier.id,
                reviewer_id=UUID(actor.subject),
                action="notice_accepted",
                version=dossier.version,
                reason=PRIVACY_VERSION + " / " + TERMS_VERSION,
            )
        dossier.consent_at, dossier.privacy_version, dossier.terms_version = (
            now(),
            PRIVACY_VERSION,
            TERMS_VERSION,
        )
    await audit(
        db,
        actor,
        "compliance.profile_saved",
        dossier.id,
        request.state.request_id,
        version=dossier.version,
    )
    return {"version": dossier.version}


@router.post("/{kind}/{key}/documents")
async def upload_document(
    kind: Kind, key: str, body: DocumentIn, actor: Actor, request: Request, db: DB
):
    from backend.api.v1.routes import actor_budget

    await actor_budget(request, actor, "compliance-document-upload", 20)
    ident = await entry(db, actor, kind, key)
    if kind == "partner" and (await db.get(m.Pilot, ident)).state in ("assigned", "offer_pending"):
        raise BusinessError(
            "pilot_busy", "Finish active delivery work before editing compliance", 409
        )
    dossier = await c.dossier_for(db, kind, ident, lock=True)
    check_version(dossier, body.expected_version)
    field = next(
        (f for f in CATALOG[kind] if f["key"] == body.field_key and f["kind"] == "document"), None
    )
    if not field:
        raise BusinessError("invalid_document_field", "Choose a known document field", 422)
    if body.perpetual and body.field_key != "fssai_document":
        raise BusinessError(
            "invalid_validity", "Only FSSAI authorisation supports perpetual validity", 422
        )
    if (
        body.field_key in ("identity_document", "signatory_identity")
        and not body.masked_identity_confirmed
    ):
        raise BusinessError(
            "identity_redaction_required",
            "Confirm that any Aadhaar number is irretrievably masked",
            422,
        )
    if body.content_type == "video/mp4" and body.field_key != "selfie_video":
        raise BusinessError(
            "invalid_document_type", "Video is permitted only for the optional selfie", 422
        )
    try:
        content = base64.b64decode(body.content_base64, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise BusinessError("invalid_file", "Invalid base64 document", 422) from exc
    signatures = {
        "application/pdf": content.startswith(b"%PDF-"),
        "image/jpeg": content.startswith(b"\xff\xd8\xff"),
        "image/png": content.startswith(b"\x89PNG\r\n\x1a\n"),
        "video/mp4": len(content) > 12 and content[4:8] == b"ftyp",
    }
    if not content or len(content) > 4 * 1024 * 1024 or not signatures[body.content_type]:
        raise BusinessError(
            "invalid_file", "Use a genuine PDF, JPEG, PNG or permitted MP4 up to 4 MiB", 422
        )
    if dossier is None:
        dossier = await c.dossier_for(db, kind, ident, lock=True, create=True)
    old = (
        await db.scalars(
            select(m.ComplianceDocument).where(
                m.ComplianceDocument.dossier_id == dossier.id,
                m.ComplianceDocument.field_key == body.field_key,
                m.ComplianceDocument.current.is_(True),
            )
        )
    ).all()
    for d in old:
        d.current = False
    await db.flush()
    doc = await add(
        db,
        m.ComplianceDocument,
        dossier_id=dossier.id,
        field_key=body.field_key,
        filename=body.field_key
        + {
            "application/pdf": ".pdf",
            "image/jpeg": ".jpg",
            "image/png": ".png",
            "video/mp4": ".mp4",
        }[body.content_type],
        content_type=body.content_type,
        sha256=hashlib.sha256(content).hexdigest(),
        encrypted_content=c.cipher().encrypt(content),
        uploaded_by=UUID(actor.subject),
        valid_from=body.valid_from,
        expires_on=body.expires_on,
        perpetual=body.perpetual,
    )
    await c.invalidate(db, dossier)
    await audit(
        db,
        actor,
        "compliance.document_uploaded",
        doc.id,
        request.state.request_id,
        version=dossier.version,
    )
    return {"id": doc.id, "version": dossier.version, "status": "pending"}


async def document_access(db, actor, document_id, review=False):
    doc = await Repository(db).require(m.ComplianceDocument, document_id)
    dossier = await Repository(db).require(m.ComplianceDossier, doc.dossier_id, lock=True)
    kind, ident = (
        ("partner", dossier.pilot_id) if dossier.pilot_id else ("restaurant", dossier.branch_id)
    )
    if review:
        await c.authorise(db, actor, kind, ident, review=True)
    else:
        try:
            await c.authorise(db, actor, kind, ident)
        except BusinessError as exc:
            if exc.code != "forbidden":
                raise
            await c.authorise(db, actor, kind, ident, review=True)
    return doc, dossier, kind, ident


@router.post("/documents/{document_id}/withdraw")
async def withdraw_document(document_id: UUID, body: VersionIn, actor: Actor, db: DB):
    doc = await Repository(db).require(m.ComplianceDocument, document_id)
    dossier = await Repository(db).require(m.ComplianceDossier, doc.dossier_id, lock=True)
    kind, ident = (
        ("partner", dossier.pilot_id) if dossier.pilot_id else ("restaurant", dossier.branch_id)
    )
    await c.authorise(db, actor, kind, ident)
    if kind == "partner" and (await db.get(m.Pilot, ident)).state in ("assigned", "offer_pending"):
        raise BusinessError(
            "pilot_busy", "Finish active delivery work before withdrawing evidence", 409
        )
    check_version(dossier, body.expected_version)
    doc.current = False
    await c.invalidate(db, dossier)
    await add(
        db,
        m.ComplianceReview,
        dossier_id=dossier.id,
        document_id=doc.id,
        reviewer_id=UUID(actor.subject),
        action="withdrawn",
        version=dossier.version,
        reason="Subject withdrew current evidence; retained under restricted audit retention",
    )
    return {"version": dossier.version}


@router.get("/documents/{document_id}/content")
async def download_document(document_id: UUID, actor: Actor, request: Request, db: DB):
    doc, dossier, _, _ = await document_access(db, actor, document_id)
    await audit(
        db,
        actor,
        "compliance.document_viewed",
        doc.id,
        request.state.request_id,
        version=dossier.version,
    )
    await db.refresh(doc, ["encrypted_content"])
    return Response(
        c.cipher().decrypt(doc.encrypted_content),
        media_type=doc.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{doc.filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
        },
    )


@router.post("/documents/{document_id}/decision")
async def review_document(
    document_id: UUID, body: DecisionIn, actor: Actor, request: Request, db: DB
):
    doc, dossier, kind, ident = await document_access(db, actor, document_id, review=True)
    check_version(dossier, body.expected_version)
    if not doc.current:
        raise BusinessError("superseded_document", "Review the latest document", 409)
    if doc.uploaded_by == UUID(actor.subject):
        raise BusinessError(
            "separation_of_duties", "An uploader cannot verify their own document", 403
        )
    if body.decision not in ("verified", "rejected"):
        raise BusinessError("invalid_decision", "Use verified or rejected for documents", 422)
    if body.decision == "verified" and (
        not body.verification_method or not body.verification_reference
    ):
        raise BusinessError(
            "verification_evidence_required",
            "Record verification method and issuer/portal evidence reference",
            422,
        )
    doc.status, doc.review_reason = body.decision, body.reason
    doc.reviewed_by, doc.reviewed_at = UUID(actor.subject), now()
    doc.verification_method, doc.verification_reference = (
        body.verification_method,
        body.verification_reference,
    )
    previous_status = dossier.status
    await c.invalidate(db, dossier)
    if previous_status == "submitted" and body.decision == "verified":
        dossier.status = "submitted"
    if body.decision == "rejected":
        dossier.status = "changes_requested"
    await add(
        db,
        m.ComplianceReview,
        dossier_id=dossier.id,
        document_id=doc.id,
        reviewer_id=UUID(actor.subject),
        action=body.decision,
        version=dossier.version,
        reason=body.reason,
    )
    await audit(
        db,
        actor,
        "compliance.document_reviewed",
        doc.id,
        request.state.request_id,
        version=dossier.version,
        decision=body.decision,
    )
    return {"version": dossier.version}


@router.post("/{kind}/{key}/submit")
async def submit_profile(kind: Kind, key: str, body: VersionIn, actor: Actor, db: DB):
    ident = await entry(db, actor, kind, key)
    dossier = await c.dossier_for(db, kind, ident, lock=True)
    check_version(dossier, body.expected_version)
    if not dossier:
        raise BusinessError("profile_required", "Save profile information first", 409)
    result = await c.readiness(db, kind, ident, require_approval=False)
    blocking = [
        i for i in result["issues"] if i["reason"] != "Document verification is pending or rejected"
    ]
    if blocking:
        raise BusinessError(
            "compliance_incomplete",
            "; ".join(i["field"] + ": " + i["reason"] for i in blocking[:8]),
            409,
        )
    dossier.status, dossier.submitted_by = "submitted", UUID(actor.subject)
    dossier.version += 1
    return {"version": dossier.version}


@router.post("/{kind}/{key}/decision")
async def decide_profile(
    kind: Kind, key: str, body: DecisionIn, actor: Actor, request: Request, db: DB
):
    ident = await entry(db, actor, kind, key, review=True)
    dossier = await c.dossier_for(db, kind, ident, lock=True)
    check_version(dossier, body.expected_version)
    if not dossier:
        raise BusinessError("profile_required", "Compliance profile is missing", 409)
    if dossier.submitted_by == UUID(actor.subject):
        raise BusinessError(
            "separation_of_duties", "A submitter cannot approve their own profile", 403
        )
    if body.decision not in ("approved", "changes_requested"):
        raise BusinessError(
            "invalid_decision", "Use approved or changes_requested for profiles", 422
        )
    if body.decision == "approved":
        if dossier.status != "submitted":
            raise BusinessError(
                "submission_required",
                "Partner must submit the current profile for final approval",
                409,
            )
        result = await c.readiness(db, kind, ident, require_approval=False)
        if result["issues"]:
            raise BusinessError(
                "compliance_incomplete",
                "; ".join(i["field"] + ": " + i["reason"] for i in result["issues"][:8]),
                409,
            )
        dossier.status, dossier.approved_by, dossier.approved_at = (
            "approved",
            UUID(actor.subject),
            now(),
        )
        dossier.policy_fingerprint = result["fingerprint"]
        if kind == "partner":
            pilot = await db.get(m.Pilot, ident)
            pilot.verified = pilot.state != "suspended"
        else:
            branch = await db.get(m.Branch, ident)
            if branch.status != "suspended":
                branch.status = "approved"
            branch.accepting_orders = False
            branch.version += 1
    else:
        await c.invalidate(db, dossier)
        dossier.status = "changes_requested"
    dossier.review_reason = body.reason
    dossier.version += 1
    await add(
        db,
        m.ComplianceReview,
        dossier_id=dossier.id,
        reviewer_id=UUID(actor.subject),
        action=body.decision,
        version=dossier.version,
        reason=body.reason,
    )
    await audit(
        db,
        actor,
        "compliance.profile_reviewed",
        dossier.id,
        request.state.request_id,
        version=dossier.version,
        decision=body.decision,
    )
    return {"version": dossier.version, "status": dossier.status}


@router.get("/restaurant/{branch_id}/public")
async def public_restaurant_compliance(branch_id: UUID, actor: Actor, db: DB):
    result = await c.readiness(db, "restaurant", branch_id)
    if not result["applicable"]:
        return {"applicable": False, "available": False}
    if not result["eligible"]:
        return {"applicable": True, "available": False}
    allowed = (
        "legal_name",
        "trading_name",
        "operating_address",
        "fssai_number",
        "fssai_activities",
        "fssai_authorisation_type",
        "fssai_holder_name",
        "fssai_premises_address",
        "fssai_issuing_authority",
        "fssai_issued_on",
        "customer_care_phone",
        "customer_care_email",
        "grievance_contact",
        "refund_terms",
    )
    evidence = next(d for d in result["documents"] if d["field_key"] == "fssai_document")
    return {
        "fssai_valid_from": evidence["valid_from"],
        "fssai_expires_on": evidence["expires_on"],
        "fssai_perpetual": evidence["perpetual"],
        "fssai_verified_on": evidence["reviewed_at"],
        "fssai_verification_method": evidence["verification_method"],
        "applicable": True,
        "available": True,
        **{key: result["values"].get(key) for key in allowed},
    }
