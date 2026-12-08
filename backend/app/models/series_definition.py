from datetime import datetime

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func, text
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

DEFINITION_STATUSES = ("proposed", "approved", "superseded")
DEFINITION_SOURCES = ("llm", "manual")


class SeriesDefinition(Base):
    """Versión de la definición narrativa de una serie (append-only, DEC-045).

    El LLM propone (source='llm', status='proposed'); la aprobación humana
    activa la versión (approved) y demota la anterior (superseded). Un PATCH
    manual de la biblia genera una versión directa (source='manual',
    status='approved'). El payload queda congelado para trazabilidad; la
    sincronización a `series.bible` ocurre solo al aprobar.
    """

    __tablename__ = "series_definitions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('proposed', 'approved', 'superseded')",
            name="ck_series_definitions_status",
        ),
        CheckConstraint(
            "source IN ('llm', 'manual')",
            name="ck_series_definitions_source",
        ),
        CheckConstraint("version_number >= 1", name="ck_series_definitions_version"),
        UniqueConstraint(
            "series_id", "version_number", name="uq_series_definitions_series_version"
        ),
        # Invariante a nivel de BD (DEC-047): como máximo UNA versión
        # aprobada activa por serie. Los métodos del repositorio asumen el
        # invariante; el índice lo hace in violable.
        Index(
            "uq_series_definitions_active",
            "series_id",
            unique=True,
            postgresql_where=text("status = 'approved'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    series_id: Mapped[int] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="proposed", server_default="proposed", index=True
    )
    source: Mapped[str] = mapped_column(
        String(20), nullable=False, default="llm", server_default="llm"
    )
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    brief: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
