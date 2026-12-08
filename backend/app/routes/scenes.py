"""Router de Scenes y Beats (solo lectura: la estructura la produce el LLM)."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.connection import get_db
from app.repositories.beat_repository import BeatRepository
from app.repositories.scene_repository import SceneRepository
from app.schemas.api_models import BeatOut, SceneOut, SceneWithBeatsOut

scenes_router = APIRouter(prefix="/scenes", tags=["scenes"])
beats_router = APIRouter(prefix="/beats", tags=["beats"])


@scenes_router.get("/{scene_id}", response_model=SceneOut)
async def get_scene(scene_id: int, db: AsyncSession = Depends(get_db)) -> SceneOut:
    scene = await SceneRepository(db).get(scene_id)
    if scene is None:
        raise NotFoundError(f"La escena {scene_id} no existe.")
    return scene


@scenes_router.get("/{scene_id}/beats", response_model=list[BeatOut])
async def list_scene_beats(
    scene_id: int, db: AsyncSession = Depends(get_db)
) -> list[BeatOut]:
    scene = await SceneRepository(db).get(scene_id)
    if scene is None:
        raise NotFoundError(f"La escena {scene_id} no existe.")
    scenes_beats = await BeatRepository(db).list_by_scene(scene_id)
    return scenes_beats

@scenes_router.get("/{scene_id}/full", response_model=SceneWithBeatsOut)
async def get_scene_full(scene_id: int, db: AsyncSession = Depends(get_db)):
    scene = await SceneRepository(db).get(scene_id)
    if scene is None:
        raise NotFoundError(f"La escena {scene_id} no existe.")
    return scene


@beats_router.get("/{beat_id}", response_model=BeatOut)
async def get_beat(beat_id: int, db: AsyncSession = Depends(get_db)) -> BeatOut:
    beat = await BeatRepository(db).get(beat_id)
    if beat is None:
        raise NotFoundError(f"El beat {beat_id} no existe.")
    return beat
