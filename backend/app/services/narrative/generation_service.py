"""GenerationService (H3.4): ciclo de vida de los intentos de render.

poll_generation consulta /history vía el bridge, descarga el output y
actualiza el estado del intento. Sin workers: el polling es una llamada
explícita (deuda declarada para H3.6).
"""

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NarrativeStateError
from app.models.beat import Beat
from app.models.chapter import Chapter
from app.models.generation import Generation
from app.models.scene import Scene
from app.models.shot import Shot
from app.repositories.generation_repository import GenerationRepository
from app.services.ai.visual_bridge import ComfyUIBridge

logger = logging.getLogger(__name__)


class GenerationService:
    def __init__(
        self,
        db: AsyncSession,
        bridge: ComfyUIBridge,
    ) -> None:
        self.db = db
        self.bridge = bridge
        self.generation_repo = GenerationRepository(db)

    async def poll_generation(self, generation_id: int) -> Generation:
        generation = await self.generation_repo.get(generation_id)
        if generation is None:
            raise NarrativeStateError(
                f"La generación {generation_id} no existe."
            )
        if generation.status not in ("queued", "rendering"):
            return generation
        generation.status = "rendering"
        await self.db.commit()

        history = await self.bridge.get_history(generation.prompt_id)
        if history is None:
            return generation
        status = history.get("status", {})
        if not status.get("completed", False):
            if status.get("status_str") == "error":
                generation.status = "failed"
                generation.error_detail = str(status)[:500]
                generation.finished_at = datetime.now(timezone.utc)
                await self.db.commit()
            return generation

        images = []
        for node_output in history.get("outputs", {}).values():
            images.extend(node_output.get("images", []))
        if not images:
            generation.status = "failed"
            generation.error_detail = "El render terminó sin outputs de imagen."
            generation.finished_at = datetime.now(timezone.utc)
            await self.db.commit()
            return generation

        saved = []
        for img in images:
            content = await self.bridge.get_output(
                img["filename"], img.get("subfolder", ""), img.get("type", "temp")
            )
            out_dir = self.bridge.output_dir
            out_dir.mkdir(parents=True, exist_ok=True)
            path = out_dir / (
                f"{generation.shot_id}_{generation.attempt_number}_{img['filename']}"
            )
            path.write_bytes(content)
            saved.append(
                {
                    "type": "image",
                    "path": str(path),
                    "filename": img["filename"],
                    "bytes": len(content),
                }
            )
        generation.outputs = {"images": saved}
        generation.status = "done"
        generation.finished_at = datetime.now(timezone.utc)
        await self.db.commit()
        return generation

    async def approve_generation(self, generation_id: int) -> Generation:
        generation = await self.generation_repo.get(generation_id)
        if generation is None:
            raise NarrativeStateError(
                f"La generación {generation_id} no existe."
            )
        if generation.status != "done":
            raise NarrativeStateError(
                f"Solo se puede aprobar una generación en estado 'done' "
                f"(estado actual: '{generation.status}')."
            )
        generation.status = "approved"
        await self.db.commit()
        await self._refresh_chapter_visual_status(generation.shot_id)
        return generation

    async def reject_generation(self, generation_id: int) -> Generation:
        generation = await self.generation_repo.get(generation_id)
        if generation is None:
            raise NarrativeStateError(
                f"La generación {generation_id} no existe."
            )
        if generation.status != "done":
            raise NarrativeStateError(
                f"Solo se puede rechazar una generación en estado 'done' "
                f"(estado actual: '{generation.status}')."
            )
        generation.status = "rejected"
        await self.db.commit()
        return generation

    async def _refresh_chapter_visual_status(self, shot_id: int) -> None:
        """visual_complete cuando TODOS los shots del capítulo tienen una
        generación aprobada."""
        shot = await self.db.get(Shot, shot_id)
        if shot is None:
            return
        beat = await self.db.get(Beat, shot.beat_id)
        scene = await self.db.get(Scene, beat.scene_id)
        chapter = await self.db.get(Chapter, scene.chapter_id)
        chapter_shots = (
            await self.db.scalars(
                select(Shot)
                .join(Beat, Shot.beat_id == Beat.id)
                .join(Scene, Beat.scene_id == Scene.id)
                .where(Scene.chapter_id == chapter.id)
            )
        ).all()
        all_approved = True
        for s in chapter_shots:
            if await self.generation_repo.approved_for_shot(s.id) is None:
                all_approved = False
                break
        if all_approved and chapter_shots and chapter.visual_status != "visual_complete":
            chapter.visual_status = "visual_complete"
            await self.db.commit()
