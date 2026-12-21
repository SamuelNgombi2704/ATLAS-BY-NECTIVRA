"""consumption ingestion

Revision ID: 202412010005
Revises: 202412010004
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "202412010005"
down_revision = "202412010004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    postgresql.ENUM("ELECTRICITY", "WATER", "TEMPERATURE", name="measurement_type").create(
        op.get_bind(), checkfirst=True
    )
    postgresql.ENUM("PREVIEWED", "COMMITTED", "FAILED", name="import_status").create(
        op.get_bind(), checkfirst=True
    )
    measurement_type = postgresql.ENUM(
        "ELECTRICITY", "WATER", "TEMPERATURE", name="measurement_type", create_type=False
    )
    import_status = postgresql.ENUM(
        "PREVIEWED", "COMMITTED", "FAILED", name="import_status", create_type=False
    )
    op.create_table(
        "import_batches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("building_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("status", import_status, nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("valid_count", sa.Integer(), nullable=False),
        sa.Column("invalid_count", sa.Integer(), nullable=False),
        sa.Column("duplicate_count", sa.Integer(), nullable=False),
        sa.Column("imported_count", sa.Integer(), nullable=False),
        sa.Column("summary", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["building_id"], ["buildings.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_import_batches_organization_id", "import_batches", ["organization_id"])
    op.create_index("ix_import_batches_building_id", "import_batches", ["building_id"])

    op.create_table(
        "import_preview_rows",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("import_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("raw", postgresql.JSONB(), nullable=False),
        sa.Column("measurement_type", sa.String(20), nullable=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("value", sa.Numeric(20, 6), nullable=True),
        sa.Column("unit", sa.String(20), nullable=True),
        sa.Column("valid", sa.Boolean(), nullable=False),
        sa.Column("duplicate", sa.Boolean(), nullable=False),
        sa.Column("errors", postgresql.JSONB(), nullable=False),
        sa.ForeignKeyConstraint(["import_id"], ["import_batches.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_import_preview_rows_import_id", "import_preview_rows", ["import_id"])

    op.create_table(
        "consumption_readings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("building_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("import_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("measurement_type", measurement_type, nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("value", sa.Numeric(20, 6), nullable=False),
        sa.Column("unit", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["building_id"], ["buildings.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["import_id"], ["import_batches.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "value >= 0 OR measurement_type = 'TEMPERATURE'", name="ck_consumption_nonnegative"
        ),
    )
    op.create_index(
        "ix_consumption_readings_organization_id", "consumption_readings", ["organization_id"]
    )
    op.create_index("ix_consumption_readings_building_id", "consumption_readings", ["building_id"])
    op.create_index("ix_consumption_readings_import_id", "consumption_readings", ["import_id"])
    op.create_index(
        "uq_consumption_reading_identity",
        "consumption_readings",
        ["organization_id", "building_id", "measurement_type", "timestamp", "value", "unit"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_table("consumption_readings")
    op.drop_table("import_preview_rows")
    op.drop_table("import_batches")
    postgresql.ENUM(name="import_status").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="measurement_type").drop(op.get_bind(), checkfirst=True)
