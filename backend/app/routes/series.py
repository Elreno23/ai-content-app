"""Router de Series (CRUD).

Los repositorios hacen flush sin commit: el router es el límite de la
transacción de negocio en las operaciones CRUD (DEC-043).
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.connection import get_db
from app.repositories.series_repository import SeriesRepository
from app.schemas.api_models import SeriesIn, SeriesOut, SeriesUpdateIn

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
