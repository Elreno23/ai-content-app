"""DEC-052: eliminación del concepto de logline en capítulos

El desarrollo de capítulos pasa a ser dinámico: el LLM recibe biblia,
catálogo, resumen acumulado y contexto histórico (el arco de temporada
llegará con PL-B1). La logline deja de existir como encargo del capítulo.

Revision ID: 0011_drop_chapters_logline
Revises: 0010_drop_series_definitions
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0011_drop_chapters_logline"
down_revision: Union[str, Sequence[str], None] = "0010_drop_series_definitions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_column("chapters", "logline")


def downgrade() -> None:
    op.add_column("chapters", sa.Column("logline", sa.Text(), nullable=True))
