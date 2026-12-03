from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.beat import Beat
    from app.models.generation import Generation


class Shot(Base):
    """Plano audiovisual: visualiza un beat (un beat puede tener 0..N shots)."""

    __tablename__ = "shots"
    __table_args__ = (
        CheckConstraint("number >= 1", name="ck_shots_number_positive"),
        UniqueConstraint("beat_id", "number", name="uq_shots_beat_number"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    beat_id: Mapped[int] = mapped_column(
        ForeignKey("beats.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    beat: Mapped["Beat"] = relationship(back_populates="shots", lazy="selectin")
    generations: Mapped[list["Generation"]] = relationship(  # noqa: F821
        back_populates="shot", lazy="selectin", passive_deletes="all"
    )
