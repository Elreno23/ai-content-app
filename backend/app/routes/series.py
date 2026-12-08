"""Router de Series (CRUD + flujo de definición por LLM, DEC-049).

CRUD: el router es el límite de la transacción (DEC-043). El flujo de
definición: POST /generate = propuesta SIN estado (solo LLM + validación);
POST /define = aprobación que crea la serie en una transacción del servicio.
La biblia es write-once (DEC-048/R1.5): PATCH con bible -> 422.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NarrativeStateError, NotFoundError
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
    SeriesUpdateIn,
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


@router.patch("/{series_id}", response_model=SeriesOut)
async def update_series(
    series_id: int,
    body: SeriesUpdateIn,
    repo: SeriesRepository = Depends(_repo),
    db: AsyncSession = Depends(get_db),
) -> SeriesOut:
    if body.name is None and body.bible is None and body.max_chapters_per_season is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="PATCH sin campos: incluya al menos un campo a modificar.",
        )
    if body.bible is not None:
        # Identidad narrativa write-once (DEC-048/R1.5): la biblia se fija
        # al crear la serie (manual o vía propuesta aprobada) y no se edita.
        raise NarrativeStateError(
            "La biblia es write-once (DEC-048): no puede modificarse "
            "mediante PATCH una vez creada la serie."
        )
    series = await repo.update(
        series_id,
        name=body.name,
        bible=body.bible,
        max_chapters_per_season=body.max_chapters_per_season,
    )
    if series is None:
        raise NotFoundError(f"La serie {series_id} no existe.")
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
