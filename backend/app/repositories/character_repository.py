from abc import ABC, abstractmethod

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.character import Character


class BaseCharacterRepository(ABC):
    @abstractmethod
    async def create(
        self,
        series_id: int,
        name: str,
        description: str | None = None,
        appearance_prompt: str | None = None,
        visual_refs: dict | None = None,
    ) -> Character:
        raise NotImplementedError

    @abstractmethod
    async def get(self, character_id: int) -> Character | None:
        raise NotImplementedError

    @abstractmethod
    async def find_by_name(self, series_id: int, name: str) -> Character | None:
        raise NotImplementedError

    @abstractmethod
    async def list_by_series(self, series_id: int) -> list[Character]:
        raise NotImplementedError

    @abstractmethod
    async def delete(self, character_id: int) -> bool:
        raise NotImplementedError


class CharacterRepository(BaseCharacterRepository):
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        series_id: int,
        name: str,
        description: str | None = None,
        appearance_prompt: str | None = None,
        visual_refs: dict | None = None,
    ) -> Character:
        character = Character(
            series_id=series_id,
            name=name,
            description=description,
            appearance_prompt=appearance_prompt,
            visual_refs=visual_refs,
        )
        self.db.add(character)
        await self.db.flush()
        return character

    async def get(self, character_id: int) -> Character | None:
        return await self.db.get(Character, character_id)

    async def find_by_name(self, series_id: int, name: str) -> Character | None:
        return await self.db.scalar(
            select(Character).where(
                Character.series_id == series_id,
                func.lower(Character.name) == func.lower(name),
            )
        )

    async def list_by_series(self, series_id: int) -> list[Character]:
        result = await self.db.scalars(
            select(Character)
            .where(Character.series_id == series_id)
            .order_by(Character.name)
        )
        return list(result)

    async def delete(self, character_id: int) -> bool:
        character = await self.get(character_id)
        if character is None:
            return False
        await self.db.delete(character)
        await self.db.flush()
        return True
