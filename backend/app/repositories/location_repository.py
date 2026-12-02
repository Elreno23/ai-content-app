from abc import ABC, abstractmethod

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.location import Location


class BaseLocationRepository(ABC):
    @abstractmethod
    async def create(
        self,
        series_id: int,
        name: str,
        description: str | None = None,
        visual_prompt: str | None = None,
    ) -> Location:
        raise NotImplementedError

    @abstractmethod
    async def get(self, location_id: int) -> Location | None:
        raise NotImplementedError

    @abstractmethod
    async def find_by_name(self, series_id: int, name: str) -> Location | None:
        raise NotImplementedError

    @abstractmethod
    async def list_by_series(self, series_id: int) -> list[Location]:
        raise NotImplementedError

    @abstractmethod
    async def delete(self, location_id: int) -> bool:
        raise NotImplementedError


class LocationRepository(BaseLocationRepository):
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        series_id: int,
        name: str,
        description: str | None = None,
        visual_prompt: str | None = None,
    ) -> Location:
        location = Location(
            series_id=series_id,
            name=name,
            description=description,
            visual_prompt=visual_prompt,
        )
        self.db.add(location)
        await self.db.flush()
        return location

    async def get(self, location_id: int) -> Location | None:
        return await self.db.get(Location, location_id)

    async def find_by_name(self, series_id: int, name: str) -> Location | None:
        return await self.db.scalar(
            select(Location).where(
                Location.series_id == series_id,
                func.lower(Location.name) == func.lower(name),
            )
        )

    async def list_by_series(self, series_id: int) -> list[Location]:
        result = await self.db.scalars(
            select(Location)
            .where(Location.series_id == series_id)
            .order_by(Location.name)
        )
        return list(result)

    async def delete(self, location_id: int) -> bool:
        location = await self.get(location_id)
        if location is None:
            return False
        await self.db.delete(location)
        await self.db.flush()
        return True
