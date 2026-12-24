"""WorldStateService (H3.3): estado del mundo con `propose_validate`.

Decisiones aprobadas (ARCHITECTURE_DECISIONS §12): P1 convención abierta de
tipos; P2 referencia por nombre resuelta a FK al persistir; P3 rechazo parcial;
P9 el LLM no crea entidades; P10 snapshot híbrido sin llamada LLM extra.
DEC-052: el desarrollo VALIDA las propuestas (sin persistir nada); los
eventos oficiales se materializan solo en approve_narrative, junto con el
snapshot y el resumen rodante. R6.2/DEC-062: validación semántica
determinista — formato de la convención del type y deduplicación (rechazo),
coherencia evento↔capítulo (warnings).
"""

import logging
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.beat import beat_characters
from app.models.chapter import Chapter
from app.models.character import Character
from app.models.event import Event
from app.models.location import Location
from app.models.scene import Scene
from app.models.season import Season
from app.repositories.character_repository import CharacterRepository
from app.repositories.event_repository import EventRepository
from app.repositories.location_repository import LocationRepository
from app.repositories.world_state_repository import WorldStateRepository
from app.schemas.parsers.chapter_parser import EventProposal
from app.services.ai.base_ai import BaseAIProvider
from app.core.logging import log_event

logger = logging.getLogger(__name__)

# R6.2/DEC-062: convención VERBO_OBJETO (DEC-025) — convención abierta, sin
# enum cerrado; el check solo exige el formato, no un conjunto de tipos.
EVENT_TYPE_PATTERN = re.compile(r"[A-Z]+(?:_[A-Z]+)*")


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
        """Valida propuestas y devuelve SOLO las válidas (DEC-052).

        Niveles de validación (R6.2/DEC-062):
        - formato del `type`: convención VERBO_OBJETO por regex (DEC-025,
          convención abierta sin enum; D1: rechazo);
        - duplicados exactos (type + description) en la misma llamada
          (D2: rechazo, se conserva el primero);
        - referencias a personajes/ubicación existentes (P2/P3, existente);
        - coherencia con el contenido del capítulo (D3): personajes del evento
          ausentes de los beats y location ajena a las escenas se registran
          como warning SIN descartar la propuesta.

        Cualquier rechazo es log simple + descarte (P3): el proceso continúa.
        """
        valid: list[EventProposal] = []
        seen: set[tuple[str, str]] = set()
        # Coherencia (D3): selects de COLUMNAS, no entidades — cargar los
        # objetos Beat/Character poblaba colecciones del identity map y, con
        # expire_on_commit=False, el selectin posterior no refresca
        # colecciones ya cargadas (staleness tipo DEC-019).
        scene_locations = set(
            await self.db.scalars(
                select(Location.name)
                .join(Scene, Scene.location_id == Location.id)
                .where(Scene.chapter_id == chapter.id)
            )
        )
        beat_character_names = set(
            await self.db.scalars(
                select(Character.name)
                .join(beat_characters, beat_characters.c.character_id == Character.id)
                .join(Scene, beat_characters.c.beat_id == Scene.id)
                .where(Scene.chapter_id == chapter.id)
            )
        )
        for proposal in proposals:
            reasons: list[str] = []
            if not EVENT_TYPE_PATTERN.fullmatch(proposal.type):
                reasons.append(
                    f"type fuera de la convención VERBO_OBJETO: '{proposal.type}'"
                )
            key = (proposal.type, proposal.description)
            if key in seen:
                reasons.append("evento duplicado (type + description idénticos)")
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
            seen.add(key)
            # D3: coherencia con el contenido del capítulo (avisa, no descarta).
            missing_in_beats = [
                name for name in proposal.characters if name not in beat_character_names
            ]
            if missing_in_beats:
                log_event(
                    "coherence.warning",
                    level=logging.WARNING,
                    kind="event.characters_not_in_beats",
                    proposed_name=proposal.type,
                    detail=f"personajes ausentes de los beats: {missing_in_beats}",
                    chapter_id=chapter.id,
                )
            if proposal.location is not None and proposal.location not in scene_locations:
                log_event(
                    "coherence.warning",
                    level=logging.WARNING,
                    kind="event.location_not_in_scenes",
                    proposed_name=proposal.type,
                    detail=f"ubicación del evento ajena a las escenas: '{proposal.location}'",
                    chapter_id=chapter.id,
                )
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
