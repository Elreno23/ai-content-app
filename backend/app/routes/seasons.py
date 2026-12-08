"""Router de Seasons (CRUD anidado bajo series).

number opcional en POST: None = siguiente número disponible.
"""

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.connection import get_db
from app.repositories.series_repository import SeriesRepository
from app.repositories.season_repository import SeasonRepository
from app.schemas.api_models import SeasonIn, SeasonOut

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
    if not await repo.delete(season_id):
        raise NotFoundError(f"La temporada {season_id} no existe.")
    await db.commit()
