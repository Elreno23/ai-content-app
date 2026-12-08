from abc import ABC, abstractmethod

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.series_definition import SeriesDefinition


class BaseSeriesDefinitionRepository(ABC):
    @abstractmethod
    async def create(
        self,
        series_id: int,
        version_number: int,
        payload: dict,
        *,
        status: str = "proposed",
        source: str = "llm",
        brief: dict | None = None,
    ) -> SeriesDefinition:
        raise NotImplementedError

    @abstractmethod
    async def get(self, definition_id: int) -> SeriesDefinition | None:
        raise NotImplementedError

    @abstractmethod
    async def list_by_series(self, series_id: int) -> list[SeriesDefinition]:
        raise NotImplementedError

    @abstractmethod
    async def next_version_number(self, series_id: int) -> int:
        raise NotImplementedError

    @abstractmethod
    async def active_version(self, series_id: int) -> SeriesDefinition | None:
        raise NotImplementedError

    @abstractmethod
    async def supersede_active(self, series_id: int) -> None:
        raise NotImplementedError


class SeriesDefinitionRepository(BaseSeriesDefinitionRepository):
    """Persistencia de `SeriesDefinition`. Flush sin commit."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        series_id: int,
        version_number: int,
        payload: dict,
        *,
        status: str = "proposed",
        source: str = "llm",
        brief: dict | None = None,
    ) -> SeriesDefinition:
        definition = SeriesDefinition(
            series_id=series_id,
            version_number=version_number,
            payload=payload,
            status=status,
            source=source,
            brief=brief,
        )
        self.db.add(definition)
        await self.db.flush()
        return definition

    async def get(self, definition_id: int) -> SeriesDefinition | None:
        return await self.db.get(SeriesDefinition, definition_id)

    async def list_by_series(self, series_id: int) -> list[SeriesDefinition]:
        return (await self.db.scalars(
            select(SeriesDefinition)
            .where(SeriesDefinition.series_id == series_id)
            .order_by(SeriesDefinition.version_number)
        )).all()

    async def next_version_number(self, series_id: int) -> int:
        current = await self.db.scalar(
            select(func.max(SeriesDefinition.version_number)).where(
                SeriesDefinition.series_id == series_id
            )
        )
        return (current or 0) + 1

    async def active_version(self, series_id: int) -> SeriesDefinition | None:
        return await self.db.scalar(
            select(SeriesDefinition).where(
                SeriesDefinition.series_id == series_id,
                SeriesDefinition.status == "approved",
            )
        )

    async def supersede_active(self, series_id: int) -> None:
        active = await self.active_version(series_id)
        if active is not None:
            active.status = "superseded"
            await self.db.flush()
