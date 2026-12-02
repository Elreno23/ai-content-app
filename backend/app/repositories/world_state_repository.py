from abc import ABC, abstractmethod

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chapter import Chapter
from app.models.event import Event
from app.models.season import Season
from app.models.rolling_summary import RollingSummary
from app.models.world_state_snapshot import WorldStateSnapshot


class BaseWorldStateRepository(ABC):
    @abstractmethod
    async def save_snapshot(self, chapter_id: int, payload: dict) -> WorldStateSnapshot:
        raise NotImplementedError

    @abstractmethod
    async def get_snapshot(self, chapter_id: int) -> WorldStateSnapshot | None:
        raise NotImplementedError

    @abstractmethod
    async def get_latest_snapshot_for_series(self, series_id: int) -> WorldStateSnapshot | None:
        raise NotImplementedError

    @abstractmethod
    async def upsert_rolling_summary(self, season_id: int, summary: str) -> RollingSummary:
        raise NotImplementedError

    @abstractmethod
    async def get_rolling_summary(self, season_id: int) -> RollingSummary | None:
        raise NotImplementedError


class WorldStateRepository(BaseWorldStateRepository):
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def save_snapshot(self, chapter_id: int, payload: dict) -> WorldStateSnapshot:
        snapshot = WorldStateSnapshot(chapter_id=chapter_id, payload=payload)
        self.db.add(snapshot)
        await self.db.flush()
        return snapshot

    async def get_snapshot(self, chapter_id: int) -> WorldStateSnapshot | None:
        return await self.db.scalar(
            select(WorldStateSnapshot).where(
                WorldStateSnapshot.chapter_id == chapter_id
            )
        )

    async def get_latest_snapshot_for_series(self, series_id: int) -> WorldStateSnapshot | None:
        return await self.db.scalar(
            select(WorldStateSnapshot)
            .join(Chapter, WorldStateSnapshot.chapter_id == Chapter.id)
            .join(Season, Chapter.season_id == Season.id)
            .where(Season.series_id == series_id)
            .order_by(WorldStateSnapshot.id.desc())
            .limit(1)
        )

    async def upsert_rolling_summary(self, season_id: int, summary: str) -> RollingSummary:
        existing = await self.get_rolling_summary(season_id)
        if existing is not None:
            existing.summary = summary
            await self.db.flush()
            return existing
        rolling = RollingSummary(season_id=season_id, summary=summary)
        self.db.add(rolling)
        await self.db.flush()
        return rolling

    async def get_rolling_summary(self, season_id: int) -> RollingSummary | None:
        return await self.db.scalar(
            select(RollingSummary).where(RollingSummary.season_id == season_id)
        )
