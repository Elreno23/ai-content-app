from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.shot import Shot

GENERATION_STATUSES = (
    "queued", "rendering", "done", "failed", "rejected", "approved",
)


class Generation(Base):
    """Intento de generación de un shot (R4: nunca se sobrescriben).

    prompt_text y workflow_snapshot congelan lo enviado (reproducibilidad);
    params guarda seed/nodos/modelo; prompt_id es el identificador de
    EJECUCIÓN de ComfyUI (no confundir con el seed).
    """

    __tablename__ = "generations"
    __table_args__ = (
        CheckConstraint("attempt_number >= 1", name="ck_generations_attempt_positive"),
        CheckConstraint(
            "status IN ('queued', 'rendering', 'done', 'failed', 'rejected', 'approved')",
            name="ck_generations_status",
        ),
        UniqueConstraint("shot_id", "attempt_number", name="uq_generations_shot_attempt"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    shot_id: Mapped[int] = mapped_column(
        ForeignKey("shots.id", ondelete="CASCADE"), nullable=False
    )
    attempt_number: Mapped[int] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="queued", server_default="queued", index=True
    )
    prompt_text: Mapped[str] = mapped_column(Text, nullable=False)
    workflow_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False, default="comfyui")
    prompt_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    params: Mapped[dict] = mapped_column(JSONB, nullable=False)
    outputs: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    shot: Mapped["Shot"] = relationship(back_populates="generations", lazy="selectin")
