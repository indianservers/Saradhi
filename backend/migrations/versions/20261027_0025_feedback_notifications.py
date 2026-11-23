"""Verified delivery ratings and categorized in-app notification inbox."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "20261027_0025"
down_revision = "20261027_0024"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "pilot_reviews",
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
        sa.Column(
            "assignment_id",
            UUID(as_uuid=True),
            sa.ForeignKey("fulfillment.pilot_assignments.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.UniqueConstraint("assignment_id"),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name="pilot_review_rating"),
        schema="engagement",
    )
    for name, default in (
        ("category", "transactional"),
        ("title", "Order update"),
        ("body", "You have an order update."),
    ):
        op.add_column(
            "notification_jobs",
            sa.Column(name, sa.Text(), nullable=False, server_default=default),
            schema="operations",
        )
    op.add_column(
        "notification_jobs", sa.Column("read_at", sa.DateTime(timezone=True)), schema="operations"
    )
    op.create_check_constraint(
        "notification_category",
        "notification_jobs",
        "category IN ('offers','greetings','transactional')",
        schema="operations",
    )
    op.create_index(
        "ix_notification_inbox",
        "notification_jobs",
        ["user_id", "category", "created_at", "id"],
        schema="operations",
    )


def downgrade():
    op.drop_index("ix_notification_inbox", table_name="notification_jobs", schema="operations")
    op.drop_constraint(
        "notification_category", "notification_jobs", schema="operations", type_="check"
    )
    for name in ("read_at", "body", "title", "category"):
        op.drop_column("notification_jobs", name, schema="operations")
    op.drop_table("pilot_reviews", schema="engagement")
