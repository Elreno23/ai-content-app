"""Router de Series (creación/consulta + flujo de definición por LLM, DEC-049).

La serie es completamente inmutable desde su creación (DEC-051): NO existe
operación de actualización (sin PATCH). El flujo de definición: POST /generate
= propuesta SIN estado (solo LLM + validación); POST /define = aprobación que
crea la serie en una transacción del servicio.
"""

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.connection import get_db
from app.dependencies import get_series_service
from app.repositories.series_repository import SeriesRepository
from app.schemas.api_models import (
    CharacterOut,
    LocationOut,
    SeriesApprovalIn,
    SeriesCreatedOut,
    SeriesGenerateIn,
    SeriesIn,
    SeriesOut,
    SeriesProposalOut,
)
from app.services.narrative.series_service import SeriesService

router = APIRouter(prefix="/series", tags=["series"])


async def _repo(db: AsyncSession = Depends(get_db)) -> SeriesRepository:
    return SeriesRepository(db)


@router.post("", response_model=SeriesOut, status_code=status.HTTP_201_CREATED)
async def create_series(
    body: SeriesIn,
    repo: SeriesRepository = Depends(_repo),
    db: AsyncSession = Depends(get_db),
) -> SeriesOut:
    series = await repo.create(body.name, body.bible, body.max_chapters_per_season)
    await db.commit()
    return series


# --- Definición de serie: LLM propone (stateless), humano aprueba ---


@router.post("/generate", response_model=SeriesProposalOut)
async def generate_series_proposal(
    body: SeriesGenerateIn,
    service: SeriesService = Depends(get_series_service),
) -> SeriesProposalOut:
    """Propuesta narrativa SIN persistencia: el frontend la retiene para
    revisión. Rechazada se descarta; aprobada se envía a POST /series/define."""
    return await service.generate_proposal(
        body.brief, body.hints.model_dump() if body.hints else None
    )


@router.post(
    "/define", response_model=SeriesCreatedOut, status_code=status.HTTP_201_CREATED
)
async def define_series_from_proposal(
    body: SeriesApprovalIn,
    service: SeriesService = Depends(get_series_service),
) -> SeriesCreatedOut:
    """Aprueba una propuesta: revalida, crea la serie con biblia write-once
    y materializa el catálogo. Una transacción, rollback total."""
    series, characters, locations = await service.approve_proposal(
        body.definition,
        name=body.name,
        max_chapters_per_season=body.max_chapters_per_season,
    )
    return SeriesCreatedOut(
        series=series,
        characters=[CharacterOut.model_validate(c) for c in characters],
        locations=[LocationOut.model_validate(l) for l in locations],
    )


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


@router.delete("/{series_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_series(
    series_id: int,
    repo: SeriesRepository = Depends(_repo),
    db: AsyncSession = Depends(get_db),
) -> None:
    if not await repo.delete(series_id):
        raise NotFoundError(f"La serie {series_id} no existe.")
    await db.commit()
