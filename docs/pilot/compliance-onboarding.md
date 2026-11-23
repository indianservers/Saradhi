# Jurisdiction-aware compliance onboarding

The compliance catalog covers Indian delivery partners and food restaurant branches. It does not certify a participant's legal compliance automatically, obtain government registrations, verify documents against live authority APIs, or replace a lawyer/CA's applicability assessment. Non-food businesses need their own activity-specific catalog.

## Configuration and access

Set a stable `COMPLIANCE_ENCRYPTION_KEY` in both API and worker secret stores. It is a Fernet key, generated locally for this workspace without logging its value. Preserve and back up the key in the secret store: losing it makes stored dossiers and documents unreadable. Do not put the key in a mobile app. Apply migration `20261027_0028` before deploying the changed API or workers.

Both structured profile values and evidence content are encrypted before storage in PostgreSQL. Download endpoints require owner/authorised reviewer access, return no-store attachments, and record an audit event. Evidence is limited to genuine-signature PDF/JPEG/PNG files up to 4 MiB; the optional selfie can be an MP4 up to 4 MiB. These checks do not constitute malware scanning or authenticity verification. Treat downloaded files as untrusted. Retention, legal holds and deletion requests must be administered under the actual privacy/records policy; this change does not implement automatic evidence erasure.

Company administration: open `/workspace/compliance`. The console shows the common information checklists and scoped review queues. Subject review uses the existing `pilot.verify` and `merchant.approve` permissions with actual database grants and city/branch scope. Owners, uploaders and profile submitters cannot verify/approve their own evidence. An unauthorised account cannot read private dossier values or document content. Review history is append-only at the database layer.

Partner app: Profile > Compliance and document verification. Restaurant app: Settings > Compliance and document verification. Pending restaurant branches remain selectable so onboarding can be completed before approval.

## Common information and approval policy

Every Indian service city and state uses the same partner and restaurant information catalogs. No city-policy publication or state mapping is required for onboarding, checkout or dispatch eligibility. The full information and evidence set remains visible, including optional and conditional documents. Business, tax, vehicle and employment details determine which fields require completion; location does not change the checklist.

These requirements are labelled Quickbuddy policy and do not certify statutory compliance. Address and municipal evidence can still be collected and independently reviewed. Historical city-policy records are retained for audit compatibility but no longer change the checklist, approval fingerprint or eligibility. Catalog version: `common-onboarding-2026-10-27-v3`; both subject types require approval against this version.

## Submission and review

Owners can save incomplete drafts. Vehicle, GST, engagement, business-constitution, fire and pollution selections determine conditional requirements. A bicycle/walking partner does not require motor-vehicle documents. A claimed electric-vehicle exemption requires evidence; a minor nominee requires guardian details. Full Aadhaar numbers are not profile fields; alternative identity evidence is accepted and any Aadhaar copy must be irretrievably masked. Selfie videos are optional. Statutory government registration must use its separate prescribed Aadhaar/authorised submission workflow.

Each upload is pending, not verified. Replacing evidence archives the earlier version and resets approval. Reviewers inspect the evidence, record verification method/reference and reason, and verify or reject it. FSSAI evidence supports perpetual validity; other validity-controlled documents require their expiry date. Final approval requires the owner to submit the current profile, all required information, accepted notice/terms versions, verified current evidence.

Final compliance approval verifies the pilot or approves the restaurant branch, without putting pilots online or reopening restaurant orders. Restaurants remain paused until their owner explicitly opens orders. Existing suspensions remain in force. Owners cannot change partner evidence during an active assignment/offer.

Profile edits, document replacements/rejections, common catalog revisions and expired documents invalidate eligibility. Going online, issuing/accepting delivery offers, restaurant approval/availability and checkout quoting/confirmation perform eligibility checks. Both worker implementations periodically revoke stale approved records and pause availability. A common catalog revision requires reassessment; historical city-policy revisions do not.

## Existing operational records

Daily earnings, payout/deduction records, order-linked incidents, complaint history and appeals remain operational records, not self-declared onboarding evidence. Preserve their existing access controls. Do not publish bank, nominee, identity or unproven complaint records as public profile information. Configuring a city does not itself discharge government worker registration, welfare-contribution, tax, food-safety, employee-benefit or grievance obligations.


## FSSAI details

The dedicated restaurant section includes the 14-digit authorisation number, registration/state/central type, holder name, licensed premises, issuing authority, issue date, declared authority status, food activities, optional FoSCoS modification/migration reference and the encrypted certificate. Certificate validity uses the existing start/expiry/perpetual evidence fields. FSSAI status is a declaration until independently reviewed; it is not a live FoSCoS API result. Non-active status, future issue dates and inconsistent issue/expiry dates block eligibility. Changing any identifying FSSAI detail requires certificate re-verification.

Customers see only the approved public FSSAI details, certificate validity and reviewer verification timestamp/method; private document files and issuer verification references are not public. The expanded restaurant catalog invalidates older restaurant approvals until the additional mandatory details are provided and reviewed. The common catalog version applies to both restaurants and partners.
