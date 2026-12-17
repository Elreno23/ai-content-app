"""VisualService (H3.4): producción audiovisual a partir de shots aprobados.

Desacoplado de SD1.5: todo lo específico del workflow (nodos, límite de
tokens, seed, negative) vive en la configuración del ComfyUIBridge. El
servicio solo conoce la puerta narrativa (`narrative_approved`), la
composición del prompt de imagen (decisión 13.1: LLM con fallback
determinista) y el ciclo de vida de Generation.
"""

import logging
import random
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NarrativeStateError, NotFoundError
from app.core.logging import (
    log_event,
    log_op,
    state_change,
    tx_commit,
    tx_rollback,
)
from app.models.chapter import Chapter
from app.models.generation import Generation
from app.models.scene import Scene
from app.models.shot import Shot
from app.repositories.beat_repository import BeatRepository
from app.repositories.generation_repository import GenerationRepository
from app.repositories.shot_repository import ShotRepository
from app.services.ai.base_ai import BaseAIProvider
from app.services.ai.prompt_utils import truncate_by_commas
from app.services.ai.visual_bridge import ComfyUIBridge

logger = logging.getLogger(__name__)

FALLBACK_STYLE_SUFFIX = (
    "cinematic composition with dramatic lighting, richly detailed textures, "
    "photorealistic rendering, sharp focus"
)


@dataclass
class DispatchResult:
    shot: Shot
    generation: Generation


class VisualService:
    def __init__(
        self,
        db: AsyncSession,
        llm_provider: BaseAIProvider,
        bridge: ComfyUIBridge,
    ) -> None:
        self.db = db
        self.provider = llm_provider
        self.bridge = bridge
        self.shot_repo = ShotRepository(db)
        self.generation_repo = GenerationRepository(db)
        self.beat_repo = BeatRepository(db)

    async def _beat_scene_chapter(self, shot: Shot) -> tuple:
        beat = await self.beat_repo.get(shot.beat_id)
        scene = await self.db.get(Scene, beat.scene_id)
        chapter = await self.db.get(Chapter, scene.chapter_id)
        return beat, scene, chapter

    async def create_shot(self, beat_id: int, description: str | None = None) -> Shot:
        """Crea un shot para un beat (numeración por beat).

        El capítulo debe estar `narrative_approved` (puerta de H3.4).
        """
        with log_op("shot.create", level=logging.INFO, beat_id=beat_id) as op:
            beat = await self.beat_repo.get(beat_id)
            if beat is None:
                raise NotFoundError(f"El beat {beat_id} no existe.")
            scene = await self.db.get(Scene, beat.scene_id)
            chapter = await self.db.get(Chapter, scene.chapter_id)
            if chapter.narrative_status != "narrative_approved":
                raise NarrativeStateError(
                    f"Solo se pueden crear shots de capítulos en estado "
                    f"'narrative_approved' (capítulo {chapter.id}: "
                    f"'{chapter.narrative_status}')."
                )
            try:
                shot = await self.shot_repo.create(
                    beat_id,
                    await self.shot_repo.next_number(beat_id),
                    description or beat.content,
                )
                from_state = chapter.visual_status
                chapter.visual_status = "visualizing"
                state_change("chapter", chapter.id, from_state, chapter.visual_status)
                await self.db.commit()
                tx_commit("chapter", chapter.id, "shot.create")
            except Exception as e:
                await self.db.rollback()
                tx_rollback("chapter", chapter.id, "shot.create", error=type(e).__name__)
                raise
            op.add(shot_id=shot.id, visual_status=chapter.visual_status)
            return shot

    async def _build_visual_context(self, shot: Shot) -> dict:
        """Construye el contexto visual desde la BD (A de OPEN-06): apariencias
        de los personajes del beat (M:N beat_characters) y visual prompt de la
        ubicación de la escena."""
        beat = await self.beat_repo.get(shot.beat_id)
        scene = await self.db.get(Scene, beat.scene_id)
        appearances = [c.appearance_prompt for c in beat.characters if c.appearance_prompt]
        location_visual = None
        if scene.location is not None and scene.location.visual_prompt:
            location_visual = scene.location.visual_prompt
        return {
            "character_appearances": appearances,
            "location_visual": location_visual,
            "beat_text": shot.description,
        }

    def _deterministic_prompt(self, shot: Shot, visual_context: dict) -> str:
        """Prompt determinista en prosa natural (FLUX entiende lenguaje
        natural; no keyword-soup de Stable Diffusion)."""
        parts = [shot.description]
        parts += [f"{c} appearance" for c in visual_context.get("character_appearances", [])]
        if visual_context.get("location_visual"):
            parts.append(visual_context["location_visual"])
        return ", ".join(parts) + ". " + FALLBACK_STYLE_SUFFIX + "."

    async def _image_prompt(self, shot: Shot, visual_context: dict) -> str:
        """Decisión 13.1: LLM con fallback determinista, truncado al límite
        del workflow/text encoder."""
        token_limit = self.bridge.config.prompt_token_limit
        try:
            prompt = await self.provider.generate_image_prompt(
                shot.description, visual_context, token_limit
            )
        except Exception as e:
            log_event(
                "image_prompt.fallback", level=logging.WARNING, shot_id=shot.id, reason=str(e)[:200]
            )
            prompt = self._deterministic_prompt(shot, visual_context)
        return truncate_by_commas(prompt, token_limit)

    async def dispatch_shot(
        self,
        shot_id: int,
        use_llm_prompt: bool = True,
    ) -> DispatchResult:
        """Genera el prompt de imagen y envía el workflow a ComfyUI.

        Crea un Generation (intento nuevo, nunca sobrescribe) en estado
        'queued' con el snapshot del workflow y los params.
        """
        with log_op("shot.dispatch", shot_id=shot_id) as op:
            shot = await self.shot_repo.get(shot_id)
            if shot is None:
                raise NotFoundError(f"El shot {shot_id} no existe.")
            beat, scene, chapter = await self._beat_scene_chapter(shot)
            if chapter.narrative_status != "narrative_approved":
                raise NarrativeStateError(
                    f"Solo se pueden despachar shots de capítulos aprobados "
                    f"(capítulo {chapter.id}: '{chapter.narrative_status}')."
                )
            visual_context = await self._build_visual_context(shot)
            if use_llm_prompt:
                prompt_text = await self._image_prompt(shot, visual_context)
            else:
                prompt_text = self._deterministic_prompt(shot, visual_context)
            seed = random.randint(0, 2**48)  # aleatoria por intento; reproducibilidad via params
            submission = await self.bridge.submit_prompt(prompt_text, seed=seed)
            attempt = await self.generation_repo.next_attempt_number(shot.id)
            generation = await self.generation_repo.create(
                shot.id,
                attempt,
                prompt_text,
                submission.workflow_snapshot,
                submission.params,
                prompt_id=submission.prompt_id,
            )
            await self.db.commit()
            tx_commit("generation", generation.id, "shot.dispatch", attempt=attempt)
            op.add(
                attempt=attempt,
                prompt_id=submission.prompt_id,
                status=generation.status,
                use_llm_prompt=use_llm_prompt,
            )
            return DispatchResult(shot=shot, generation=generation)
