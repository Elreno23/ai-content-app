"""PL-B1/DEC-053: arco narrativo de temporada en seasons.arc

La planificación de temporada se reduce a su ARCO (premise/climax/resolution).
Sin lista anticipada de capítulos: los títulos y números los decide el LLM en
el desarrollo dinámico. arc NULL = temporada sin plan aprobado (puerta del
desarrollo: develop exige arc).

Revision ID: 0012_add_seasons_arc
Revises: 0011_drop_chapters_logline
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "0012_add_seasons_arc"
down_revision: Union[str, Sequence[str], None] = "0011_drop_chapters_logline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "seasons",
        sa.Column("arc", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("seasons", "arc")
