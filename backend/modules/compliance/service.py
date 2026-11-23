"""Jurisdiction resolution, encrypted evidence and activation eligibility."""

import hashlib
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from uuid import UUID
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import func, select

from backend.application.common import branch_scope, now, owned, scoped
from backend.domain.rules import BusinessError
from backend.modules.compliance.catalog import (
    CATALOG,
    CATALOG_VERSIONS,
    PRIVACY_VERSION,
    TERMS_VERSION,
    applicable,
)
from backend.persistence import models as m
from backend.persistence.repositories import Repository
from backend.shared.settings import get_settings


def compliance_today():
    return now().astimezone(ZoneInfo("Asia/Kolkata")).date()


def cipher():
    raw = get_settings().compliance_encryption_key.get_secret_value()
    if not raw:
        raise BusinessError(
            "compliance_storage_unconfigured",
            "Private compliance storage needs an encryption key",
            503,
        )
    return Fernet(raw.encode())


def decode(dossier):
    if dossier is None:
        return {}
    try:
        return json.loads(cipher().decrypt(dossier.encrypted_values))
    except InvalidToken as exc:
        raise BusinessError(
            "compliance_key_unavailable", "Compliance encryption key is unavailable", 503
        ) from exc


def encode(values):
    return cipher().encrypt(json.dumps(values, sort_keys=True).encode())


async def subject(db, kind, subject_id):
    model = m.Pilot if kind == "partner" else m.Branch
    row = await Repository(db).require(model, subject_id)
    city = await Repository(db).require(m.City, row.city_id)
    country = await Repository(db).require(m.Country, city.country_id)
    owner_id = (
        row.user_id
        if kind == "partner"
        else (await db.get(m.Organization, row.organization_id)).owner_id
    )
    food = kind == "partner" or (await db.get(m.Brand, row.brand_id)).merchant_type == "food"
    return row, city, country, owner_id, food


async def authorise(db, actor, kind, subject_id, review=False):
    row, city, _, owner, _ = await subject(db, kind, subject_id)
    if kind == "partner":
        if review:
            await scoped(db, actor, "pilot.verify", city_id=city.id)
        else:
            owned(actor, row.user_id)
    else:
        await branch_scope(db, actor, row.id, "merchant.approve" if review else "merchant.write")
    if review and owner == UUID(actor.subject):
        raise BusinessError(
            "separation_of_duties", "A subject owner cannot verify their own compliance", 403
        )
    return row


async def dossier_for(db, kind, subject_id, lock=False, create=False):
    if lock or create:
        # Serialise an initial draft too, before optimistic version validation sees absence.
        await db.execute(
            select(
                func.pg_advisory_xact_lock(
                    func.hashtextextended(f"compliance:{kind}:{subject_id}", 0)
                )
            )
        )
    column = m.ComplianceDossier.pilot_id if kind == "partner" else m.ComplianceDossier.branch_id
    stmt = select(m.ComplianceDossier).where(column == subject_id)
    if lock:
        stmt = stmt.with_for_update()
    dossier = await db.scalar(stmt)
    if dossier is None and create:
        # Parent row lock serialises first-time creation and competing edits.
        await db.scalar(
            select(m.Pilot if kind == "partner" else m.Branch)
            .where((m.Pilot.id if kind == "partner" else m.Branch.id) == subject_id)
            .with_for_update()
        )
        dossier = await db.scalar(stmt)
        if dossier is None:
            dossier = m.ComplianceDossier(
                **{("pilot_id" if kind == "partner" else "branch_id"): subject_id},
                encrypted_values=encode({}),
            )
            db.add(dossier)
            await db.flush()
    return dossier


def validate_value(field, value, today):
    if value is None or value == "":
        return
    if not isinstance(value, str) or len(value) > 2000:
        raise ValueError("Use text up to 2000 characters")
    kind = field["kind"]
    patterns = {
        "phone": r"\+?[0-9]{10,15}",
        "pan": r"[A-Z]{5}[0-9]{4}[A-Z]",
        "gstin": r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]",
        "ifsc": r"[A-Z]{4}0[A-Z0-9]{6}",
        "account": r"[0-9]{6,24}",
        "last_four": r"[0-9]{4}",
        "fssai": r"[0-9]{14}",
        "postcode": r"[0-9]{6}",
        "email": r"[^\s@]+@[^\s@]+\.[^\s@]+",
    }
    if kind in patterns and not re.fullmatch(patterns[kind], value):
        raise ValueError("Invalid " + kind + " format")
    if kind == "select" and value not in field["options"]:
        raise ValueError("Choose an available option")
    if kind == "date":
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("Use a valid YYYY-MM-DD date") from exc
        if field["key"] in ("date_of_birth", "nominee_dob") and parsed > today:
            raise ValueError("Birth date cannot be in the future")
        if (
            field["key"] == "date_of_birth"
            and (today.year - parsed.year - ((today.month, today.day) < (parsed.month, parsed.day)))
            < 18
        ):
            raise ValueError("Quickbuddy requires delivery partners to be at least 18")
    if kind == "money":
        try:
            number = Decimal(value)
            if not number.is_finite() or number <= 0 or number > Decimal("1000000000"):
                raise ValueError("Enter a positive finite amount")
        except InvalidOperation as exc:
            raise ValueError("Enter a valid amount") from exc


async def rules_for(db, kind, city, values):
    """One information catalog and approval policy for every service location."""
    today = compliance_today()
    fields = []
    for original in CATALOG[kind]:
        field = dict(original)
        field["required"] = field["required"] and applicable(field["condition"], values, today)
        # Collect the full information set, including optional/conditional evidence.
        field["applicable"] = True
        field["requirement_scope"] = "common"
        field["basis"] = "quickbuddy_policy"
        fields.append(field)
    fingerprint = hashlib.sha256(
        json.dumps({"catalog": CATALOG_VERSIONS[kind], "policy": "common"}, sort_keys=True).encode()
    ).hexdigest()
    return fields, None, True, fingerprint, None


async def readiness(db, kind, subject_id, require_approval=True):
    row, city, country, _, food = await subject(db, kind, subject_id)
    if country.code != "IN" or not food:
        return {
            "applicable": False,
            "eligible": True,
            "issues": [],
            "fields": [],
            "values": {},
            "documents": [],
            "version": 0,
        }
    dossier = await dossier_for(db, kind, subject_id)
    values = decode(dossier)
    fields, _, _, fingerprint, _ = await rules_for(db, kind, city, values)
    documents = (
        (
            await db.scalars(
                select(m.ComplianceDocument).where(
                    m.ComplianceDocument.dossier_id == dossier.id,
                    m.ComplianceDocument.current.is_(True),
                )
            )
        ).all()
        if dossier
        else []
    )
    by_key = {d.field_key: d for d in documents}
    today, issues = compliance_today(), []
    for f in fields:
        key = f["key"]
        if not f["applicable"]:
            continue
        if f["kind"] == "document":
            doc = by_key.get(key)
            if f["required"] and not doc:
                issues.append({"field": key, "reason": "Required document is missing"})
            if doc:
                if doc.status != "verified":
                    issues.append(
                        {"field": key, "reason": "Document verification is pending or rejected"}
                    )
                if doc.valid_from and doc.valid_from > today:
                    issues.append({"field": key, "reason": "Document is not yet valid"})
                if doc.expires_on and doc.expires_on < today:
                    issues.append({"field": key, "reason": "Document has expired"})
                if f["validity_required"] and not doc.perpetual and not doc.expires_on:
                    issues.append({"field": key, "reason": "Document validity must be recorded"})
        else:
            value = values.get(key)
            if f["required"] and not value:
                issues.append({"field": key, "reason": "Required information is missing"})
            try:
                validate_value(f, value, today)
            except ValueError as exc:
                issues.append({"field": key, "reason": str(exc)})
            if value == "pending_assessment":
                issues.append(
                    {"field": key, "reason": "Applicability assessment must be completed"}
                )
    if kind == "restaurant":
        if values.get("fssai_status") not in (None, "", "active"):
            issues.append({"field": "fssai_status", "reason": "FSSAI authorisation must be active"})
        issued = values.get("fssai_issued_on")
        if issued and issued > today.isoformat():
            issues.append(
                {
                    "field": "fssai_issued_on",
                    "reason": "Certificate issue date cannot be in the future",
                }
            )
        evidence = by_key.get("fssai_document")
        if issued and evidence and evidence.expires_on and issued > evidence.expires_on.isoformat():
            issues.append(
                {
                    "field": "fssai_issued_on",
                    "reason": "Certificate issue date is after its recorded expiry",
                }
            )
    if kind == "partner":
        joining, leaving = values.get("joining_date"), values.get("leaving_date")
        if joining and joining > today.isoformat():
            issues.append({"field": "joining_date", "reason": "Engagement has not started"})
        if leaving and leaving <= today.isoformat():
            issues.append({"field": "leaving_date", "reason": "Engagement has ended"})
        if joining and leaving and leaving < joining:
            issues.append({"field": "leaving_date", "reason": "Leaving date precedes joining date"})
    if (
        not dossier
        or not dossier.consent_at
        or dossier.privacy_version != PRIVACY_VERSION
        or dossier.terms_version != TERMS_VERSION
    ):
        issues.append(
            {"field": "consent", "reason": "Privacy notice and agreement acceptance are required"}
        )
    if require_approval and (
        not dossier or dossier.status != "approved" or dossier.policy_fingerprint != fingerprint
    ):
        issues.append(
            {"field": "review", "reason": "Approval against the current requirements is required"}
        )
    return {
        "subject_id": row.id,
        "applicable": True,
        "eligible": not issues,
        "issues": issues,
        "fields": fields,
        "values": values,
        "documents": [
            {
                "id": d.id,
                "field_key": d.field_key,
                "filename": d.filename,
                "status": d.status,
                "valid_from": d.valid_from,
                "expires_on": d.expires_on,
                "perpetual": d.perpetual,
                "review_reason": d.review_reason,
                "verification_method": d.verification_method,
                "reviewed_at": d.reviewed_at,
            }
            for d in documents
        ],
        "dossier_id": dossier.id if dossier else None,
        "version": dossier.version if dossier else 0,
        "approved_at": dossier.approved_at if dossier else None,
        "approved_by": dossier.approved_by if dossier else None,
        "status": dossier.status if dossier else "not_started",
        "review_reason": dossier.review_reason if dossier else None,
        "city_id": city.id,
        "city_name": city.name,
        "requirement_mode": "common",
        "state_code": None,
        "authority_code": None,
        "policy_revision": None,
        "fingerprint": fingerprint,
        "notices_accepted": bool(
            dossier
            and dossier.consent_at
            and dossier.privacy_version == PRIVACY_VERSION
            and dossier.terms_version == TERMS_VERSION
        ),
        "privacy_version": "compliance-privacy-v1",
        "terms_version": "partner-merchant-terms-v1",
    }


async def ensure_approved(db, kind, subject_id):
    result = await readiness(db, kind, subject_id)
    if not result["eligible"]:
        raise BusinessError(
            "compliance_required",
            "Compliance approval is required: "
            + "; ".join(f"{i['field']}: {i['reason']}" for i in result["issues"][:5]),
            409,
        )


async def invalidate(db, dossier):
    dossier.status, dossier.approved_by, dossier.approved_at = "draft", None, None
    dossier.version += 1
    if dossier.pilot_id:
        pilot = await db.get(m.Pilot, dossier.pilot_id)
        pilot.verified = pilot.available = False
        if pilot.state not in ("assigned", "offer_pending", "suspended"):
            pilot.state = "offline"
    else:
        branch = await db.get(m.Branch, dossier.branch_id)
        branch.accepting_orders = False
        if branch.status == "approved":
            branch.status = "pending"
        branch.version += 1


async def revalidate_active(db, limit=50):
    rows = (
        await db.scalars(
            select(m.ComplianceDossier)
            .where(m.ComplianceDossier.status == "approved")
            .order_by(m.ComplianceDossier.updated_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    ).all()
    blocked = 0
    for d in rows:
        if not (
            await readiness(
                db, "partner" if d.pilot_id else "restaurant", d.pilot_id or d.branch_id
            )
        )["eligible"]:
            await invalidate(db, d)
            blocked += 1
        # Rotate through the active population rather than repeatedly checking the oldest rows.
        d.updated_at = now()
    return blocked
