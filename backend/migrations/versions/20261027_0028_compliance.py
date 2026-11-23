"""Private compliance dossiers, evidence review and published jurisdiction policies."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "20261027_0028"
down_revision = "20261027_0027"
branch_labels = None
depends_on = None


def record():
    return [
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    ]


def ref(name, target, nullable=False, unique=False):
    return sa.Column(
        name,
        UUID(as_uuid=True),
        sa.ForeignKey(target, ondelete="RESTRICT"),
        nullable=nullable,
        unique=unique,
    )


def upgrade():
    op.create_table(
        "compliance_city_policies",
        *record(),
        ref("city_id", "geo.cities.id", unique=True),
        sa.Column("state_code", sa.Text(), nullable=False),
        sa.Column("authority_code", sa.Text(), nullable=False),
        sa.Column("additional_required", JSONB(), nullable=False),
        sa.Column("legal_review_reference", sa.Text(), nullable=False),
        sa.Column("source_urls", JSONB(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("review_due_on", sa.Date(), nullable=False),
        sa.Column("published", sa.Boolean(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        ref("reviewed_by", "identity.users.id"),
        schema="operations",
    )
    op.create_table(
        "compliance_dossiers",
        *record(),
        ref("pilot_id", "fulfillment.pilot_profiles.id", nullable=True, unique=True),
        ref("branch_id", "merchant.merchant_branches.id", nullable=True, unique=True),
        sa.Column("encrypted_values", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        ref("submitted_by", "identity.users.id", nullable=True),
        ref("approved_by", "identity.users.id", nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("policy_fingerprint", sa.Text()),
        sa.Column("consent_at", sa.DateTime(timezone=True)),
        sa.Column("privacy_version", sa.Text()),
        sa.Column("terms_version", sa.Text()),
        sa.Column("review_reason", sa.Text()),
        sa.CheckConstraint("(pilot_id IS NOT NULL) <> (branch_id IS NOT NULL)", name="one_subject"),
        schema="operations",
    )
    op.create_table(
        "compliance_documents",
        *record(),
        ref("dossier_id", "operations.compliance_dossiers.id"),
        sa.Column("field_key", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("encrypted_content", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("current", sa.Boolean(), nullable=False),
        sa.Column("valid_from", sa.Date()),
        sa.Column("expires_on", sa.Date()),
        sa.Column("perpetual", sa.Boolean(), nullable=False),
        ref("uploaded_by", "identity.users.id"),
        ref("reviewed_by", "identity.users.id", nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("verification_method", sa.Text()),
        sa.Column("verification_reference", sa.Text()),
        sa.Column("review_reason", sa.Text()),
        schema="operations",
    )
    op.create_index(
        "ix_compliance_documents_dossier_id",
        "compliance_documents",
        ["dossier_id"],
        schema="operations",
    )
    op.create_index(
        "uq_compliance_current_document",
        "compliance_documents",
        ["dossier_id", "field_key"],
        unique=True,
        postgresql_where=sa.text("current"),
        schema="operations",
    )
    op.create_table(
        "compliance_reviews",
        *record(),
        ref("dossier_id", "operations.compliance_dossiers.id", nullable=True),
        ref("document_id", "operations.compliance_documents.id", nullable=True),
        ref("city_id", "geo.cities.id", nullable=True),
        ref("reviewer_id", "identity.users.id"),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        schema="operations",
    )
    op.create_index(
        "ix_compliance_reviews_dossier_id",
        "compliance_reviews",
        ["dossier_id"],
        schema="operations",
    )
    op.execute(
        """CREATE FUNCTION operations.guard_compliance_review() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Compliance review history is immutable'
        USING ERRCODE='23514'; END $$"""
    )
    op.execute(
        """CREATE TRIGGER compliance_reviews_immutable BEFORE UPDATE OR DELETE
        ON operations.compliance_reviews FOR EACH ROW
        EXECUTE FUNCTION operations.guard_compliance_review()"""
    )


def downgrade():
    for table in (
        "compliance_reviews",
        "compliance_documents",
        "compliance_dossiers",
        "compliance_city_policies",
    ):
        op.drop_table(table, schema="operations")
    op.execute("DROP FUNCTION operations.guard_compliance_review()")
