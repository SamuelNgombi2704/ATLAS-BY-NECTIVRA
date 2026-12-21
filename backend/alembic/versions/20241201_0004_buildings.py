"""buildings

Revision ID: 202412010004
Revises: 202412010003
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "202412010004"
down_revision = "202412010003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    postgresql.ENUM(
        "OFFICE",
        "RESIDENTIAL",
        "RETAIL",
        "INDUSTRIAL",
        "HOSPITALITY",
        "EDUCATIONAL",
        "HEALTHCARE",
        "MIXED_USE",
        "OTHER",
        name="building_type",
    ).create(op.get_bind(), checkfirst=True)
    building_type = postgresql.ENUM(
        "OFFICE",
        "RESIDENTIAL",
        "RETAIL",
        "INDUSTRIAL",
        "HOSPITALITY",
        "EDUCATIONAL",
        "HEALTHCARE",
        "MIXED_USE",
        "OTHER",
        name="building_type",
        create_type=False,
    )
    op.create_table(
        "buildings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("address_line1", sa.String(255), nullable=False),
        sa.Column("address_line2", sa.String(255), nullable=True),
        sa.Column("city", sa.String(100), nullable=False),
        sa.Column("postal_code", sa.String(30), nullable=False),
        sa.Column("country", sa.String(100), nullable=False),
        sa.Column("building_type", building_type, nullable=False),
        sa.Column("surface_area_m2", sa.Numeric(12, 2), nullable=True),
        sa.Column("construction_year", sa.Integer(), nullable=True),
        sa.Column("occupancy", sa.Integer(), nullable=True),
        sa.Column("description", sa.String(2000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.CheckConstraint(
            "surface_area_m2 IS NULL OR surface_area_m2 > 0", name="ck_buildings_surface_positive"
        ),
        sa.CheckConstraint(
            "construction_year IS NULL OR "
            "(construction_year >= 1000 AND construction_year <= 2100)",
            name="ck_buildings_year",
        ),
        sa.CheckConstraint("occupancy IS NULL OR occupancy >= 0", name="ck_buildings_occupancy"),
    )
    op.create_index("ix_buildings_organization_id", "buildings", ["organization_id"])
    op.create_index("ix_buildings_name", "buildings", ["name"])
    op.create_index("ix_buildings_type", "buildings", ["building_type"])


def downgrade() -> None:
    op.drop_index("ix_buildings_type", table_name="buildings")
    op.drop_index("ix_buildings_name", table_name="buildings")
    op.drop_index("ix_buildings_organization_id", table_name="buildings")
    op.drop_table("buildings")
    postgresql.ENUM(name="building_type").drop(op.get_bind(), checkfirst=True)
