from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Table, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.chapter import Chapter
    from app.models.location import Location

event_characters = Table(
    "event_characters",
    Base.metadata,
    Column("event_id", Integer, ForeignKey("events.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "character_id", Integer, ForeignKey("characters.id", ondelete="CASCADE"), primary_key=True
    ),
)


class Event(Base):
    """Acontecimiento del universo: append-only (sin update/delete en el servicio).

    Referencias por nombre del LLM resueltas a FKs por propose_validate (P2/P9).
    """

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    chapter_id: Mapped[int] = mapped_column(
        ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(String(100), nullable=False)  # P1: convención abierta
    description: Mapped[str] = mapped_column(Text, nullable=False)
    location_id: Mapped[int | None] = mapped_column(
        ForeignKey("locations.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    chapter: Mapped["Chapter"] = relationship(back_populates="events", lazy="selectin")
    location: Mapped["Location | None"] = relationship(lazy="selectin")
    characters: Mapped[list["Character"]] = relationship(  # noqa: F821
        "Character", secondary=event_characters, lazy="selectin"
    )
