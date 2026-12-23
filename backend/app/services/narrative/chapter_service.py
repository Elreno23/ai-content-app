"""ChapterService (H3.2): desarrollo narrativo de un capítulo.

Decisiones aprobadas: una sola llamada LLM por capítulo; aprobación humana a
nivel de capítulo completo; sin revision/regeneración parcial (aplazadas).
Atomicidad: una sesión, un commit, rollback ante cualquier fallo — los
repositorios solo hacen flush.
"""

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy.exc import IntegrityError

from app.core.exceptions import ConflictError, NarrativeStateError, NotFoundError
from app.core.logging import (
    log_op,
    state_change,
    validation_rejected,
    tx_commit,
    tx_rollback,
)
from app.models.character import Character
from app.models.series import Series
from app.repositories.beat_repository import BeatRepository
from app.repositories.character_repository import CharacterRepository
from app.repositories.chapter_repository import ChapterRepository
from app.repositories.location_repository import LocationRepository
from app.repositories.scene_repository import SceneRepository
from app.repositories.season_repository import SeasonRepository
from app.schemas.parsers.chapter_parser import (
    MAX_BEATS_PER_SCENE,
    MAX_SCENES,
    MIN_BEATS_PER_SCENE,
    MIN_SCENES,
    ChapterStructure,
)
from app.services.ai.base_ai import BaseAIProvider
from app.services.narrative.context_builder import ContextBuilder
from app.schemas.parsers.chapter_parser import EventProposal
from app.services.narrative.world_state_service import WorldStateService

logger = logging.getLogger(__name__)

# R1.2 (DEC-045/OPEN-02): límite de capítulos por temporada configurable por
# serie; 20 es el default cuando max_chapters_per_season es null. La serie es
# inmutable (DEC-051), así que este default no es configurable por entorno.
DEFAULT_MAX_CHAPTERS_PER_SEASON = 20

if TYPE_CHECKING:
    from app.models.chapter import Chapter


@dataclass
class ChapterDevelopmentResult:
    chapter: "Chapter"
    proposals: list[EventProposal] = field(default_factory=list)
    rolling_summary: str | None = None
    snapshot: dict | None = None
    events_created: int = 0


class ChapterService:
    def __init__(self, db: AsyncSession, llm_provider: BaseAIProvider) -> None:
        self.db = db
        self.provider = llm_provider
        self.chapter_repo = ChapterRepository(db)
        self.scene_repo = SceneRepository(db)
        self.beat_repo = BeatRepository(db)
        self.season_repo = SeasonRepository(db)
        self.character_repo = CharacterRepository(db)
        self.location_repo = LocationRepository(db)
        self.context_builder = ContextBuilder(db)
        self.world_state = WorldStateService(db, llm_provider)

    async def develop_next_chapter(self, season_id: int) -> ChapterDevelopmentResult:
        """Desarrollo dinámico del siguiente capítulo (DEC-055): flujo ÚNICO
        y atómico.

        Temporada leída una sola vez (puerta de arco incluida) → contexto del
        próximo capítulo (número no consumido hasta que persiste) → LLM
        (validado por el provider) → UNA transacción: crear capítulo (nace
        'planned'), flush del id, estructura, validación de propuestas,
        transición a final y commit. Un fallo del LLM no deja filas ni
        consume número; el reintento es volver a llamar este método.
        """
        with log_op("chapter.develop_next", season_id=season_id, level=logging.INFO) as op:
            season = await self.season_repo.get(season_id)
            if season is None:
                raise NotFoundError(f"La temporada {season_id} no existe.")
            # Puerta de planificación (PL-B1/R1.6): sin arco aprobado no hay
            # dirección narrativa para el desarrollo dinámico.
            if season.arc is None:
                raise NarrativeStateError(
                    "La temporada no tiene arco aprobado: planifícala "
                    "(POST /seasons/{id}/plan/approve) antes de desarrollar "
                    "capítulos."
                )
            # R1.2 (DEC-058): límite de capítulos por temporada, comprobado
            # ANTES del LLM para no gastar la llamada si la temporada está
            # completa. next_number = capítulos existentes + 1.
            series = await self.db.get(Series, season.series_id)
            limit = (
                series.max_chapters_per_season
                if series.max_chapters_per_season is not None
                else DEFAULT_MAX_CHAPTERS_PER_SEASON
            )
            context = await self.context_builder.build_next_chapter_context(season)
            if context["chapter_number"] > limit:
                raise NarrativeStateError(
                    f"La temporada {season.number} de la serie '{series.name}' "
                    f"alcanzó su límite de {limit} capítulos "
                    f"({'max_chapters_per_season de la serie' if series.max_chapters_per_season is not None else 'límite por defecto'}). "
                    "Crea una temporada nueva para continuar la historia."
                )
            op.add(chapter_limit=limit)
            prompt = self._build_development_prompt(context)
            structure = await self.provider.generate_chapter_structure(prompt)
            try:
                chapter = await self.chapter_repo.create(season.id, context["chapter_number"])
                await self.db.flush()  # id disponible para escenas/beats/eventos
                await self._persist_structure(chapter, structure, season.series_id)
                # DEC-052: el desarrollo NO persiste eventos; valida las
                # propuestas y las devuelve para que el frontend las retenga
                # hasta la aprobación narrativa.
                proposals = await self.world_state.validate_proposals(
                    chapter, season.series_id, structure.events
                )
                from_state = chapter.narrative_status  # 'planned' (default)
                chapter.narrative_status = "narrative_complete"
                state_change("chapter", chapter.id, from_state, chapter.narrative_status)
                await self.db.commit()
                tx_commit("chapter", chapter.id, "chapter.develop_next")
            except IntegrityError as e:
                # Carrera de numeración: otra petición creó el mismo número
                # (uq_chapters_season_number). Rollback limpio y 409.
                await self.db.rollback()
                tx_rollback("chapter", season_id, "chapter.develop_next", error=type(e).__name__)
                raise ConflictError(
                    "Otro capítulo de esta temporada se está desarrollando "
                    "ahora mismo; reintenta en unos instantes."
                ) from e
            except Exception as e:
                await self.db.rollback()
                tx_rollback("chapter", season_id, "chapter.develop_next", error=type(e).__name__)
                raise
            op.add(
                chapter_id=chapter.id,
                number=chapter.number,
                status=chapter.narrative_status,
                proposals=len(proposals),
            )
            return ChapterDevelopmentResult(chapter=chapter, proposals=proposals)

    async def approve_narrative(
        self, chapter_id: int, proposals: list[EventProposal] | None = None
    ) -> ChapterDevelopmentResult:
        with log_op("chapter.approve", chapter_id=chapter_id, level=logging.INFO) as op:
            chapter = await self.chapter_repo.get(chapter_id)
            if chapter is None:
                raise NotFoundError(f"El capítulo {chapter_id} no existe.")
            if chapter.narrative_status != "narrative_complete":
                raise NarrativeStateError(
                    f"Solo se puede aprobar un capítulo en estado 'narrative_complete' "
                    f"(estado actual: '{chapter.narrative_status}')."
                )
            try:
                season = await self.season_repo.get(chapter.season_id)
                # DEC-052: los eventos oficiales se incorporan AQUÍ, tras la
                # aprobación; revalidación por si el catálogo cambió.
                valid = await self.world_state.validate_proposals(
                    chapter, season.series_id, proposals or []
                )
                events = await self.world_state.materialize_events(chapter, season.series_id, valid)
                snapshot = await self.world_state.freeze_chapter_state(chapter_id)
                rolling = await self.world_state.update_rolling_summary(season.id, chapter)
                from_state = chapter.narrative_status
                chapter.narrative_status = "narrative_approved"
                state_change("chapter", chapter.id, from_state, chapter.narrative_status)
                await self.db.commit()
                tx_commit("chapter", chapter.id, "chapter.approve")
            except Exception as e:
                await self.db.rollback()
                tx_rollback("chapter", chapter.id, "chapter.approve", error=type(e).__name__)
                raise
            op.add(
                status=chapter.narrative_status,
                events_created=len(events),
                rolling_chars=len(rolling),
            )
            return ChapterDevelopmentResult(
                chapter=chapter,
                snapshot=snapshot,
                rolling_summary=rolling,
                events_created=len(events),
            )

    """REFACTORIZAR: CREAR CLASE: 
    class NameResolution:
    entity_id: int | None = None
    warning: str | None = None"""

    # EVITAMOS TUPLAS -> MAS LEGIBLE
    async def _resolve_name(
        self, series_id: int, kind: str, name: str | None
    ) -> tuple[int | None, str | None]:
        """Resuelve un nombre existente a id (P2). Inexistente -> (None, warning).

        kind: 'character' o 'location' (elige el repositorio).
        """
        if name is None:
            return None, None
        repo = self.character_repo if kind == "character" else self.location_repo
        entity = await repo.find_by_name(series_id, name)
        if entity is None:
            return None, f"{kind} inexistente: '{name}'"
        return entity.id, None

    async def _persist_structure(
        self, chapter, structure: ChapterStructure, series_id: int
    ) -> list[str]:
        """Persiste escenas/beats + resuelve ubicación de escena y personajes
        de beat (DEC-040/OPEN-06). Inexistentes -> warnings, sin abortar (P3)."""
        warnings: list[str] = []
        chapter.title = structure.title
        chapter.summary = structure.summary
        for scene_data in structure.scenes:
            location_id, w = await self._resolve_name(series_id, "location", scene_data.location)
            if w:
                validation_rejected("scene.location", scene_data.location, w, chapter_id=chapter.id)
                warnings.append(f"escena {scene_data.number}: {w}")
            scene = await self.scene_repo.create(
                chapter.id,
                scene_data.number,
                title=scene_data.title,
                summary=scene_data.summary,
            )
            # columna escalar: asignable en estado persistente (UPDATE al flush)
            scene.location_id = location_id
            for beat_data in scene_data.beats:
                beat_characters: list[Character] = []
                for name in beat_data.characters:
                    character_id, w = await self._resolve_name(series_id, "character", name)
                    if w:
                        validation_rejected("beat.characters", name, w, chapter_id=chapter.id)
                        warnings.append(f"beat {scene_data.number}.{beat_data.number}: {w}")
                        continue
                    character = await self.character_repo.get(character_id)
                    beat_characters.append(character)
                # relación M:N asignada en estado pendiente (antes del flush):
                # evita el lazy load fuera de contexto async (lección Event)
                await self.beat_repo.create(
                    scene.id,
                    beat_data.number,
                    beat_data.content,
                    characters=beat_characters,
                )
        return warnings

    def _build_development_prompt(self, context: dict) -> str:
        bible = context.get("bible") or {}
        bible_text = (
            ", ".join(f"{k}: {v}" for k, v in bible.items() if v is not None)
            or "Sin biblia definida"
        )
        previous = context.get("previous_chapters") or []
        previous_text = (
            "\n".join(
                f"[Capítulo {ch['number']}] {ch.get('summary') or '(sin resumen)'}"
                for ch in previous
            )
            or "Este es el primer capítulo de la temporada."
        )
        existing_characters = (
            ", ".join(c["name"] for c in context.get("characters", [])) or "(ninguno definido)"
        )
        existing_locations = ", ".join(context.get("locations", [])) or "(ninguna definida)"
        return f"""Eres el guionista técnico de una serie narrativa. Tu única tarea es desarrollar
el capítulo {context.get("chapter_number")} de la temporada {context.get("season_number")} de la serie
"{context.get("series_name")}".

BIBLIA DE LA SERIE:
{bible_text}

HISTORIA HASTA AHORA (resúmenes de los capítulos anteriores):
{previous_text}

TIENES LIBERTAD CREATIVA TOTAL para inventar los acontecimientos, conflictos
y situaciones de este capítulo, manteniendo la coherencia con la biblia y la
continuidad de lo anterior.

RESTRICCIONES ABSOLUTAS:
- NO puedes crear personajes nuevos: usa SOLO estos personajes existentes:
  {existing_characters}
- NO puedes crear ubicaciones nuevas: usa SOLO estas ubicaciones existentes:
  {existing_locations}

REGLAS DE NARRATIVA:
- Escribe en tiempo presente y describe acciones físicas inmediatas y concretas.
- Cada escena sigue exactamente donde terminó la anterior (continuidad estricta).
- Prohibido el resumen literario: cada beat es una acción o momento congelado.
- La última escena cierra con un gancho.

REGLAS DE ESTRUCTURA (OBLIGATORIAS):
- Entre {MIN_SCENES} y {MAX_SCENES} escenas, numeradas desde 1 de forma consecutiva.
- Cada escena entre {MIN_BEATS_PER_SCENE} y {MAX_BEATS_PER_SCENE} beats, numerados desde 1 de forma consecutiva.
- Prohibido generar menos de {MIN_BEATS_PER_SCENE} beats por escena.

REGLAS DE ACONTECIMIENTOS (events):
- Registra hasta 12 acontecimientos relevantes del capítulo en "events".
- Cada evento: "type" en formato VERBO_OBJETO (ej. CHARACTER_ARRIVES, OFFER_REJECTED),
  "description" de 20 a 1000 caracteres, "characters" con nombres EXACTOS de
  personajes existentes, "location" con nombre exacto o null.
- SOLO puedes referenciar estos personajes existentes: {existing_characters}
- SOLO puedes referenciar estas ubicaciones existentes: {existing_locations}

REGLAS DE FORMATO:
- Devuelve SOLO JSON, sin texto fuera del JSON, sin campos adicionales.
- Estructura exacta:
{{
  "chapter": {{
    "title": "string o null",
    "summary": "string",
    "scenes": [
      {{
        "number": 1,
        "title": "string o null",
        "summary": "string",
        "beats": [
          {{ "number": 1, "content": "string" }}
        ]
      }}
    ],
    "events": [
      {{
        "type": "VERBO_OBJETO",
        "description": "string",
        "characters": ["nombre"],
        "location": "string o null"
      }}
    ]
  }}
}}

Ahora desarrolla el capítulo siguiendo TODAS las reglas."""
