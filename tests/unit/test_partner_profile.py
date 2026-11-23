from datetime import timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from backend.api.v1.routes import require_partner_insurance
from backend.api.v1.schemas import PartnerProfileIn
from backend.application.common import now
from backend.domain.rules import BusinessError


def details():
    today = now().date()
    return dict(
        full_name="Test Partner",
        id_card_reference="doc:id",
        selfie_video_reference="video:id",
        aadhaar_last_four="1234",
        aadhaar_reference="doc:aadhaar",
        insurer="Test insurer",
        policy_number="PA-123",
        coverage_amount="500000",
        policy_starts_on=str(today),
        policy_expires_on=str(today + timedelta(days=365)),
        policy_document_reference="doc:policy",
        nominee_name="Test Nominee",
        nominee_relationship="Spouse",
        nominee_phone="9876543210",
    )


def test_profile_rejects_full_aadhaar_and_invalid_coverage():
    for changes in (
        {"aadhaar_last_four": "123456789012"},
        {"coverage_amount": "0"},
        {"policy_expires_on": "2000-01-01"},
        {"nominee_phone": "123"},
    ):
        with pytest.raises(ValidationError):
            PartnerProfileIn(**(details() | changes))


def test_insurance_requires_current_policy():
    payload = PartnerProfileIn(**details()).model_dump(mode="json")
    require_partner_insurance(SimpleNamespace(partner_details=payload))
    for invalid in (
        {},
        payload | {"policy_expires_on": "2000-01-01"},
        payload | {"policy_starts_on": "2999-01-01"},
    ):
        with pytest.raises(BusinessError):
            require_partner_insurance(SimpleNamespace(partner_details=invalid))
