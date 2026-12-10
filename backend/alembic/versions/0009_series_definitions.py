"""PL-A1: series_definitions (versionado de definiciones de serie, DEC-045)

Revision ID: 0009_series_definitions
Revises: 0008_h3_4_visual_context
Create Date: 2026-12-08

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "0009_series_definitions"
down_revision: Union[str, Sequence[str], None] = "0008_h3_4_visual_context"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "series_definitions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="proposed"),
        sa.Column("source", sa.String(length=20), nullable=False, server_default="llm"),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("brief", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["series_id"], ["series.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "status IN ('proposed', 'approved', 'superseded')",
            name="ck_series_definitions_status",
        ),
        sa.CheckConstraint("source IN ('llm', 'manual')", name="ck_series_definitions_source"),
        sa.CheckConstraint("version_number >= 1", name="ck_series_definitions_version"),
        sa.UniqueConstraint(
            "series_id", "version_number", name="uq_series_definitions_series_version"
        ),
    )
    op.create_index("ix_series_definitions_series_id", "series_definitions", ["series_id"])
    op.create_index("ix_series_definitions_status", "series_definitions", ["status"])
    # Invariante: como máximo UNA versión aprobada activa por serie (DEC-047).
    op.create_index(
        "uq_series_definitions_active",
        "series_definitions",
        ["series_id"],
        unique=True,
        postgresql_where=sa.text("status = 'approved'"),
    )


def downgrade() -> None:
    op.drop_index("uq_series_definitions_active", table_name="series_definitions")
    op.drop_index("ix_series_definitions_status", table_name="series_definitions")
    op.drop_index("ix_series_definitions_series_id", table_name="series_definitions")
    op.drop_table("series_definitions")
