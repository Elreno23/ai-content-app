"""Router de Characters y Locations (catálogo por serie, CRUD)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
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

# Restricciones afectadas: índices funcionales únicos sobre
# (series_id, lower(name)) — app/models/character.py y app/models/location.py.
# Solo las violaciones de ESTAS restricciones se traducen a 409; cualquier
# otro IntegrityError (FK, CHECK, otra unique) se propaga sin traducción (500).
CHARACTER_NAME_UNIQUE_CONSTRAINT = "uq_characters_series_name"
LOCATION_NAME_UNIQUE_CONSTRAINT = "uq_locations_series_name"


def _is_unique_violation(exc: IntegrityError, constraint_name: str) -> bool:
    orig = exc.orig
    constraint = getattr(orig, "constraint_name", None)
    return constraint == constraint_name or (
        constraint is None and constraint_name in str(orig)
    )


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
    try:
        character = await repo.create(
            series_id, body.name, body.description, body.appearance_prompt
        )
        await db.commit()
    except IntegrityError as e:
        await db.rollback()
        if _is_unique_violation(e, CHARACTER_NAME_UNIQUE_CONSTRAINT):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Ya existe un personaje llamado '{body.name}' en esta serie "
                    "(nombre único por serie, sin distinguir mayúsculas)."
                ),
            ) from e
        raise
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


@router.delete("/characters/{character_id}")
async def delete_character(
    character_id: int,
    repo: CharacterRepository = Depends(_char_repo),
) -> None:
    character = await repo.get(character_id)
    if character is None:
        raise NotFoundError(f"El personaje {character_id} no existe.")
    # El catálogo forma parte de la identidad de la serie (DEC-054): no hay
    # borrado físico; los personajes pueden estar enlazados a beats, eventos
    # y capítulos aprobados cuyas relaciones históricas deben conservarse.
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="El catálogo de la serie no admite borrado físico "
               "(integridad histórica).",
    )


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
    try:
        location = await repo.create(
            series_id, body.name, body.description, body.visual_prompt
        )
        await db.commit()
    except IntegrityError as e:
        await db.rollback()
        if _is_unique_violation(e, LOCATION_NAME_UNIQUE_CONSTRAINT):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Ya existe una ubicación llamada '{body.name}' en esta serie "
                    "(nombre único por serie, sin distinguir mayúsculas)."
                ),
            ) from e
        raise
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


@router.delete("/locations/{location_id}")
async def delete_location(
    location_id: int,
    repo: LocationRepository = Depends(_loc_repo),
) -> None:
    location = await repo.get(location_id)
    if location is None:
        raise NotFoundError(f"La ubicación {location_id} no existe.")
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="El catálogo de la serie no admite borrado físico "
               "(integridad histórica).",
    )
