"""Router de Shots (creación y despacho a ComfyUI) y Generations (ciclo de vida).

- POST /beats/{id}/shots: VisualService.create_shot (puerta narrative_approved).
- POST /shots/{id}/dispatch: VisualService.dispatch_shot (crea Generation).
- POST /generations/{id}/poll: GenerationService.poll_generation (muta estado).
- approve/reject: GenerationService (transiciones 'done' -> 'approved'/'rejected').
"""

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.connection import get_db
from app.dependencies import get_generation_service, get_visual_service
from app.repositories.beat_repository import BeatRepository
from app.repositories.generation_repository import GenerationRepository
from app.repositories.shot_repository import ShotRepository
from app.schemas.api_models import DispatchIn, GenerationOut, ShotIn, ShotOut
from app.services.narrative.generation_service import GenerationService
from app.services.narrative.visual_service import VisualService

beats_router = APIRouter(prefix="/beats", tags=["shots"])
shots_router = APIRouter(prefix="/shots", tags=["shots"])
generations_router = APIRouter(prefix="/generations", tags=["generations"])


async def _beat_repo(db: AsyncSession = Depends(get_db)) -> BeatRepository:
    return BeatRepository(db)


async def _shot_repo(db: AsyncSession = Depends(get_db)) -> ShotRepository:
    return ShotRepository(db)


async def _generation_repo(
    db: AsyncSession = Depends(get_db),
) -> GenerationRepository:
    return GenerationRepository(db)


@beats_router.post("/{beat_id}/shots", response_model=ShotOut, status_code=status.HTTP_201_CREATED)
async def create_shot(
    beat_id: int,
    body: ShotIn,
    service: VisualService = Depends(get_visual_service),
) -> ShotOut:
    return await service.create_shot(beat_id, body.description)


@beats_router.get("/{beat_id}/shots", response_model=list[ShotOut])
async def list_shots(
    beat_id: int,
    beat_repo: BeatRepository = Depends(_beat_repo),
    repo: ShotRepository = Depends(_shot_repo),
) -> list[ShotOut]:
    if await beat_repo.get(beat_id) is None:
        raise NotFoundError(f"El beat {beat_id} no existe.")
    return await repo.list_by_beat(beat_id)


@shots_router.get("/{shot_id}", response_model=ShotOut)
async def get_shot(shot_id: int, repo: ShotRepository = Depends(_shot_repo)) -> ShotOut:
    shot = await repo.get(shot_id)
    if shot is None:
        raise NotFoundError(f"El shot {shot_id} no existe.")
    return shot


@shots_router.post(
    "/{shot_id}/dispatch", response_model=GenerationOut, status_code=status.HTTP_201_CREATED
)
async def dispatch_shot(
    shot_id: int,
    body: DispatchIn | None = None,
    service: VisualService = Depends(get_visual_service),
) -> GenerationOut:
    use_llm_prompt = body.use_llm_prompt if body is not None else True
    result = await service.dispatch_shot(shot_id, use_llm_prompt=use_llm_prompt)
    return result.generation


@shots_router.get("/{shot_id}/generations", response_model=list[GenerationOut])
async def list_generations(
    shot_id: int, repo: ShotRepository = Depends(_shot_repo)
) -> list[GenerationOut]:
    if await repo.get(shot_id) is None:
        raise NotFoundError(f"El shot {shot_id} no existe.")
    gen_repo = GenerationRepository(repo.db)
    return await gen_repo.list_by_shot(shot_id)


@generations_router.get("/{generation_id}", response_model=GenerationOut)
async def get_generation(
    generation_id: int, repo: GenerationRepository = Depends(_generation_repo)
) -> GenerationOut:
    generation = await repo.get(generation_id)
    if generation is None:
        raise NotFoundError(f"La generación {generation_id} no existe.")
    return generation


@generations_router.post("/{generation_id}/poll", response_model=GenerationOut)
async def poll_generation(
    generation_id: int,
    service: GenerationService = Depends(get_generation_service),
) -> GenerationOut:
    return await service.poll_generation(generation_id)


@generations_router.post("/{generation_id}/approve", response_model=GenerationOut)
async def approve_generation(
    generation_id: int,
    service: GenerationService = Depends(get_generation_service),
) -> GenerationOut:
    return await service.approve_generation(generation_id)


@generations_router.post("/{generation_id}/reject", response_model=GenerationOut)
async def reject_generation(
    generation_id: int,
    service: GenerationService = Depends(get_generation_service),
) -> GenerationOut:
    return await service.reject_generation(generation_id)
