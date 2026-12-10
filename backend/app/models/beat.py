from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.character import Character
    from app.models.scene import Scene
    from app.models.shot import Shot

beat_characters = Table(
    "beat_characters",
    Base.metadata,
    Column("beat_id", Integer, ForeignKey("beats.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "character_id", Integer, ForeignKey("characters.id", ondelete="CASCADE"), primary_key=True
    ),
)


class Beat(Base):
    __tablename__ = "beats"
    __table_args__ = (
        CheckConstraint("number >= 1", name="ck_beats_number_positive"),
        UniqueConstraint("scene_id", "number", name="uq_beats_scene_number"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    scene_id: Mapped[int] = mapped_column(
        ForeignKey("scenes.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    scene: Mapped["Scene"] = relationship(back_populates="beats", lazy="selectin")
    characters: Mapped[list["Character"]] = relationship(  # noqa: F821
        "Character", secondary=beat_characters, lazy="selectin"
    )
    shots: Mapped[list["Shot"]] = relationship(  # noqa: F821
        back_populates="beat", lazy="selectin", passive_deletes="all"
    )
