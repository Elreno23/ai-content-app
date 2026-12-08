"""Router de Series (CRUD + definición de serie por LLM, PL-A1).

Los repositorios hacen flush sin commit: el router es el límite de la
transacción de negocio en las operaciones CRUD (DEC-043); la generación y
aprobación de definiciones pasan por SeriesService (límite del servicio).
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NarrativeStateError, NotFoundError
from app.db.connection import get_db
from app.dependencies import get_series_service
from app.repositories.series_definition_repository import SeriesDefinitionRepository
from app.repositories.series_repository import SeriesRepository
from app.schemas.api_models import (
    ApproveDefinitionOutcome,
    CharacterOut,
    SeriesDefinitionOut,
    SeriesGenerateIn,
    SeriesIn,
    SeriesOut,
    SeriesUpdateIn,
)
from app.services.narrative.series_service import SeriesService

router = APIRouter(prefix="/series", tags=["series"])


async def _repo(db: AsyncSession = Depends(get_db)) -> SeriesRepository:
    return SeriesRepository(db)


async def _definition_repo(
    db: AsyncSession = Depends(get_db),
) -> SeriesDefinitionRepository:
    return SeriesDefinitionRepository(db)


@router.post("", response_model=SeriesOut, status_code=status.HTTP_201_CREATED)
async def create_series(
    body: SeriesIn,
    repo: SeriesRepository = Depends(_repo),
    db: AsyncSession = Depends(get_db),
) -> SeriesOut:
    series = await repo.create(body.name, body.bible, body.max_chapters_per_season)
    await db.commit()
    return series


# --- Definición de serie (PL-A1: LLM propone, humano aprueba) ---


@router.post("/generate", response_model=SeriesDefinitionOut)
async def generate_series_from_scratch(
    body: SeriesGenerateIn,
    service: SeriesService = Depends(get_series_service),
) -> SeriesDefinitionOut:
    _, definition = await service.generate_definition(
        None, body.brief, body.hints.model_dump() if body.hints else None
    )
    return definition


@router.post("/{series_id}/definitions/generate", response_model=SeriesDefinitionOut)
async def generate_series_definition_version(
    series_id: int,
    body: SeriesGenerateIn,
    service: SeriesService = Depends(get_series_service),
) -> SeriesDefinitionOut:
    _, definition = await service.generate_definition(
        series_id, body.brief, body.hints.model_dump() if body.hints else None
    )
    return definition


@router.post(
    "/{series_id}/definitions/{definition_id}/approve",
    response_model=ApproveDefinitionOutcome,
)
async def approve_series_definition(
    series_id: int,
    definition_id: int,
    service: SeriesService = Depends(get_series_service),
) -> ApproveDefinitionOutcome:
    if await service.get_definition(definition_id) is None:
        raise NotFoundError(f"La definición {definition_id} no existe.")
    series, definition, characters = await service.approve_definition(definition_id)
    if series.id != series_id:
        raise NotFoundError(
            f"La definición {definition_id} no pertenece a la serie {series_id}."
        )
    return ApproveDefinitionOutcome(
        series=series,
        definition=definition,
        characters=[CharacterOut.model_validate(c) for c in characters],
    )


@router.get("/{series_id}/definitions", response_model=list[SeriesDefinitionOut])
async def list_series_definitions(
    series_id: int,
    service: SeriesService = Depends(get_series_service),
) -> list[SeriesDefinitionOut]:
    return await service.list_definitions(series_id)


@router.get(
    "/{series_id}/definitions/{definition_id}", response_model=SeriesDefinitionOut
)
async def get_series_definition(
    series_id: int,
    definition_id: int,
    service: SeriesService = Depends(get_series_service),
) -> SeriesDefinitionOut:
    definition = await service.get_definition(definition_id)
    if definition.series_id != series_id:
        raise NotFoundError(
            f"La definición {definition_id} no pertenece a la serie {series_id}."
        )
    return definition


@router.get("", response_model=list[SeriesOut])
async def list_series(repo: SeriesRepository = Depends(_repo)) -> list[SeriesOut]:
    return await repo.list_all()


@router.get("/{series_id}", response_model=SeriesOut)
async def get_series(
    series_id: int, repo: SeriesRepository = Depends(_repo)
) -> SeriesOut:
    series = await repo.get(series_id)
    if series is None:
        raise NotFoundError(f"La serie {series_id} no existe.")
    return series


@router.patch("/{series_id}", response_model=SeriesOut)
async def update_series(
    series_id: int,
    body: SeriesUpdateIn,
    repo: SeriesRepository = Depends(_repo),
    definition_repo: SeriesDefinitionRepository = Depends(_definition_repo),
    db: AsyncSession = Depends(get_db),
) -> SeriesOut:
    if body.name is None and body.bible is None and body.max_chapters_per_season is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="PATCH sin campos: incluya al menos un campo a modificar.",
        )
    series = await repo.update(
        series_id,
        name=body.name,
        bible=body.bible,
        max_chapters_per_season=body.max_chapters_per_season,
    )
    if series is None:
        raise NotFoundError(f"La serie {series_id} no existe.")
    if body.bible is not None:
        # PATCH manual de la biblia = nueva versión de definición aprobada
        # directamente por el usuario (DEC-045; decisión del usuario en PL-A1).
        # Con la identidad narrativa congelada (DEC-048): bloqueado.
        if await definition_repo.active_version(series_id) is not None:
            raise NarrativeStateError(
                "La identidad narrativa de la serie está congelada (DEC-048): "
                "la biblia no puede modificarse mediante PATCH."
            )
        try:
            version = await definition_repo.next_version_number(series_id)
            await definition_repo.supersede_active(series_id)
            await definition_repo.create(
                series_id,
                version,
                body.bible,
                status="approved",
                source="manual",
            )
            await db.commit()
        except IntegrityError as e:
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "No se pudo actualizar la biblia: la serie ya tiene una "
                    "versión aprobada activa (integridad de PostgreSQL). "
                    "Vuelve a intentarlo."
                ),
            ) from e
        return series
    await db.commit()
    return series


@router.delete("/{series_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_series(
    series_id: int,
    repo: SeriesRepository = Depends(_repo),
    db: AsyncSession = Depends(get_db),
) -> None:
    if not await repo.delete(series_id):
        raise NotFoundError(f"La serie {series_id} no existe.")
    await db.commit()
