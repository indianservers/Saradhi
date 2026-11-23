"""Versioned onboarding requirements; legal rules and Quickbuddy policies stay distinct."""

VERSION = "common-onboarding-2026-10-27-v3"
CATALOG_VERSIONS = {"partner": VERSION, "restaurant": VERSION}
PRIVACY_VERSION = "compliance-privacy-v1"
TERMS_VERSION = "partner-merchant-terms-v1"
SOURCES = {
    "social": "https://www.labour.gov.in/static/uploads/2026/05/49aa9b62c2125499c37399b90e969d67.pdf",
    "motor": "https://www.indiacode.nic.in/bitstream/123456789/1798/1/aA1988-59.pdf",
    "fssai": "https://fssai.gov.in/upload/advisories/2026/03/69c6a23234827order_27032026.pdf",
    "consumer": "https://thc.nic.in/Central%20Governmental%20Rules/Consumer%20Protection%20%28E-Commerce%29%20Rules%2C%202020.pdf",
    "AP": "https://cdma.ap.gov.in/resources/citizen-charter/",
    "TS": "https://www.ghmc.gov.in/Trade.aspx",
    "MCD": "https://mcdonline.nic.in/portal/downloadFile/deregulation_of_health_trade_licence___fssai_registration_license_to_be_treated_as_deemed_health_trade_licence_for_food_businesses_2610061254491049.pdf",
    "NDMC": "https://www.ndmc.gov.in/faq/health_licence_faqs.aspx",
}
STATE_CODES = set(
    (
        "AP AR AS BR CG GA GJ HR HP JH KA KL MP MH MN ML MZ NL OD PB RJ SK TN TS TR "
        "UP UK WB AN CH DN DL JK LA LD PY"
    ).split()
)

STATE_NAMES = dict(
    zip(
        (
            "AP AR AS BR CG GA GJ HR HP JH KA KL MP MH MN ML MZ NL OD PB RJ SK TN TS TR "
            "UP UK WB AN CH DN DL JK LA LD PY"
        ).split(),
        [
            "Andhra Pradesh",
            "Arunachal Pradesh",
            "Assam",
            "Bihar",
            "Chhattisgarh",
            "Goa",
            "Gujarat",
            "Haryana",
            "Himachal Pradesh",
            "Jharkhand",
            "Karnataka",
            "Kerala",
            "Madhya Pradesh",
            "Maharashtra",
            "Manipur",
            "Meghalaya",
            "Mizoram",
            "Nagaland",
            "Odisha",
            "Punjab",
            "Rajasthan",
            "Sikkim",
            "Tamil Nadu",
            "Telangana",
            "Tripura",
            "Uttar Pradesh",
            "Uttarakhand",
            "West Bengal",
            "Andaman and Nicobar Islands",
            "Chandigarh",
            "Dadra and Nagar Haveli and Daman and Diu",
            "Delhi",
            "Jammu and Kashmir",
            "Ladakh",
            "Lakshadweep",
            "Puducherry",
        ],
        strict=True,
    )
)


def field(
    key,
    label,
    group,
    kind="text",
    required=False,
    condition="always",
    options=(),
    source=None,
    validity=False,
):
    return dict(
        key=key,
        label=label,
        group=group,
        kind=kind,
        required=required,
        condition=condition,
        options=list(options),
        basis="legal" if source else "quickbuddy_policy",
        source_url=SOURCES.get(source),
        validity_required=validity,
    )


PARTNER = [
    field("full_name", "Full legal name", "Identity", required=True, source="social"),
    field("date_of_birth", "Date of birth (18+ Quickbuddy policy)", "Identity", "date", True),
    field("mobile", "Contact mobile for verification", "Identity", "phone", True),
    field("address", "Residential address", "Identity", required=True),
    field(
        "identity_type",
        "Identity document type",
        "Identity",
        "select",
        True,
        options=("driving_licence", "voter_id", "passport", "pan", "masked_aadhaar"),
    ),
    field(
        "identity_document",
        "Identity evidence (Aadhaar must be masked)",
        "Identity",
        "document",
        True,
    ),
    field("aadhaar_last_four", "Aadhaar last four digits only", "Identity", "last_four"),
    field("profile_photo", "Partner ID photograph", "Identity", "document", True),
    field("selfie_video", "Selfie video (optional fraud verification)", "Identity", "document"),
    field(
        "worker_type",
        "Engagement arrangement (subject to legal review)",
        "Engagement",
        "select",
        True,
        options=("independent_contractor", "employee", "agency"),
    ),
    field("engagement_agreement", "Signed engagement agreement", "Engagement", "document", True),
    field("joining_date", "Joining date", "Engagement", "date", True),
    field("leaving_date", "Leaving date", "Engagement", "date"),
    field(
        "government_worker_id",
        "Government worker UAN / registration number",
        "Government registration",
        required=True,
        condition="gig",
        source="social",
    ),
    field(
        "government_registration_ack",
        "Government registration acknowledgement",
        "Government registration",
        "document",
        True,
        "gig",
        source="social",
    ),
    field(
        "government_exit_ack",
        "Government exit reporting acknowledgement",
        "Government registration",
        "document",
        False,
        "exited_gig",
        source="social",
    ),
    field("pan", "PAN for applicable tax reporting", "Tax and payouts", "pan", True),
    field(
        "gst_status",
        "GST registration status",
        "Tax and payouts",
        "select",
        True,
        options=("registered", "not_registered"),
    ),
    field("gstin", "GSTIN", "Tax and payouts", "gstin", True, "gst"),
    field(
        "gst_certificate",
        "GST registration certificate",
        "Tax and payouts",
        "document",
        True,
        "gst",
    ),
    field("bank_holder", "Bank account holder", "Tax and payouts", required=True),
    field("bank_account", "Bank account number", "Tax and payouts", "account", True),
    field("bank_ifsc", "Bank IFSC", "Tax and payouts", "ifsc", True),
    field(
        "bank_proof",
        "Cancelled cheque / bank verification evidence",
        "Tax and payouts",
        "document",
        True,
    ),
    field(
        "vehicle_mode",
        "Delivery vehicle",
        "Vehicle",
        "select",
        True,
        options=("motorcycle", "scooter", "car", "cycle", "walk", "exempt_electric"),
    ),
    field(
        "vehicle_fuel",
        "Vehicle fuel",
        "Vehicle",
        "select",
        True,
        "motor",
        options=("petrol", "diesel", "electric", "other"),
    ),
    field(
        "vehicle_ownership",
        "Vehicle ownership",
        "Vehicle",
        "select",
        True,
        "vehicle",
        options=("owned", "borrowed", "rented"),
    ),
    field(
        "vehicle_number",
        "Registration number",
        "Vehicle",
        required=True,
        condition="motor",
        source="motor",
    ),
    field(
        "driving_licence",
        "Driving licence and authorised class",
        "Vehicle",
        "document",
        True,
        "motor",
        source="motor",
        validity=True,
    ),
    field(
        "vehicle_rc",
        "Registration certificate",
        "Vehicle",
        "document",
        True,
        "motor",
        source="motor",
        validity=True,
    ),
    field(
        "motor_insurance",
        "Third-party motor insurance (delivery use checked)",
        "Vehicle",
        "document",
        True,
        "motor",
        source="motor",
        validity=True,
    ),
    field(
        "puc",
        "Pollution-under-control certificate",
        "Vehicle",
        "document",
        True,
        "combustion",
        source="motor",
        validity=True,
    ),
    field(
        "vehicle_permission",
        "Owner permission / rental agreement",
        "Vehicle",
        "document",
        True,
        "borrowed",
    ),
    field(
        "vehicle_exemption",
        "Evidence of statutory vehicle exemption",
        "Vehicle",
        "document",
        True,
        "exempt",
    ),
    field("insurer", "Accident insurer", "Accident insurance", required=True),
    field("policy_number", "Accident policy number", "Accident insurance", required=True),
    field(
        "insured_member_id",
        "Insured partner / group member reference",
        "Accident insurance",
        required=True,
    ),
    field("coverage_amount", "Accident coverage amount (INR)", "Accident insurance", "money", True),
    field(
        "coverage_scope",
        "Coverage, on-duty/commute terms and exclusions",
        "Accident insurance",
        required=True,
    ),
    field(
        "premium_payer",
        "Premium payer",
        "Accident insurance",
        "select",
        True,
        options=("quickbuddy", "partner", "agency"),
    ),
    field(
        "claim_contact",
        "Insurer / claims administrator contact",
        "Accident insurance",
        required=True,
    ),
    field(
        "accident_policy",
        "Accident insurance certificate",
        "Accident insurance",
        "document",
        True,
        validity=True,
    ),
    field("nominee_name", "Nominee full name", "Nominee and emergency", required=True),
    field("nominee_relationship", "Nominee relationship", "Nominee and emergency", required=True),
    field("nominee_dob", "Nominee date of birth", "Nominee and emergency", "date", True),
    field("nominee_phone", "Nominee phone", "Nominee and emergency", "phone", True),
    field(
        "nominee_guardian",
        "Guardian details for a minor nominee",
        "Nominee and emergency",
        required=True,
        condition="minor_nominee",
    ),
    field("emergency_name", "Emergency contact name", "Nominee and emergency", required=True),
    field("emergency_phone", "Emergency contact phone", "Nominee and emergency", "phone", True),
    field(
        "food_safety_training",
        "Food-handling and safe-delivery training record",
        "Safety and employment",
        "document",
        True,
    ),
    field(
        "background_check",
        "Background check (only if applicable and authorised)",
        "Safety and employment",
        "document",
    ),
    field(
        "employee_social_security",
        "Applicable EPF/ESI/payroll assessment",
        "Safety and employment",
        "document",
        True,
        "employee",
    ),
    field(
        "employee_epf_status",
        "EPF applicability assessment",
        "Safety and employment",
        "select",
        True,
        "employee",
        options=("covered", "not_covered", "pending_assessment"),
    ),
    field(
        "employee_uan",
        "EPF UAN (where covered)",
        "Safety and employment",
        required=True,
        condition="epf",
        source="social",
    ),
    field(
        "employee_esi_status",
        "ESI applicability assessment",
        "Safety and employment",
        "select",
        True,
        "employee",
        options=("covered", "not_covered", "pending_assessment"),
    ),
    field(
        "employee_esi_number",
        "ESI insurance number (where covered)",
        "Safety and employment",
        required=True,
        condition="esi",
        source="social",
    ),
    field(
        "local_clearance", "Additional local requirement evidence", "Local requirements", "document"
    ),
]

RESTAURANT = [
    field("legal_name", "Legal business name", "Business", required=True, source="consumer"),
    field("trading_name", "Restaurant / trading name", "Business", required=True),
    field(
        "entity_type",
        "Business constitution",
        "Business",
        "select",
        True,
        options=("sole_proprietor", "partnership", "llp", "company", "other"),
    ),
    field(
        "constitution_document",
        "Constitution / incorporation document",
        "Business",
        "document",
        True,
        "entity",
    ),
    field("authorised_signatory", "Proprietor / authorised signatory", "Business", required=True),
    field(
        "signatory_identity",
        "Signatory identity (masked Aadhaar only, if used)",
        "Business",
        "document",
        True,
    ),
    field(
        "signatory_authorisation", "Signatory authorisation", "Business", "document", True, "entity"
    ),
    field(
        "operating_address",
        "Branch operating address",
        "Premises",
        required=True,
        source="consumer",
    ),
    field("postcode", "PIN code", "Premises", "postcode", True),
    field("occupancy_document", "Lease / lawful occupancy evidence", "Premises", "document", True),
    field(
        "jurisdiction_evidence",
        "Municipal jurisdiction / address evidence",
        "Premises",
        "document",
        True,
    ),
    field(
        "fssai_number",
        "FSSAI licence / registration number",
        "FSSAI details",
        "fssai",
        True,
        source="fssai",
    ),
    field(
        "fssai_authorisation_type",
        "FSSAI authorisation type",
        "FSSAI details",
        "select",
        True,
        options=("registration", "state_licence", "central_licence"),
    ),
    field(
        "fssai_holder_name", "Licence / registration holder name", "FSSAI details", required=True
    ),
    field(
        "fssai_premises_address",
        "Premises address on the FSSAI certificate",
        "FSSAI details",
        required=True,
    ),
    field(
        "fssai_issuing_authority", "Issuing / registering authority", "FSSAI details", required=True
    ),
    field("fssai_issued_on", "Certificate issue date", "FSSAI details", "date", True),
    field(
        "fssai_status",
        "Declared authority status (reviewer must verify)",
        "FSSAI details",
        "select",
        True,
        options=("active", "suspended", "cancelled", "surrendered", "pending"),
    ),
    field(
        "fssai_modification_reference",
        "FoSCoS modification / migration reference (if any)",
        "FSSAI details",
    ),
    field(
        "fssai_activities",
        "Licensed branch food activities",
        "FSSAI details",
        required=True,
        source="fssai",
    ),
    field(
        "fssai_document",
        "Branch FSSAI licence / registration",
        "FSSAI details",
        "document",
        True,
        source="fssai",
        validity=True,
    ),
    field("trade_licence", "Municipal trade licence", "Local authorisations", "document"),
    field(
        "deemed_trade_evidence",
        "MCD deemed health-trade status / municipal payment evidence",
        "Local authorisations",
        "document",
    ),
    field(
        "fire_applicability",
        "Fire approval applicability",
        "Local authorisations",
        "select",
        True,
        options=("required", "not_required", "pending_assessment"),
    ),
    field(
        "fire_assessment",
        "Fire applicability assessment / exemption basis",
        "Local authorisations",
        required=True,
    ),
    field(
        "fire_approval",
        "Fire approval",
        "Local authorisations",
        "document",
        True,
        "fire",
        validity=True,
    ),
    field(
        "pollution_applicability",
        "Pollution approval applicability",
        "Local authorisations",
        "select",
        True,
        options=("required", "not_required", "pending_assessment"),
    ),
    field(
        "pollution_assessment",
        "Pollution applicability assessment / exemption basis",
        "Local authorisations",
        required=True,
    ),
    field(
        "pollution_approval",
        "Pollution consent / approval",
        "Local authorisations",
        "document",
        True,
        "pollution",
        validity=True,
    ),
    field(
        "shops_registration",
        "Applicable establishment / shops registration assessment",
        "Local authorisations",
        "document",
        True,
    ),
    field("pan", "Business / proprietor PAN", "Tax and settlements", "pan", True),
    field(
        "gst_status",
        "GST registration status",
        "Tax and settlements",
        "select",
        True,
        options=("registered", "not_registered"),
    ),
    field("gstin", "GSTIN, if registered", "Tax and settlements", "gstin", True, "gst"),
    field(
        "tax_treatment",
        "CA-confirmed supply and invoicing treatment",
        "Tax and settlements",
        required=True,
    ),
    field(
        "gst_certificate",
        "GST registration certificate",
        "Tax and settlements",
        "document",
        True,
        "gst",
    ),
    field("bank_holder", "Settlement account holder", "Tax and settlements", required=True),
    field("bank_account", "Settlement bank account", "Tax and settlements", "account", True),
    field("bank_ifsc", "Settlement IFSC", "Tax and settlements", "ifsc", True),
    field(
        "bank_proof",
        "Settlement account verification evidence",
        "Tax and settlements",
        "document",
        True,
    ),
    field(
        "merchant_agreement",
        "Signed merchant agreement",
        "Agreement and customer care",
        "document",
        True,
    ),
    field(
        "customer_care_phone",
        "Customer-care phone",
        "Agreement and customer care",
        "phone",
        True,
        source="consumer",
    ),
    field(
        "customer_care_email", "Customer-care email", "Agreement and customer care", "email", True
    ),
    field(
        "grievance_contact",
        "Grievance contact and escalation",
        "Agreement and customer care",
        required=True,
    ),
    field(
        "refund_terms",
        "Cancellation and refund terms",
        "Agreement and customer care",
        required=True,
    ),
    field(
        "menu_disclosures",
        "Vegetarian/non-vegetarian and applicable allergen disclosure evidence",
        "Food safety",
        "document",
        True,
    ),
    field(
        "food_safety_contact",
        "Food-safety responsible person / contact",
        "Food safety",
        required=True,
    ),
    field(
        "local_clearance", "Additional local requirement evidence", "Local requirements", "document"
    ),
]
CATALOG = {"partner": PARTNER, "restaurant": RESTAURANT}


def applicable(condition, values, today):
    motor = values.get("vehicle_mode") in ("motorcycle", "scooter", "car")
    if condition == "gig":
        return values.get("worker_type") != "employee"
    if condition == "exited_gig":
        return bool(values.get("leaving_date")) and values.get("worker_type") != "employee"
    if condition == "epf":
        return (
            values.get("worker_type") == "employee"
            and values.get("employee_epf_status") == "covered"
        )
    if condition == "esi":
        return (
            values.get("worker_type") == "employee"
            and values.get("employee_esi_status") == "covered"
        )
    if condition == "always":
        return True
    if condition == "motor":
        return motor
    if condition == "vehicle":
        return values.get("vehicle_mode") not in (None, "walk")
    if condition == "combustion":
        return motor and values.get("vehicle_fuel") != "electric"
    if condition == "borrowed":
        return values.get("vehicle_ownership") in ("borrowed", "rented")
    if condition == "exempt":
        return values.get("vehicle_mode") == "exempt_electric"
    if condition == "gst":
        return values.get("gst_status") == "registered"
    if condition == "entity":
        return values.get("entity_type") not in (None, "sole_proprietor")
    if condition == "employee":
        return values.get("worker_type") == "employee"
    if condition == "exited":
        return bool(values.get("leaving_date"))
    if condition == "fire":
        return values.get("fire_applicability") == "required"
    if condition == "pollution":
        return values.get("pollution_applicability") == "required"
    if condition == "minor_nominee":
        from datetime import date

        try:
            born = date.fromisoformat(values.get("nominee_dob", ""))
            return (
                today.year - born.year - ((today.month, today.day) < (born.month, born.day))
            ) < 18
        except ValueError:
            return False
    return False
