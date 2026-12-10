from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.series import Series


class Character(Base):
    __tablename__ = "characters"
    __table_args__ = (
        Index(
            "uq_characters_series_name",
            "series_id",
            text("lower(name)"),
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    series_id: Mapped[int] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    appearance_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    visual_refs: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True
    )  # P7: preparado, sin mecanismo
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    series: Mapped["Series"] = relationship(back_populates="characters", lazy="selectin")  # noqa: F821
