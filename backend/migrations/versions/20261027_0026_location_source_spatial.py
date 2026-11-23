"""Location provenance and optional PostGIS service polygons.

Install PostGIS as a privileged local operator before this revision to enable
spatial columns. Databases without PostGIS keep failing delivery serviceability closed.
"""

import sqlalchemy as sa
from alembic import op

revision = "20261027_0026"
down_revision = "20261027_0025"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "pilot_latest_location",
        sa.Column("location_source", sa.Text(), nullable=False, server_default="device_gps"),
        schema="fulfillment",
    )
    op.create_check_constraint(
        "location_source",
        "pilot_latest_location",
        "location_source IN ('device_gps','test_injected')",
        schema="fulfillment",
    )
    if op.get_bind().scalar(
        sa.text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname='postgis')")
    ):
        op.execute(
            "ALTER TABLE geo.delivery_service_areas ADD COLUMN boundary geometry(MultiPolygon,4326)"
        )
        op.execute(
            "ALTER TABLE geo.delivery_service_areas ADD CONSTRAINT valid_service_polygon "
            "CHECK (boundary IS NULL OR (ST_IsValid(boundary) AND NOT ST_IsEmpty(boundary)))"
        )
        op.execute(
            "CREATE INDEX ix_service_area_boundary "
            "ON geo.delivery_service_areas USING gist(boundary)"
        )


def downgrade():
    op.execute("ALTER TABLE geo.delivery_service_areas DROP COLUMN IF EXISTS boundary")
    op.drop_constraint(
        "location_source", "pilot_latest_location", type_="check", schema="fulfillment"
    )
    op.drop_column("pilot_latest_location", "location_source", schema="fulfillment")
