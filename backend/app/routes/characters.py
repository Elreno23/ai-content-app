"""Router de Characters y Locations (catálogo por serie, CRUD)."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.connection import get_db
from app.repositories.character_repository import CharacterRepository
from app.repositories.location_repository import LocationRepository
from app.repositories.series_repository import SeriesRepository
from app.schemas.api_models import (
    CharacterIn,
    CharacterOut,
    LocationIn,
    LocationOut,
)

router = APIRouter(tags=["catalog"])


async def _series_repo(db: AsyncSession = Depends(get_db)) -> SeriesRepository:
    return SeriesRepository(db)


async def _char_repo(db: AsyncSession = Depends(get_db)) -> CharacterRepository:
    return CharacterRepository(db)


async def _loc_repo(db: AsyncSession = Depends(get_db)) -> LocationRepository:
    return LocationRepository(db)


@router.post(
    "/series/{series_id}/characters",
    response_model=CharacterOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_character(
    series_id: int,
    body: CharacterIn,
    series_repo: SeriesRepository = Depends(_series_repo),
    repo: CharacterRepository = Depends(_char_repo),
    db: AsyncSession = Depends(get_db),
) -> CharacterOut:
    if await series_repo.get(series_id) is None:
        raise NotFoundError(f"La serie {series_id} no existe.")
    character = await repo.create(
        series_id, body.name, body.description, body.appearance_prompt
    )
    await db.commit()
    return character


@router.get("/series/{series_id}/characters", response_model=list[CharacterOut])
async def list_characters(
    series_id: int,
    series_repo: SeriesRepository = Depends(_series_repo),
    repo: CharacterRepository = Depends(_char_repo),
) -> list[CharacterOut]:
    if await series_repo.get(series_id) is None:
        raise NotFoundError(f"La serie {series_id} no existe.")
    return await repo.list_by_series(series_id)


@router.get("/characters/{character_id}", response_model=CharacterOut)
async def get_character(
    character_id: int, repo: CharacterRepository = Depends(_char_repo)
) -> CharacterOut:
    character = await repo.get(character_id)
    if character is None:
        raise NotFoundError(f"El personaje {character_id} no existe.")
    return character


@router.delete("/characters/{character_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_character(
    character_id: int,
    repo: CharacterRepository = Depends(_char_repo),
    db: AsyncSession = Depends(get_db),
) -> None:
    if not await repo.delete(character_id):
        raise NotFoundError(f"El personaje {character_id} no existe.")
    await db.commit()


@router.post(
    "/series/{series_id}/locations",
    response_model=LocationOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_location(
    series_id: int,
    body: LocationIn,
    series_repo: SeriesRepository = Depends(_series_repo),
    repo: LocationRepository = Depends(_loc_repo),
    db: AsyncSession = Depends(get_db),
) -> LocationOut:
    if await series_repo.get(series_id) is None:
        raise NotFoundError(f"La serie {series_id} no existe.")
    location = await repo.create(
        series_id, body.name, body.description, body.visual_prompt
    )
    await db.commit()
    return location


@router.get("/series/{series_id}/locations", response_model=list[LocationOut])
async def list_locations(
    series_id: int,
    series_repo: SeriesRepository = Depends(_series_repo),
    repo: LocationRepository = Depends(_loc_repo),
) -> list[LocationOut]:
    if await series_repo.get(series_id) is None:
        raise NotFoundError(f"La serie {series_id} no existe.")
    return await repo.list_by_series(series_id)


@router.get("/locations/{location_id}", response_model=LocationOut)
async def get_location(
    location_id: int, repo: LocationRepository = Depends(_loc_repo)
) -> LocationOut:
    location = await repo.get(location_id)
    if location is None:
        raise NotFoundError(f"La ubicación {location_id} no existe.")
    return location


@router.delete("/locations/{location_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_location(
    location_id: int,
    repo: LocationRepository = Depends(_loc_repo),
    db: AsyncSession = Depends(get_db),
) -> None:
    if not await repo.delete(location_id):
        raise NotFoundError(f"La ubicación {location_id} no existe.")
    await db.commit()
