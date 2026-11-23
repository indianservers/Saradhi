"""Delivery partner identity, insurance and nominee details."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261027_0024"
down_revision = "20261027_0023"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "pilot_profiles",
        sa.Column("partner_details", JSONB(), nullable=False, server_default="{}"),
        schema="fulfillment",
    )


def downgrade():
    op.drop_column("pilot_profiles", "partner_details", schema="fulfillment")
