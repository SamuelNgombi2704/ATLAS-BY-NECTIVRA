"""analytics composite index on consumption_readings

Revision ID: 202412010006
Revises: 202412010005
"""

from alembic import op

revision = "202412010006"
down_revision = "202412010005"
branch_labels = None
depends_on = None

INDEX_NAME = "ix_consumption_readings_org_metric_time"


def upgrade() -> None:
    op.create_index(
        INDEX_NAME,
        "consumption_readings",
        ["organization_id", "measurement_type", "timestamp"],
    )


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name="consumption_readings")
