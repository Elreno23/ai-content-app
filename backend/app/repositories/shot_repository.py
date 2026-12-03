from abc import ABC, abstractmethod

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.shot import Shot


class BaseShotRepository(ABC):
    @abstractmethod
    async def create(
        self, beat_id: int, number: int, description: str
    ) -> Shot:
        raise NotImplementedError

    @abstractmethod
    async def get(self, shot_id: int) -> Shot | None:
        raise NotImplementedError

    @abstractmethod
    async def list_by_beat(self, beat_id: int) -> list[Shot]:
        raise NotImplementedError

    @abstractmethod
    async def next_number(self, beat_id: int) -> int:
        raise NotImplementedError


class ShotRepository(BaseShotRepository):
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(self, beat_id: int, number: int, description: str) -> Shot:
        shot = Shot(beat_id=beat_id, number=number, description=description)
        self.db.add(shot)
        await self.db.flush()
        return shot

    async def get(self, shot_id: int) -> Shot | None:
        return await self.db.get(Shot, shot_id)

    async def list_by_beat(self, beat_id: int) -> list[Shot]:
        result = await self.db.scalars(
            select(Shot).where(Shot.beat_id == beat_id).order_by(Shot.number)
        )
        return list(result)

    async def next_number(self, beat_id: int) -> int:
        current = await self.db.scalar(
            select(func.max(Shot.number)).where(Shot.beat_id == beat_id)
        )
        return (current or 0) + 1
