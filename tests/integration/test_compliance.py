"""India onboarding, jurisdiction precedence, private evidence and approval gates."""

import base64
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select

from backend.application.common import add
from backend.modules.compliance import service as c
from backend.modules.compliance.catalog import CATALOG, PRIVACY_VERSION, TERMS_VERSION
from backend.persistence import models as m
from tests.integration.helpers import user, world


async def indian_world(client, app):
    state = await world(client, app, 1)
    async with app.state.sessions.begin() as db:
        country = await db.scalar(select(m.Country).where(m.Country.code == "IN"))
        if country is None:
            country = await add(db, m.Country, code="IN", name="India")
        city = await db.get(m.City, UUID(state["city"]["id"]))
        city.country_id = country.id
    return state


async def policy(client, state, code="AP", authority="AP_ULB", revision=0, extras=None):
    today = c.compliance_today()
    response = await client.post(
        f"/api/v1/compliance/cities/{state['city']['id']}/policy",
        headers=state["admin"]["headers"],
        json={
            "expected_revision": revision,
            "state_code": code,
            "authority_code": authority,
            "additional_required": extras or {},
            "legal_review_reference": "Synthetic local legal assessment for integration test",
            "source_urls": ["https://example.gov.in/synthetic-test"],
            "effective_from": str(today),
            "review_due_on": str(today + timedelta(days=365)),
            "published": True,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def values(kind):
    result = {}
    for f in CATALOG[kind]:
        key, typ = f["key"], f["kind"]
        if typ == "document":
            continue
        result[key] = {
            "date": "1990-01-01",
            "phone": "9876543210",
            "pan": "ABCDE1234F",
            "gstin": "37ABCDE1234F1Z5",
            "ifsc": "ABCD0123456",
            "account": "1234567890",
            "last_four": "1234",
            "fssai": "12345678901234",
            "postcode": "520001",
            "email": "synthetic@example.test",
            "money": "500000",
        }.get(typ, "Synthetic test information")
        if typ == "select":
            result[key] = f["options"][0]
    result.update(gst_status="not_registered")
    if kind == "partner":
        result.update(
            vehicle_mode="cycle",
            joining_date=str(c.compliance_today()),
            leaving_date="",
            nominee_dob="1990-01-01",
        )
    else:
        result.update(fire_applicability="not_required", pollution_applicability="not_required")
    return result


async def fill(client, base, owner, admin, kind):
    response = await client.post(
        base + "/data",
        headers=owner["headers"],
        json={
            "expected_version": 0,
            "values": values(kind),
            "accept_notices": True,
            "privacy_version": PRIVACY_VERSION,
            "terms_version": TERMS_VERSION,
        },
    )
    assert response.status_code == 200, response.text
    profile = (await client.get(base, headers=owner["headers"])).json()
    version = profile["version"]
    for f in profile["fields"]:
        if f["kind"] != "document" or not f["required"]:
            continue
        perpetual = f["key"] == "fssai_document"
        document = await client.post(
            base + "/documents",
            headers=owner["headers"],
            json={
                "expected_version": version,
                "field_key": f["key"],
                "filename": "synthetic.pdf",
                "content_type": "application/pdf",
                "content_base64": base64.b64encode(
                    b"%PDF-1.4\nSynthetic integration evidence\n%%EOF"
                ).decode(),
                "perpetual": perpetual,
                "expires_on": None
                if perpetual
                else str(c.compliance_today() + timedelta(days=365)),
                "masked_identity_confirmed": True,
            },
        )
        assert document.status_code == 200, document.text
        version = document.json()["version"]
    submitted = await client.post(
        base + "/submit", headers=owner["headers"], json={"expected_version": version}
    )
    assert submitted.status_code == 200, submitted.text
    profile = (await client.get(base, headers=owner["headers"])).json()
    version = profile["version"]
    for document in profile["documents"]:
        response = await client.post(
            f"/api/v1/compliance/documents/{document['id']}/decision",
            headers=admin["headers"],
            json={
                "expected_version": version,
                "decision": "verified",
                "reason": "Synthetic issuer verification",
                "verification_method": "official_portal",
                "verification_reference": "Synthetic test authority reference",
            },
        )
        assert response.status_code == 200, response.text
        version = response.json()["version"]
    review_base = base.replace("/me", "/" + profile["subject_id"])
    approval = await client.post(
        review_base + "/decision",
        headers=admin["headers"],
        json={
            "expected_version": version,
            "decision": "approved",
            "reason": "Synthetic complete profile assessment",
        },
    )
    assert approval.status_code == 200, approval.text
    return (await client.get(base, headers=owner["headers"])).json()


async def test_common_restaurant_requirements_private_evidence_and_legacy_policy_independence(api):
    client, app = api
    state = await indian_world(client, app)
    branch = state["shops"][0]["branch"]
    owner = state["shops"][0]["merchant"]
    base = f"/api/v1/compliance/restaurant/{branch['id']}"
    initial = await client.get(base, headers=owner["headers"])
    assert initial.status_code == 200, initial.text
    assert not any(i["field"] == "jurisdiction" for i in initial.json()["issues"])
    assert initial.json()["requirement_mode"] == "common"
    approved = await fill(client, base, owner, state["admin"], "restaurant")
    assert approved["eligible"] and approved["status"] == "approved"
    assert next(d for d in approved["documents"] if d["field_key"] == "fssai_document")["perpetual"]
    public = await client.get(base + "/public", headers=state["customer"]["headers"])
    assert public.status_code == 200 and public.json()["available"]
    assert public.json()["fssai_authorisation_type"] == "registration"
    assert public.json()["fssai_perpetual"] is True
    assert public.json()["fssai_verified_on"] is not None
    assert public.json()["fssai_verification_method"] == "official_portal"
    assert "fssai_modification_reference" not in public.json()

    assert "bank_account" not in public.json() and "pan" not in public.json()
    doc = approved["documents"][0]
    denied = await client.get(
        f"/api/v1/compliance/documents/{doc['id']}/content", headers=state["customer"]["headers"]
    )
    assert denied.status_code == 403
    download = await client.get(
        f"/api/v1/compliance/documents/{doc['id']}/content", headers=owner["headers"]
    )
    assert download.status_code == 200 and download.content.startswith(b"%PDF-")
    assert download.headers["cache-control"] == "no-store"
    assert '.pdf"' in download.headers["content-disposition"]
    async with app.state.sessions.begin() as db:
        dossier = await db.get(m.ComplianceDossier, UUID(approved["dossier_id"]))
        assert b"ABCDE1234F" not in dossier.encrypted_values
        evidence = await db.get(m.ComplianceDocument, UUID(doc["id"]))
        await db.refresh(evidence, ["encrypted_content"])
        assert b"%PDF-" not in evidence.encrypted_content
    await policy(client, state, revision=1, extras={"restaurant": ["local_clearance"]})
    changed = (await client.get(base, headers=owner["headers"])).json()
    assert changed["eligible"]
    assert changed["fingerprint"] == approved["fingerprint"]
    async with app.state.sessions.begin() as db:
        await c.revalidate_active(db)
        assert (await db.get(m.Branch, UUID(branch["id"]))).status == "approved"


async def test_common_catalog_is_identical_without_state_or_city_policy(api):
    client, app = api
    state = await indian_world(client, app)
    owner = state["shops"][0]["merchant"]
    base = f"/api/v1/compliance/restaurant/{state['shops'][0]['branch']['id']}"
    original = (await client.get(base, headers=owner["headers"])).json()
    for revision, (code, authority) in enumerate(
        (("AP", "AP_ULB"), ("TS", "TS_GHMC"), ("DL", "DL_MCD"))
    ):
        await policy(client, state, code, authority, revision=revision)
        current = (await client.get(base, headers=owner["headers"])).json()
        assert current["fields"] == original["fields"]
        assert current["fingerprint"] == original["fingerprint"]
        assert all(
            f["applicable"] and f["requirement_scope"] == "common" for f in current["fields"]
        )
        assert {f["key"] for f in current["fields"]} == {f["key"] for f in CATALOG["restaurant"]}


async def test_partner_identity_alternatives_approval_and_expiry(api):
    client, app = api
    state = await indian_world(client, app)
    await policy(client, state, "TS", "TS_GHMC")
    partner = await user(client, app)
    created = await client.post(
        "/api/v1/pilots", headers=partner["headers"], json={"city_id": state["city"]["id"]}
    )
    assert created.status_code == 201, created.text
    base = "/api/v1/compliance/partner/me"
    approved = await fill(client, base, partner, state["admin"], "partner")
    assert approved["eligible"]
    fields = {f["key"]: f for f in approved["fields"]}
    assert not fields["aadhaar_last_four"]["required"] and not fields["selfie_video"]["required"]
    assert not fields["driving_licence"]["required"]  # Cycle delivery.
    policy_doc = next(d for d in approved["documents"] if d["field_key"] == "accident_policy")
    async with app.state.sessions.begin() as db:
        doc = await db.get(m.ComplianceDocument, UUID(policy_doc["id"]))
        doc.expires_on = c.compliance_today() - timedelta(days=1)
    expired = (await client.get(base, headers=partner["headers"])).json()
    assert not expired["eligible"] and any(
        i["field"] == "accident_policy" for i in expired["issues"]
    )
    async with app.state.sessions.begin() as db:
        await c.revalidate_active(db)
        pilot = await db.get(m.Pilot, UUID(created.json()["id"]))
        assert not pilot.verified and not pilot.available


async def test_unauthorised_policy_edits_and_stale_profile_versions_are_rejected(api):
    client, app = api
    state = await indian_world(client, app)
    owner = state["shops"][0]["merchant"]
    base = f"/api/v1/compliance/restaurant/{state['shops'][0]['branch']['id']}"
    denied = await client.get(
        f"/api/v1/compliance/cities/{state['city']['id']}/policy", headers=owner["headers"]
    )
    assert denied.status_code == 403
    await policy(client, state)
    saved = await client.post(
        base + "/data",
        headers=owner["headers"],
        json={"expected_version": 0, "values": {"legal_name": "Synthetic"}},
    )
    assert saved.status_code == 200
    stale = await client.post(
        base + "/data",
        headers=owner["headers"],
        json={"expected_version": 0, "values": {"legal_name": "Overwritten"}},
    )
    assert stale.status_code == 409
    self_review = await client.get(base + "/review", headers=owner["headers"])
    assert self_review.status_code == 403
    missing = await client.post(
        base + "/submit",
        headers=owner["headers"],
        json={"expected_version": saved.json()["version"]},
    )
    assert missing.status_code == 409
    invalid_file = await client.post(
        base + "/documents",
        headers=owner["headers"],
        json={
            "expected_version": saved.json()["version"],
            "field_key": "fssai_document",
            "filename": "fake.pdf",
            "content_type": "application/pdf",
            "content_base64": base64.b64encode(b"not-a-pdf").decode(),
        },
    )
    assert invalid_file.status_code == 422


async def test_concurrent_first_drafts_cannot_overwrite_each_other(api):
    import asyncio

    client, app = api
    state = await indian_world(client, app)
    owner = state["shops"][0]["merchant"]
    path = f"/api/v1/compliance/restaurant/{state['shops'][0]['branch']['id']}/data"
    responses = await asyncio.gather(
        *[
            client.post(
                path,
                headers=owner["headers"],
                json={"expected_version": 0, "values": {"legal_name": name}},
            )
            for name in ("First legal name", "Second legal name")
        ]
    )
    assert sorted(r.status_code for r in responses) == [200, 409]


async def test_electric_motor_vehicle_and_minor_nominee_get_conditional_requirements(api):
    client, app = api
    state = await indian_world(client, app)
    await policy(client, state)
    partner = await user(client, app)
    created = await client.post(
        "/api/v1/pilots", headers=partner["headers"], json={"city_id": state["city"]["id"]}
    )
    assert created.status_code == 201
    base = "/api/v1/compliance/partner/me"
    saved = await client.post(
        base + "/data",
        headers=partner["headers"],
        json={
            "expected_version": 0,
            "values": {
                "vehicle_mode": "motorcycle",
                "vehicle_fuel": "electric",
                "vehicle_ownership": "borrowed",
                "worker_type": "employee",
                "gst_status": "registered",
                "nominee_dob": "2015-01-01",
            },
        },
    )
    assert saved.status_code == 200, saved.text
    result = (await client.get(base, headers=partner["headers"])).json()
    required = {f["key"] for f in result["fields"] if f["required"]}
    assert {
        "driving_licence",
        "vehicle_rc",
        "motor_insurance",
        "vehicle_permission",
        "gst_certificate",
        "employee_social_security",
        "nominee_guardian",
    } <= required
    assert "puc" not in required
    assert "government_worker_id" not in required


async def test_fssai_details_format_authority_status_and_issue_date_gate(api):
    client, app = api
    state = await indian_world(client, app)
    await policy(client, state)
    owner = state["shops"][0]["merchant"]
    base = f"/api/v1/compliance/restaurant/{state['shops'][0]['branch']['id']}"
    invalid = await client.post(
        base + "/data",
        headers=owner["headers"],
        json={"expected_version": 0, "values": {"fssai_number": "1234"}},
    )
    assert invalid.status_code == 422
    supplied = values("restaurant")
    supplied.update(
        fssai_status="suspended", fssai_issued_on=str(c.compliance_today() + timedelta(days=1))
    )
    saved = await client.post(
        base + "/data", headers=owner["headers"], json={"expected_version": 0, "values": supplied}
    )
    assert saved.status_code == 200, saved.text
    result = (await client.get(base, headers=owner["headers"])).json()
    fields = {f["key"]: f for f in result["fields"]}
    for key in (
        "fssai_authorisation_type",
        "fssai_holder_name",
        "fssai_premises_address",
        "fssai_issuing_authority",
        "fssai_issued_on",
        "fssai_status",
    ):
        assert fields[key]["required"] and fields[key]["group"] == "FSSAI details"
    assert any(i["field"] == "fssai_status" for i in result["issues"])
    assert any(i["field"] == "fssai_issued_on" for i in result["issues"])
    assert not result["eligible"]
