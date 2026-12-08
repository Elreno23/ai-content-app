"""SeriesService (PL-A1, rediseño DEC-049): definición de serie SIN persistir
propuestas.

Flujo aprobado: el LLM propone (stateless, el frontend retiene la propuesta),
el usuario revisa y solo lo aprobado se persiste. `generate_proposal` no toca
PostgreSQL; `approve_proposal` revalida la propuesta y crea la serie con su
biblia y catálogo en UNA transacción (rollback total). La serie nace con la
identidad narrativa congelada (DEC-048/R1.5): la biblia es write-once.
"""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import log_op, tx_commit, tx_rollback
from app.models.character import Character
from app.models.location import Location
from app.models.series import Series
from app.repositories.character_repository import CharacterRepository
from app.repositories.location_repository import LocationRepository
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
        self.character_repo = CharacterRepository(db)
        self.location_repo = LocationRepository(db)

    async def generate_proposal(
        self, brief: str | None, hints: dict | None
    ) -> SeriesDefinitionStructure:
        """Genera una propuesta narrativa SIN persistir nada (DEC-049).

        El frontend retiene la propuesta para revisión; si el usuario la
        aprueba, la envía de vuelta a approve_proposal. Rechazada: se
        descarta sin dejar rastro en la BD.
        """
        with log_op("series.generate_proposal", level=logging.INFO) as op:
            prompt = self._build_definition_prompt(brief, hints)
            proposal = await self.provider.generate_series_definition(prompt)
            op.add(title=proposal.title, characters=len(proposal.main_characters))
            return proposal

    async def approve_proposal(
        self,
        definition: SeriesDefinitionStructure,
        name: str | None = None,
        max_chapters_per_season: int | None = None,
    ) -> tuple[Series, list[Character], list[Location]]:
        """Aprueba una propuesta: crea la serie congelando su identidad.

        Revalidación: la propuesta llega re-parseada como
        SeriesDefinitionStructure (el router la valida con el parser antes
        de llamar aquí). Una transacción: Series + bible + catálogo;
        rollback total ante cualquier fallo. La serie nace congelada
        (DEC-048/R1.5): biblia write-once.
        """
        with log_op("series.approve_proposal", level=logging.INFO) as op:
            try:
                series = await self.series_repo.create(
                    name or definition.title or NO_TITLE_FALLBACK,
                    bible={
                        "premise": definition.premise,
                        "genre": definition.genre,
                        "tone": definition.tone,
                        "universe": definition.universe,
                        "central_conflict": definition.central_conflict,
                        "narrative_direction": definition.narrative_direction,
                        "endgame": definition.endgame,
                    },
                    max_chapters_per_season=max_chapters_per_season,
                )
                characters = await self._materialize_catalog(
                    series.id, definition.main_characters, "character"
                )
                locations = await self._materialize_catalog(
                    series.id, definition.main_locations, "location"
                )
                await self.db.commit()
                tx_commit("series", series.id, "series.approve_proposal")
            except Exception as e:
                await self.db.rollback()
                tx_rollback(
                    "series", 0, "series.approve_proposal", error=type(e).__name__
                )
                raise
            op.add(series_id=series.id,
                   characters=len(characters), locations=len(locations))
            return series, characters, locations

    async def _materialize_catalog(
        self, series_id: int, items: list, kind: str
    ) -> list[Character | Location]:
        """Crea el catálogo de la definición aprobada (filas reales)."""
        assert kind in ("character", "location")
        repo = self.character_repo if kind == "character" else self.location_repo
        out: list[Character | Location] = []
        for item in items:
            if kind == "character":
                obj: Character | Location = Character(
                    series_id=series_id,
                    name=item.name,
                    description=item.description,
                    appearance_prompt=item.appearance_prompt,
                )
            else:
                obj = Location(
                    series_id=series_id,
                    name=item.name,
                    description=item.description,
                    visual_prompt=item.visual_prompt,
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
