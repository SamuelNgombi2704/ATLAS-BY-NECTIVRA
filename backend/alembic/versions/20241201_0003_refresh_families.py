"""refresh token families

Revision ID: 202412010003
Revises: 202412010002
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "202412010003"
down_revision = "202412010002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "refresh_token_families" not in tables:
        op.create_table(
            "refresh_token_families",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        )
    family_indexes = {item["name"] for item in inspector.get_indexes("refresh_token_families")}
    if "ix_refresh_token_families_user_id" not in family_indexes:
        op.create_index("ix_refresh_token_families_user_id", "refresh_token_families", ["user_id"])

    session_columns = {item["name"] for item in inspector.get_columns("refresh_sessions")}
    if "consumed_at" not in session_columns:
        op.add_column(
            "refresh_sessions", sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True)
        )
    if "family_id" not in session_columns:
        op.add_column(
            "refresh_sessions", sa.Column("family_id", postgresql.UUID(as_uuid=True), nullable=True)
        )
    op.execute(
        """
        INSERT INTO refresh_token_families (id, user_id, expires_at, revoked_at, created_at)
        SELECT rs.id, rs.user_id, rs.expires_at, rs.revoked_at, rs.created_at
        FROM refresh_sessions rs
        WHERE NOT EXISTS (
            SELECT 1 FROM refresh_token_families f WHERE f.id = rs.id
        )
        """
    )
    op.execute("UPDATE refresh_sessions SET family_id = id WHERE family_id IS NULL")
    op.alter_column("refresh_sessions", "family_id", nullable=False)
    constraints = {
        item.get("name") for item in sa.inspect(bind).get_foreign_keys("refresh_sessions")
    }
    if "fk_refresh_sessions_family" not in constraints:
        op.create_foreign_key(
            "fk_refresh_sessions_family",
            "refresh_sessions",
            "refresh_token_families",
            ["family_id"],
            ["id"],
            ondelete="CASCADE",
        )
    session_indexes = {item["name"] for item in sa.inspect(bind).get_indexes("refresh_sessions")}
    if "ix_refresh_sessions_family_id" not in session_indexes:
        op.create_index("ix_refresh_sessions_family_id", "refresh_sessions", ["family_id"])


def downgrade() -> None:
    op.drop_index("ix_refresh_sessions_family_id", table_name="refresh_sessions")
    op.drop_constraint("fk_refresh_sessions_family", "refresh_sessions", type_="foreignkey")
    op.drop_column("refresh_sessions", "family_id")
    op.drop_column("refresh_sessions", "consumed_at")
    op.drop_index("ix_refresh_token_families_user_id", table_name="refresh_token_families")
    op.drop_table("refresh_token_families")
