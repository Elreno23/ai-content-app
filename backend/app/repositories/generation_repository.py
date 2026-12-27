from abc import ABC, abstractmethod

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.generation import Generation


class BaseGenerationRepository(ABC):
    @abstractmethod
    async def create(
        self,
        shot_id: int,
        attempt_number: int,
        prompt_text: str,
        workflow_snapshot: dict,
        params: dict,
        prompt_id: str | None = None,
    ) -> Generation:
        raise NotImplementedError

    @abstractmethod
    async def get(self, generation_id: int) -> Generation | None:
        raise NotImplementedError

    @abstractmethod
    async def list_by_shot(self, shot_id: int) -> list[Generation]:
        raise NotImplementedError

    @abstractmethod
    async def list_poll_candidates(self) -> list[Generation]:
        raise NotImplementedError

    @abstractmethod
    async def claim_queued(self, generation_id: int) -> bool:
        raise NotImplementedError

    @abstractmethod
    async def next_attempt_number(self, shot_id: int) -> int:
        raise NotImplementedError

    @abstractmethod
    async def approved_for_shot(self, shot_id: int) -> Generation | None:
        raise NotImplementedError


class GenerationRepository(BaseGenerationRepository):
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(
        self,
        shot_id: int,
        attempt_number: int,
        prompt_text: str,
        workflow_snapshot: dict,
        params: dict,
        prompt_id: str | None = None,
    ) -> Generation:
        generation = Generation(
            shot_id=shot_id,
            attempt_number=attempt_number,
            prompt_text=prompt_text,
            workflow_snapshot=workflow_snapshot,
            params=params,
            prompt_id=prompt_id,
        )
        self.db.add(generation)
        await self.db.flush()
        return generation

    async def get(self, generation_id: int) -> Generation | None:
        return await self.db.get(Generation, generation_id)

    async def list_by_shot(self, shot_id: int) -> list[Generation]:
        return (
            await self.db.scalars(
                select(Generation)
                .where(Generation.shot_id == shot_id)
                .order_by(Generation.attempt_number)
            )
        ).all()

    async def list_poll_candidates(self) -> list[Generation]:
        """Generaciones que el worker debe atender (W-01, SPEC §8.3).

        'queued': nunca polleadas. 'rendering': en curso o en recuperación
        tras un reinicio (el scan las re-pollea para descargar o abandonar).
        Estados terminales excluidos. Orden por id: determinista y estable
        entre ciclos. El filtro usa el índice de `status`.
        """
        return (
            await self.db.scalars(
                select(Generation)
                .where(Generation.status.in_(("queued", "rendering")))
                .order_by(Generation.id)
            )
        ).all()

    async def claim_queued(self, generation_id: int) -> bool:
        """Reclamación atómica (W-02, CAS): marca 'rendering' solo si la
        generación sigue 'queued'. rowcount 1 = reclamada por este worker;
        0 = otro proceso se la llevó (o ya no es reclamable). Las 'rendering'
        no se reclaman aquí: las atiende el scan de recuperación."""
        result = await self.db.execute(
            update(Generation)
            .where(Generation.id == generation_id, Generation.status == "queued")
            .values(status="rendering")
        )
        return result.rowcount > 0

    async def next_attempt_number(self, shot_id: int) -> int:
        current = await self.db.scalar(
            select(func.max(Generation.attempt_number)).where(Generation.shot_id == shot_id)
        )
        return (current or 0) + 1

    async def approved_for_shot(self, shot_id: int) -> Generation | None:
        return await self.db.scalar(
            select(Generation).where(
                Generation.shot_id == shot_id,
                Generation.status == "approved",
            )
        )
