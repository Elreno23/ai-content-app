"""Ciclo de procesamiento del worker de ComfyUI (SPEC §8.3, W-04).

`process_pending` es un tick del worker: une el listado de candidatas
(W-01), la reclamación atómica CAS (W-02) y la política de abandono (W-03)
sobre el polling ya existente (`GenerationService.poll_generation`).

Sin gestión de errores propia (W-05): una excepción de transporte aborta el
tick. El entrypoint de proceso independiente llega con W-06.
"""

import logging
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import log_op
from app.repositories.generation_repository import GenerationRepository
from app.services.narrative.generation_service import GenerationService

logger = logging.getLogger(__name__)


async def process_pending(
    session: AsyncSession,
    bridge,
    poll_abandon_seconds: int,
    now: datetime | None = None,
) -> dict:
    """Procesa todas las candidatas pendientes en un tick del worker.

    Por cada candidata del listado (W-01), en orden de id:
    - abandono (W-03/D3): si lleva `poll_abandon_seconds` o más sin terminar
      (ComfyUI sin completar el prompt: p. ej. pod reiniciado), la cierra
      como 'failed' con el motivo;
    - 'queued': reclamación CAS (W-02); si otro proceso se la llevó, la salta;
    - 'rendering': re-poll directo (recuperación: descarga si ya terminó).

    Devuelve un resumen de contadores (candidates/claimed/polled/abandoned/
    skipped) para el log del tick.
    """
    with log_op("worker.process_pending", level=logging.INFO) as op:
        candidates = await GenerationRepository(session).list_poll_candidates()
        result = {
            "candidates": len(candidates),
            "claimed": 0,
            "polled": 0,
            "abandoned": 0,
            "skipped": 0,
        }
        if not candidates:
            op.add(**result)
            return result
        service = GenerationService(session, bridge)
        now = now or datetime.now(timezone.utc)
        for generation in candidates:
            age_seconds = (now - generation.created_at).total_seconds()
            if age_seconds >= poll_abandon_seconds:
                await service.abandon_pending_generation(
                    generation.id,
                    f"abandonada: sin terminar en {poll_abandon_seconds}s "
                    "(¿ComfyUI reiniciado o job colgado?)",
                )
                result["abandoned"] += 1
                continue
            if generation.status == "queued":
                claimed = await GenerationRepository(session).claim_queued(generation.id)
                if not claimed:
                    result["skipped"] += 1
                    continue
                result["claimed"] += 1
            await service.poll_generation(generation.id)
            result["polled"] += 1
        op.add(**result)
        return result
