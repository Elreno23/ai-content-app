"""Composition root de ai-content (Bloque 1, P1).

- Singleton con @lru_cache: Settings, OllamaProvider (stateless),
  ComfyUIBridge (config + workflow cargado una vez por vida de la app).
- Por petición: AsyncSession (get_db) y los servicios que la consumen.
- El bridge/provider no retienen recursos asíncronos: si se introduce un
  httpx.AsyncClient compartido u otro recurso con cierre, migrar a
  app.state + lifespan (condición documentada en DEC-042).
"""

from functools import lru_cache
from pathlib import Path

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.connection import get_db
from app.services.ai.base_ai import BaseAIProvider
from app.services.ai.providers.ollama_provider import OllamaProvider
from app.services.ai.visual_bridge import ComfyUIBridge
from app.services.narrative.chapter_service import ChapterService
from app.services.narrative.generation_service import GenerationService
from app.services.narrative.season_service import SeasonService
from app.services.narrative.series_service import SeriesService
from app.services.narrative.visual_service import VisualService
from app.services.narrative.world_state_service import WorldStateService


@lru_cache
def get_ollama_provider() -> OllamaProvider:
    return OllamaProvider(settings=get_settings())


@lru_cache
def get_comfy_bridge() -> ComfyUIBridge:
    s = get_settings()
    return ComfyUIBridge(
        workflow_path=Path(s.workflow_path),
        base_url=s.comfy_base_url,
        output_dir=Path(s.generated_output_dir),
        auth_header=s.comfy_auth_header,
        submit_timeout=s.comfy_submit_timeout,
        history_timeout=s.comfy_history_timeout,
        output_timeout=s.comfy_output_timeout,
    )


def get_season_service(
    db: AsyncSession = Depends(get_db),
    provider: BaseAIProvider = Depends(get_ollama_provider),
) -> SeasonService:
    return SeasonService(db, provider)


def get_series_service(
    db: AsyncSession = Depends(get_db),
    provider: BaseAIProvider = Depends(get_ollama_provider),
) -> SeriesService:
    return SeriesService(db, provider)


def get_chapter_service(
    db: AsyncSession = Depends(get_db),
    provider: BaseAIProvider = Depends(get_ollama_provider),
) -> ChapterService:
    return ChapterService(db, provider)


def get_world_state_service(
    db: AsyncSession = Depends(get_db),
    provider: BaseAIProvider = Depends(get_ollama_provider),
) -> WorldStateService:
    return WorldStateService(db, provider)


def get_visual_service(
    db: AsyncSession = Depends(get_db),
    provider: BaseAIProvider = Depends(get_ollama_provider),
    bridge: ComfyUIBridge = Depends(get_comfy_bridge),
) -> VisualService:
    return VisualService(db, provider, bridge)


def get_generation_service(
    db: AsyncSession = Depends(get_db),
    bridge: ComfyUIBridge = Depends(get_comfy_bridge),
) -> GenerationService:
    return GenerationService(db, bridge)
