"""Encrypted device registration and durable push dispatch queue."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "20261027_0027"
down_revision = "20261027_0026"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "push_devices",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("identity.users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("installation_id", UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("encrypted_token", sa.Text(), nullable=False),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        schema="engagement",
    )
    op.create_index("ix_push_devices_user_id", "push_devices", ["user_id"], schema="engagement")
    op.create_index(
        "ix_push_devices_installation_id", "push_devices", ["installation_id"], schema="engagement"
    )
    op.create_table(
        "push_dispatches",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "notification_id",
            UUID(as_uuid=True),
            sa.ForeignKey("operations.notification_jobs.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "device_id",
            UUID(as_uuid=True),
            sa.ForeignKey("engagement.push_devices.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_id", UUID(as_uuid=True)),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("provider_reference", sa.Text()),
        sa.Column("last_error_code", sa.Text()),
        sa.UniqueConstraint("notification_id", "device_id"),
        schema="operations",
    )
    op.create_index(
        "ix_push_dispatches_notification_id",
        "push_dispatches",
        ["notification_id"],
        schema="operations",
    )
    op.create_index(
        "ix_push_dispatches_device_id", "push_dispatches", ["device_id"], schema="operations"
    )
    op.create_index(
        "ix_push_dispatch_due", "push_dispatches", ["status", "available_at"], schema="operations"
    )


def downgrade():
    op.drop_table("push_dispatches", schema="operations")
    op.drop_table("push_devices", schema="engagement")
