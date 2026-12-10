"""Router de Seasons (CRUD anidado bajo series).

number opcional en POST: None = siguiente número disponible.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

import app.dependencies as deps
from app.core.exceptions import NotFoundError
from app.db.connection import get_db
from app.repositories.series_repository import SeriesRepository
from app.repositories.chapter_repository import ChapterRepository
from app.repositories.season_repository import SeasonRepository
from app.schemas.api_models import (
    SeasonIn,
    SeasonOut,
    SeasonPlanApprovalIn,
    SeasonPlanGenerateIn,
    SeasonPlanOut,
    SeasonPlanProposalOut,
)
from app.services.narrative.season_service import SeasonService

router = APIRouter(prefix="/series/{series_id}/seasons", tags=["seasons"])


async def _repos(
    db: AsyncSession = Depends(get_db),
) -> tuple[SeriesRepository, SeasonRepository]:
    return SeriesRepository(db), SeasonRepository(db)


@router.post("", response_model=SeasonOut, status_code=status.HTTP_201_CREATED)
async def create_season(
    series_id: int,
    body: SeasonIn,
    repos: tuple[SeriesRepository, SeasonRepository] = Depends(_repos),
    db: AsyncSession = Depends(get_db),
) -> SeasonOut:
    series_repo, season_repo = repos
    serie = await series_repo.get(series_id)
    if serie is None:
        raise NotFoundError(f"La serie {series_id} no existe.")
    number = body.number or await season_repo.next_number(series_id)
    season = await season_repo.create(series_id, number, body.title)
    await db.commit()
    return season


@router.get("", response_model=list[SeasonOut])
async def list_seasons(
    series_id: int,
    repos: tuple[SeriesRepository, SeasonRepository] = Depends(_repos),
) -> list[SeasonOut]:
    series_repo, season_repo = repos
    series = await series_repo.get(series_id)
    if series is None:
        raise NotFoundError(f"La serie {series_id} no existe.")
    return await season_repo.list_by_series(series_id)


seasons_router = APIRouter(prefix="/seasons", tags=["seasons"])


async def _season_service(
    db: AsyncSession = Depends(get_db),
    provider=Depends(deps.get_ollama_provider),
) -> SeasonService:
    return SeasonService(db, provider)


@seasons_router.post("/{season_id}/plan/generate", response_model=SeasonPlanProposalOut)
async def generate_season_plan(
    season_id: int,
    body: SeasonPlanGenerateIn | None = None,
    service: SeasonService = Depends(_season_service),
) -> SeasonPlanProposalOut:
    """Propuesta de arco SIN persistencia (DEC-053): el frontend la retiene."""
    hints = body.hints.model_dump() if body and body.hints else None
    return await service.generate_season_plan(season_id, hints)


@seasons_router.post("/{season_id}/plan/approve", response_model=SeasonPlanOut)
async def approve_season_plan(
    season_id: int,
    body: SeasonPlanApprovalIn,
    service: SeasonService = Depends(_season_service),
) -> SeasonPlanOut:
    """Aprueba la propuesta: persiste el arco en seasons.arc (1 transacción)."""
    season = await service.approve_season_plan(season_id, body.plan)
    return SeasonPlanOut(season_id=season.id, arc=season.arc)


@seasons_router.get("/{season_id}/plan", response_model=SeasonPlanOut)
async def get_season_plan(
    season_id: int,
    repos: tuple[SeriesRepository, SeasonRepository] = Depends(_repos),
) -> SeasonPlanOut:
    season_repo = repos[1]
    season = await season_repo.get(season_id)
    if season is None:
        raise NotFoundError(f"La temporada {season_id} no existe.")
    if season.arc is None:
        raise NotFoundError("La temporada no tiene plan aprobado.")
    return SeasonPlanOut(season_id=season.id, arc=season.arc)


@seasons_router.get("/{season_id}", response_model=SeasonOut)
async def get_season(season_id: int, db: AsyncSession = Depends(get_db)) -> SeasonOut:
    season = await SeasonRepository(db).get(season_id)
    if season is None:
        raise NotFoundError(f"La temporada {season_id} no existe.")
    return season


@seasons_router.delete("/{season_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_season(
    season_id: int, db: AsyncSession = Depends(get_db)
) -> None:
    repo = SeasonRepository(db)
    if await repo.get(season_id) is None:
        raise NotFoundError(f"La temporada {season_id} no existe.")
    # Protección de integridad histórica (DEC-054): una temporada con
    # capítulos desarrollados/aprobados no se elimina (arrastraría en
    # cascada escenas, beats, generaciones y resumen rodante).
    chapter_repo = ChapterRepository(db)
    chapters = await chapter_repo.list_by_season(season_id)
    if any(c.narrative_status != "planned" for c in chapters):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="La temporada tiene contenido desarrollado y no puede "
                   "eliminarse (integridad histórica).",
        )
    if not await repo.delete(season_id):
        raise NotFoundError(f"La temporada {season_id} no existe.")
    await db.commit()
