from abc import ABC, abstractmethod

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.character import Character
from app.models.character_relationship import CharacterRelationship


class BaseRelationshipRepository(ABC):
    @abstractmethod
    async def create(
        self,
        series_id: int,
        character_a_id: int,
        character_b_id: int,
        type: str,
        state: str,
        history: str | None = None,
    ) -> CharacterRelationship:
        raise NotImplementedError

    @abstractmethod
    async def list_by_series(self, series_id: int) -> list[CharacterRelationship]:
        raise NotImplementedError


class RelationshipRepository(BaseRelationshipRepository):
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        series_id: int,
        character_a_id: int,
        character_b_id: int,
        type: str,
        state: str,
        history: str | None = None,
    ) -> CharacterRelationship:
        a, b = sorted((character_a_id, character_b_id))
        rel = CharacterRelationship(
            series_id=series_id,
            character_a_id=a,
            character_b_id=b,
            type=type,
            state=state,
            history=history,
        )
        self.db.add(rel)
        await self.db.flush()
        return rel

    async def list_by_series(self, series_id: int) -> list[CharacterRelationship]:
        result = await self.db.scalars(
            select(CharacterRelationship).where(
                CharacterRelationship.series_id == series_id
            )
        )
        return list(result)
