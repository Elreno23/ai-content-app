from abc import ABC, abstractmethod

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.character import Character
from app.models.event import Event, event_characters
from app.models.location import Location


class BaseEventRepository(ABC):
    @abstractmethod
    async def create(
        self,
        chapter_id: int,
        type: str,
        description: str,
        location_id: int | None,
        characters: list[Character],
    ) -> Event:
        raise NotImplementedError

    @abstractmethod
    async def list_by_chapter(self, chapter_id: int) -> list[Event]:
        raise NotImplementedError


class EventRepository(BaseEventRepository):
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        chapter_id: int,
        type: str,
        description: str,
        location_id: int | None,
        characters: list[Character],
    ) -> Event:
        event = Event(
            chapter_id=chapter_id,
            type=type,
            description=description,
            location_id=location_id,
            characters=characters,
        )
        self.db.add(event)
        await self.db.flush()
        return event

    async def list_by_chapter(self, chapter_id: int) -> list[Event]:
        result = await self.db.scalars(
            select(Event).where(Event.chapter_id == chapter_id).order_by(Event.id)
        )
        return list(result)
