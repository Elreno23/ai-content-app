"""SeriesService (PL-A1): definición de serie generada por LLM.

Decisión DEC-045 aplicada: entrada opcional (brief) y generación desde cero;
el LLM solo PROPONE (versión 'proposed', sin tocar characters ni bible); la
aprobación humana materializa personajes/ubicaciones y sincroniza la biblia;
el PATCH manual de bible genera una versión 'manual' aprobada directamente.
El servicio es el límite de transacción (repositorios: flush sin commit).
"""

import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NarrativeStateError, NotFoundError
from app.core.logging import log_event, log_op, tx_commit, tx_rollback, validation_rejected
from app.models.character import Character
from app.models.location import Location
from app.models.series import Series
from app.models.series_definition import SeriesDefinition
from app.repositories.character_repository import CharacterRepository
from app.repositories.location_repository import LocationRepository
from app.repositories.series_definition_repository import SeriesDefinitionRepository
from app.repositories.series_repository import SeriesRepository
from app.schemas.parsers.series_parser import SeriesDefinitionStructure
from app.services.ai.base_ai import BaseAIProvider

logger = logging.getLogger(__name__)

NO_TITLE_FALLBACK = "Serie sin título"


class SeriesService:
    def __init__(self, db: AsyncSession, llm_provider: BaseAIProvider) -> None:
        self.db = db
        self.provider = llm_provider
        self.series_repo = SeriesRepository(db)
        self.definition_repo = SeriesDefinitionRepository(db)
        self.character_repo = CharacterRepository(db)
        self.location_repo = LocationRepository(db)

    async def _assert_identity_not_frozen(self, series_id: int) -> None:
        """Identidad narrativa congelada (DEC-048): con una definición
        aprobada activa, la serie no admite nuevas definiciones ni cambios.

        La historia evoluciona por el flujo (eventos, capítulos, catálogo),
        no reescribiendo las reglas narrativas aprobadas.
        """
        if await self.definition_repo.active_version(series_id) is not None:
            raise NarrativeStateError(
                "La identidad narrativa de la serie está congelada: su "
                "definición ya está aprobada (DEC-048) y no admite nuevas "
                "versiones ni modificaciones."
            )

    async def generate_definition(
        self,
        series_id: int | None,
        brief: str | None,
        hints: dict | None,
    ) -> tuple[Series, SeriesDefinition]:
        """Genera una NUEVA versión propuesta de la definición de la serie.

        series_id=None crea la serie (nombre = título propuesto o fallback).
        Nunca muta characters ni bible: solo crea la versión 'proposed'.
        Bloqueada si la serie ya tiene definición aprobada (DEC-048).
        """
        with log_op(
            "series.generate_definition", series_id=series_id, level=logging.INFO
        ) as op:
            series: Series | None = None
            if series_id is not None:
                series = await self.series_repo.get(series_id)
                if series is None:
                    raise NotFoundError(f"La serie {series_id} no existe.")
                await self._assert_identity_not_frozen(series.id)
            prompt = self._build_definition_prompt(brief, hints)
            definition = await self.provider.generate_series_definition(prompt)
            try:
                if series is None:
                    series = await self.series_repo.create(
                        definition.title or NO_TITLE_FALLBACK
                    )
                    series_id = series.id
                version_number = await self.definition_repo.next_version_number(
                    series_id
                )
                stored_brief = {"brief": brief, "hints": hints}
                row = await self.definition_repo.create(
                    series_id,
                    version_number,
                    definition.model_dump(mode="json"),
                    status="proposed",
                    source="llm",
                    brief=stored_brief,
                )
                await self.db.commit()
                tx_commit("series_definition", row.id, "series.generate_definition")
            except Exception as e:
                await self.db.rollback()
                tx_rollback(
                    "series_definition", series_id or 0,
                    "series.generate_definition", error=type(e).__name__,
                )
                raise
            op.add(series_id=series_id, version=version_number, status=row.status)
            return series, row

    async def approve_definition(
        self, definition_id: int
    ) -> tuple[Series, SeriesDefinition, list[Character]]:
        """Aprueba una versión propuesta: materializa el catálogo y la biblia.

        Personajes/ubicaciones existentes (case-insensitive) se actualizan
        (description/appearance) con warning; los nuevos se crean. La versión
        aprobada anterior queda 'superseded'; series.bible recibe los campos
        narrativos planos (los catálogos ya son filas).
        """
        with log_op(
            "series.approve_definition", definition_id=definition_id, level=logging.INFO
        ) as op:
            row = await self.definition_repo.get(definition_id)
            if row is None:
                raise NotFoundError(f"La definición {definition_id} no existe.")
            if row.status != "proposed":
                raise NarrativeStateError(
                    f"Solo se puede aprobar una definición en estado 'proposed' "
                    f"(estado actual: '{row.status}')."
                )
            payload = row.payload
            series = await self.series_repo.get(row.series_id)
            if series is None:
                raise NotFoundError(f"La serie {row.series_id} no existe.")
            # el primer approval activa la identidad; a partir de ahí, la
            # serie queda congelada y ninguna versión puede reemplazarla
            await self._assert_identity_not_frozen(series.id)
            try:
                characters = await self._materialize_catalog(
                    series.id, payload.get("main_characters", []), "character"
                )
                await self._materialize_catalog(
                    series.id, payload.get("main_locations", []), "location"
                )
                series.bible = {
                    "premise": payload.get("premise"),
                    "genre": payload.get("genre"),
                    "tone": payload.get("tone"),
                    "universe": payload.get("universe"),
                    "central_conflict": payload.get("central_conflict"),
                    "narrative_direction": payload.get("narrative_direction"),
                    "endgame": payload.get("endgame"),
                }
                await self.definition_repo.supersede_active(series.id)
                row.status = "approved"
                await self.db.commit()
                tx_commit("series_definition", row.id, "series.approve_definition")
            except IntegrityError as e:
                # rollback expira la fila fallida: NO acceder a row.* después;
                # usar el parámetro del método (lección MissingGreenlet).
                await self.db.rollback()
                tx_rollback(
                    "series_definition", definition_id,
                    "series.approve_definition", error=type(e).__name__,
                )
                raise NarrativeStateError(
                    "No se pudo aprobar la definición: la serie ya tiene una "
                    "versión aprobada activa (integridad de PostgreSQL). "
                    "Vuelve a intentarlo."
                ) from e
            except Exception as e:
                await self.db.rollback()
                tx_rollback(
                    "series_definition", definition_id,
                    "series.approve_definition", error=type(e).__name__,
                )
                raise
            op.add(series_id=series.id, version=row.version_number)
            return series, row, characters

    async def list_definitions(self, series_id: int) -> list[SeriesDefinition]:
        if await self.series_repo.get(series_id) is None:
            raise NotFoundError(f"La serie {series_id} no existe.")
        return await self.definition_repo.list_by_series(series_id)

    async def get_definition(self, definition_id: int) -> SeriesDefinition:
        row = await self.definition_repo.get(definition_id)
        if row is None:
            raise NotFoundError(f"La definición {definition_id} no existe.")
        return row

    async def _materialize_catalog(
        self, series_id: int, items: list[dict], kind: str
    ) -> list[Character | Location]:
        """Sincroniza el catálogo de la definición con filas reales.

        Existente (case-insensitive) -> se actualizan description/appearance.
        Nuevo -> se crea. Parser garantiza nombres únicos dentro de la lista.
        """
        assert kind in ("character", "location")
        repo = self.character_repo if kind == "character" else self.location_repo
        out: list[Character | Location] = []
        for item in items:
            existing = await repo.find_by_name(series_id, item["name"])
            if existing is not None:
                if item.get("description"):
                    existing.description = item["description"]
                if kind == "character" and item.get("appearance_prompt"):
                    existing.appearance_prompt = item["appearance_prompt"]
                if kind == "location" and item.get("visual_prompt"):
                    existing.visual_prompt = item["visual_prompt"]
                log_event(
                    "definition.catalog.updated", level=logging.INFO,
                    kind=kind, series_id=series_id, catalog_name=item["name"],
                )
                out.append(existing)
            else:
                if kind == "character":
                    obj: Character | Location = Character(
                        series_id=series_id,
                        name=item["name"],
                        description=item["description"],
                        appearance_prompt=item["appearance_prompt"],
                    )
                else:
                    obj = Location(
                        series_id=series_id,
                        name=item["name"],
                        description=item["description"],
                        visual_prompt=item["visual_prompt"],
                    )
                self.db.add(obj)
                out.append(obj)
        await self.db.flush()
        return out

    def _build_definition_prompt(self, brief: str | None, hints: dict | None) -> str:
        brief_text = (
            f"BRIEF DEL USUARIO:\n{brief}"
            if brief and brief.strip()
            else "El usuario NO ha proporcionado brief: propon tú la serie completa."
        )
        hints_text = (
            "\n".join(f"- {k}: {v}" for k, v in (hints or {}).items() if v)
            or "(sin pistas adicionales)"
        )
        return f"""Eres el showrunner de una fábrica de series audiovisuales. Tu única tarea
es definir una serie narrativa completa.

{brief_text}

PISTAS ADICIONALES DEL USUARIO (si existen, respétalas):
{hints_text}

REGLAS:
- Escribe en español.
- La premisa, el universo, el conflicto central, la dirección narrativa y el
  desenlace global (endgame) deben ser coherentes entre sí.
- main_characters: entre 1 y 12 personajes principales, con nombre, descripción
  de rol/personalidad y appearance_prompt en inglés (estilo Stable Diffusion,
  separado por comas, para generar su retrato).
- main_locations: entre 0 y 12 ubicaciones principales, con nombre, descripción
  y visual_prompt en inglés (estilo Stable Diffusion).

REGLAS DE FORMATO:
- Devuelve SOLO JSON, sin texto fuera del JSON, sin campos adicionales.
- Estructura exacta:
{{
  "series_definition": {{
    "title": "string o null",
    "premise": "string",
    "genre": "string o null",
    "tone": "string o null",
    "universe": "string",
    "central_conflict": "string",
    "narrative_direction": "string",
    "endgame": "string",
    "main_characters": [
      {{"name": "string", "description": "string", "appearance_prompt": "string"}}
    ],
    "main_locations": [
      {{"name": "string", "description": "string", "visual_prompt": "string"}}
    ]
  }}
}}

Ahora define la serie siguiendo TODAS las reglas."""
