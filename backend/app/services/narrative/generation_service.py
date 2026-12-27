"""GenerationService (H3.4): ciclo de vida de los intentos de render.

poll_generation consulta /history vía el bridge, descarga el output y
actualiza el estado del intento. Sin workers: el polling es una llamada
explícita (deuda declarada para H3.6).
"""

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NarrativeStateError, NotFoundError
from app.core.logging import log_event, log_op, state_change, tx_commit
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
        with log_op(
            "generation.poll",
            level=logging.DEBUG,
            generation_id=generation_id,
            shot_id=None,
        ) as op:
            generation = await self.generation_repo.get(generation_id)
            if generation is None:
                raise NotFoundError(f"La generación {generation_id} no existe.")
            if generation.status not in ("queued", "rendering"):
                op.add(status=generation.status, outcome="no-op")
                return generation
            from_state = generation.status
            generation.status = "rendering"
            state_change("generation", generation.id, from_state, generation.status)
            await self.db.commit()
            tx_commit("generation", generation.id, "generation.poll")

            history = await self.bridge.get_history(generation.prompt_id)
            if history is None:
                log_event("generation.pending", level=logging.DEBUG, generation_id=generation.id)
                op.add(outcome="pending")
                return generation
            status = history.get("status", {})
            if not status.get("completed", False):
                if status.get("status_str") == "error":
                    from_state = generation.status
                    generation.status = "failed"
                    generation.error_detail = str(status)[:500]
                    generation.finished_at = datetime.now(timezone.utc)
                    state_change("generation", generation.id, from_state, generation.status)
                    await self.db.commit()
                    tx_commit("generation", generation.id, "generation.poll")
                else:
                    op.add(status=generation.status, outcome="rendering")
                return generation

            images = []
            for node_output in history.get("outputs", {}).values():
                images.extend(node_output.get("images", []))
            if not images:
                from_state = generation.status
                generation.status = "failed"
                generation.error_detail = "El render terminó sin outputs de imagen."
                generation.finished_at = datetime.now(timezone.utc)
                state_change("generation", generation.id, from_state, generation.status)
                await self.db.commit()
                tx_commit("generation", generation.id, "generation.poll")
                op.add(status="failed", outcome="sin outputs")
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
            from_state = generation.status
            generation.status = "done"
            generation.finished_at = datetime.now(timezone.utc)
            state_change(
                "generation", generation.id, from_state, generation.status, images=len(saved)
            )
            await self.db.commit()
            tx_commit("generation", generation.id, "generation.poll", images=len(saved))
            op.add(status="done", images=len(saved))
            return generation

    async def approve_generation(self, generation_id: int) -> Generation:
        with log_op("generation.approve", generation_id=generation_id) as op:
            generation = await self.generation_repo.get(generation_id)
            if generation is None:
                raise NotFoundError(f"La generación {generation_id} no existe.")
            if generation.status != "done":
                raise NarrativeStateError(
                    f"Solo se puede aprobar una generación en estado 'done' "
                    f"(estado actual: '{generation.status}')."
                )
            from_state = generation.status
            generation.status = "approved"
            state_change("generation", generation.id, from_state, generation.status)
            await self.db.commit()
            tx_commit("generation", generation.id, "generation.approve")
            await self._refresh_chapter_visual_status(generation.shot_id)
            op.add(status=generation.status)
            return generation

    async def reject_generation(self, generation_id: int) -> Generation:
        with log_op("generation.reject", generation_id=generation_id) as op:
            generation = await self.generation_repo.get(generation_id)
            if generation is None:
                raise NotFoundError(f"La generación {generation_id} no existe.")
            if generation.status != "done":
                raise NarrativeStateError(
                    f"Solo se puede rechazar una generación en estado 'done' "
                    f"(estado actual: '{generation.status}')."
                )
            from_state = generation.status
            generation.status = "rejected"
            state_change("generation", generation.id, from_state, generation.status)
            await self.db.commit()
            tx_commit("generation", generation.id, "generation.reject")
            op.add(status=generation.status)
            return generation

    async def abandon_pending_generation(self, generation_id: int, reason: str) -> Generation:
        """W-03: cierra una generación pendiente estancada como 'failed'.

        Política de abandono (SPEC §8.3): si una generación 'queued'/'rendering'
        supera poll_abandon_seconds sin terminar, el worker la cierra aquí con
        el motivo. Idempotente ante solape de workers: una generación ya
        cerrada (done/failed/rejected/approved) queda intacta (no-op).
        """
        with log_op("generation.abandon", generation_id=generation_id) as op:
            generation = await self.generation_repo.get(generation_id)
            if generation is None:
                raise NotFoundError(f"La generación {generation_id} no existe.")
            if generation.status not in ("queued", "rendering"):
                op.add(status=generation.status, outcome="no-op")
                return generation
            from_state = generation.status
            generation.status = "failed"
            generation.error_detail = reason[:500]
            generation.finished_at = datetime.now(timezone.utc)
            state_change("generation", generation.id, from_state, generation.status)
            await self.db.commit()
            tx_commit("generation", generation.id, "generation.abandon")
            op.add(status=generation.status)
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
            from_state = chapter.visual_status
            chapter.visual_status = "visual_complete"
            state_change("chapter", chapter.id, from_state, chapter.visual_status)
            await self.db.commit()
