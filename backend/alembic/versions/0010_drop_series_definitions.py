"""DEC-049: eliminación de series_definitions (compensatoria de 0009)

Las propuestas del LLM ya no se persisten: el frontend las retiene y solo
se persiste lo aprobado (creación de serie + bible + catálogo). La tabla
versionada (0 filas en producción) se elimina con sus índices y constraints.

Revision ID: 0010_drop_series_definitions
Revises: 0009_series_definitions
"""

from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "0010_drop_series_definitions"
down_revision: Union[str, Sequence[str], None] = "0009_series_definitions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_table("series_definitions")


def downgrade() -> None:
    # el downgrade solo reconstruye la estructura (sin datos: nunca hubo
    # filas que conservar según DEC-049); NO restaura el versionado.
    import sqlalchemy as sa
    from sqlalchemy.dialects import postgresql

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
            "status IN ('proposed', 'approved', 'superseded')", name="ck_series_definitions_status"
        ),
        sa.CheckConstraint("source IN ('llm', 'manual')", name="ck_series_definitions_source"),
        sa.CheckConstraint("version_number >= 1", name="ck_series_definitions_version"),
        sa.UniqueConstraint(
            "series_id", "version_number", name="uq_series_definitions_series_version"
        ),
    )
    op.create_index("ix_series_definitions_series_id", "series_definitions", ["series_id"])
    op.create_index("ix_series_definitions_status", "series_definitions", ["status"])
    op.create_index(
        "uq_series_definitions_active",
        "series_definitions",
        ["series_id"],
        unique=True,
        postgresql_where=sa.text("status = 'approved'"),
    )
