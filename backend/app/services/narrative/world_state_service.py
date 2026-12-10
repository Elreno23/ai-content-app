"""WorldStateService (H3.3): estado del mundo con `propose_validate`.

Decisiones aprobadas (ARCHITECTURE_DECISIONS §12): P1 convención abierta de
tipos; P2 referencia por nombre resuelta a FK al persistir; P3 rechazo parcial;
P9 el LLM no crea entidades; P10 snapshot híbrido sin llamada LLM extra.
DEC-052: el desarrollo VALIDA las propuestas (sin persistir nada); los
eventos oficiales se materializan solo en approve_narrative, junto con el
snapshot y el resumen rodante.
"""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chapter import Chapter
from app.models.character import Character
from app.models.event import Event
from app.models.season import Season
from app.repositories.character_repository import CharacterRepository
from app.repositories.event_repository import EventRepository
from app.repositories.location_repository import LocationRepository
from app.repositories.world_state_repository import WorldStateRepository
from app.schemas.parsers.chapter_parser import EventProposal
from app.services.ai.base_ai import BaseAIProvider
from app.core.logging import log_event

logger = logging.getLogger(__name__)


class WorldStateService:
    def __init__(self, db: AsyncSession, llm_provider: BaseAIProvider) -> None:
        self.db = db
        self.provider = llm_provider
        self.character_repo = CharacterRepository(db)
        self.location_repo = LocationRepository(db)
        self.event_repo = EventRepository(db)
        self.world_state_repo = WorldStateRepository(db)

    async def validate_proposals(
        self, chapter: Chapter, series_id: int, proposals: list[EventProposal]
    ) -> list[EventProposal]:
        """Valida referencias y devuelve SOLO las propuestas válidas (DEC-052).

        Rechazo (simple, sin estructuras): si un personaje o ubicación
        referenciados no existen en la serie (P9: el LLM no crea entidades),
        se descarta esa propuesta con un log y el proceso continúa.
        """
        valid: list[EventProposal] = []
        for proposal in proposals:
            reasons: list[str] = []
            for name in proposal.characters:
                if await self.character_repo.find_by_name(series_id, name) is None:
                    reasons.append(f"character inexistente: '{name}'")
            if (
                proposal.location is not None
                and await self.location_repo.find_by_name(series_id, proposal.location) is None
            ):
                reasons.append(f"location inexistente: '{proposal.location}'")
            if reasons:
                log_event(
                    "validation.rejected",
                    level=logging.WARNING,
                    kind="event.proposal",
                    proposed_name=proposal.type,
                    reason="; ".join(reasons),
                    chapter_id=chapter.id,
                )
                continue
            valid.append(proposal)
        return valid

    async def materialize_events(
        self, chapter: Chapter, series_id: int, proposals: list[EventProposal]
    ) -> list[Event]:
        """Crea los eventos OFICIALES de una propuesta ya validada.

        Solo se invoca desde approve_narrative (DEC-052): el estado oficial
        del mundo se incorpora tras la aprobación narrativa, nunca antes.
        """
        events: list[Event] = []
        for proposal in proposals:
            characters: list[Character] = []
            for name in proposal.characters:
                character = await self.character_repo.find_by_name(series_id, name)
                if character is None:
                    reasons = f"character inexistente: '{name}'"
                    log_event(
                        "validation.rejected",
                        level=logging.WARNING,
                        kind="event.materialize",
                        proposed_name=proposal.type,
                        reason=reasons,
                        chapter_id=chapter.id,
                    )
                    break
                characters.append(character)
            else:
                location_id = None
                if proposal.location is not None:
                    location = await self.location_repo.find_by_name(series_id, proposal.location)
                    if location is None:
                        log_event(
                            "validation.rejected",
                            level=logging.WARNING,
                            kind="event.materialize",
                            proposed_name=proposal.type,
                            reason=f"location inexistente: '{proposal.location}'",
                            chapter_id=chapter.id,
                        )
                        continue
                    location_id = location.id
                event = await self.event_repo.create(
                    chapter.id,
                    proposal.type,
                    proposal.description,
                    location_id,
                    characters,
                )
                events.append(event)
        return events

    async def freeze_chapter_state(self, chapter_id: int) -> dict:
        """Snapshot híbrido (P10): mecánico derivado de datos + ancla narrativa.

        Solo se invoca al aprobar el capítulo (los eventos ya están persistidos).
        """
        chapter = await self.db.get(Chapter, chapter_id)
        if chapter is None:
            raise ValueError(f"Capítulo {chapter_id} no encontrado")
        events = await self.event_repo.list_by_chapter(chapter_id)
        characters_present = sorted({c.name for event in events for c in event.characters})
        locations_used = sorted({e.location.name for e in events if e.location is not None})
        payload = {
            "chapter_number": chapter.number,
            "chapter_summary": chapter.summary,
            "narrative_status": chapter.narrative_status,
            "characters_present": characters_present,
            "locations_used": locations_used,
            "events": [{"id": e.id, "type": e.type, "description": e.description} for e in events],
        }
        await self.world_state_repo.save_snapshot(chapter_id, payload)
        return payload

    async def update_rolling_summary(self, season_id: int, chapter: Chapter) -> str:
        """Resumen rodante encadenado por temporada (P10/decisión 12.5).

        Punto de partida: resumen previo de esta temporada; si aún no tiene
        ninguno, el resumen final de la temporada anterior inmediata.
        """
        previous = await self.world_state_repo.get_rolling_summary(season_id)
        if previous is None:
            season = await self.db.get(Season, season_id)
            previous_season = await self.db.scalar(
                select(Season)
                .where(
                    Season.series_id == season.series_id,
                    Season.number < season.number,
                )
                .order_by(Season.number.desc())
                .limit(1)
            )
            if previous_season is not None:
                previous = await self.world_state_repo.get_rolling_summary(previous_season.id)
        previous_text = previous.summary if previous else "Sin historia previa."
        events = await self.event_repo.list_by_chapter(chapter.id)
        events_text = (
            "\n".join(f"- [{e.type}] {e.description}" for e in events)
            or "- (sin acontecimientos registrados)"
        )
        prompt = f"""Eres el narrador-archivista de una serie. Actualiza el RESUMEN ACUMULADO
de la historia con lo ocurrido en el capítulo {chapter.number}.

RESUMEN ACUMULADO HASTA AHORA:
{previous_text}

CAPÍTULO {chapter.number} - RESUMEN:
{chapter.summary}

ACONTECIMIENTOS DEL CAPÍTULO:
{events_text}

Escribe el nuevo resumen acumulado en máximo 1200 caracteres, en tiempo pasado,
conservando lo relevante de la historia anterior e integrando lo nuevo.
Devuelve SOLO el texto del resumen, sin títulos ni preámbulos."""
        summary = await self.provider.generate_rolling_summary(prompt)
        await self.world_state_repo.upsert_rolling_summary(season_id, summary)
        return summary
