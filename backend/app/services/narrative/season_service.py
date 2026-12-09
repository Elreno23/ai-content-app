"""SeasonService (PL-B1): planificación de temporada = su ARCO narrativo.

Flujo DEC-053: propuesta stateless (el frontend la retiene), persistencia
solo del arco aprobado en `seasons.arc`. Sin lista anticipada de capítulos:
los títulos y números los decide el LLM en el desarrollo dinámico de cada
capítulo (ChapterService). Regeneración: el contexto incluye lo ya
desarrollado y aprobado (R1.6); lo aprobado es intocable — el arco vigente
solo se sustituye con aprobación humana.
"""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NarrativeStateError, NotFoundError
from app.core.logging import log_op, tx_commit, tx_rollback
from app.models.season import Season
from app.repositories.season_repository import SeasonRepository
from app.repositories.series_repository import SeriesRepository
from app.schemas.parsers.planning_parser import SeasonPlanStructure
from app.services.ai.base_ai import BaseAIProvider
from app.services.narrative.context_builder import ContextBuilder

logger = logging.getLogger(__name__)


class SeasonService:
    def __init__(self, db: AsyncSession, llm_provider: BaseAIProvider) -> None:
        self.db = db
        self.provider = llm_provider
        self.season_repo = SeasonRepository(db)
        self.series_repo = SeriesRepository(db)
        self.context_builder = ContextBuilder(db)

    async def generate_season_plan(self, season_id: int, hints: dict | None = None):
        """Propuesta de arco SIN persistencia (DEC-049/053).

        Auto-detecta regeneración: si la temporada ya tiene arco aprobado,
        el contexto incluye lo desarrollado para respetar la continuidad.
        """
        season = await self._get_season(season_id)
        regeneration = season.arc is not None
        with log_op(
            "season.generate_plan", season_id=season_id,
            level=logging.INFO, regeneration=regeneration,
        ) as op:
            context = await self.context_builder.build_season_plan_context(
                season_id, include_developed=regeneration
            )
            prompt = self._build_season_plan_prompt(context, hints)
            proposal = await self.provider.generate_season_plan(prompt)
            op.add(arc_premise_len=len(proposal.arc.premise))
            return proposal

    async def approve_season_plan(
        self, season_id: int, plan: SeasonPlanStructure
    ) -> Season:
        """Aprueba la propuesta: persiste el arco en `seasons.arc`.

        Una transacción. La sustitución de un arco vigente requiere pasar
        por aquí (aprobación humana); lo ya desarrollado nunca cambia.
        """
        season = await self._get_season(season_id)
        with log_op(
            "season.approve_plan", season_id=season_id, level=logging.INFO
        ) as op:
            try:
                season.arc = plan.arc.model_dump(mode="json")
                await self.db.commit()
                tx_commit("season", season_id, "season.approve_plan")
            except Exception as e:
                await self.db.rollback()
                tx_rollback("season", season_id, "season.approve_plan",
                            error=type(e).__name__)
                raise
            op.add(regeneration=season.arc is not None)
            return season

    async def _get_season(self, season_id: int) -> Season:
        season = await self.season_repo.get(season_id)
        if season is None:
            raise NotFoundError(f"La temporada {season_id} no existe.")
        return season

    def _build_season_plan_prompt(self, context: dict, hints: dict | None) -> str:
        bible = context.get("bible") or {}
        bible_text = ", ".join(
            f"{k}: {v}" for k, v in bible.items() if v is not None
        ) or "Sin biblia definida"
        characters = (
            ", ".join(c["name"] for c in context.get("characters", []))
            or "(ninguno definido)"
        )
        locations = (
            ", ".join(context.get("locations", [])) or "(ninguna definida)"
        )
        hints_text = (
            "\n".join(f"- {k}: {v}" for k, v in (hints or {}).items() if v)
            or "(sin pistas adicionales)"
        )
        developed_text = ""
        if context.get("developed_chapters"):
            chapters_text = "\n".join(
                f"[Capítulo {ch['number']}] {ch.get('summary') or '(sin resumen)'}"
                for ch in context["developed_chapters"]
            )
            rolling = context.get("rolling_summary") or "(ninguno)"
            developed_text = f"""
CONTENIDO YA DESARROLLADO Y APROBADO (NO puede cambiar; la nueva propuesta
debe respetar esta continuidad y dar sentido a lo que viene después):
{chapters_text}

RESUMEN ACUMULADO DE LA HISTORIA:
{rolling}

Estás REGENERANDO el arco de una temporada ya en marcha."""
        return f"""Eres el showrunner de una serie narrativa. Tu única tarea es definir el ARCO
NARRATIVO de la temporada {context.get('season_number')} de la serie "{context.get('series_name')}".

BIBLIA DE LA SERIE:
{bible_text}

PERSONAJES EXISTENTES: {characters}
UBICACIONES EXISTENTES: {locations}
{developed_text}

PISTAS ADICIONALES DEL USUARIO (si existen, respétalas):
{hints_text}

QUÉ ES EL ARCO:
- premise: la promesa dramática de la temporada (qué quiere el espectador ver).
- climax: el punto de mayor tensión hacia el que converge la temporada.
- resolution: cómo se cierra la temporada.

NO definas capítulos, títulos ni números: el desarrollo de cada capítulo es
dinámico y lo decide el guionista en su momento.

REGLAS:
- Escribe en español; los tres campos coherentes entre sí y con la biblia.
{('- Coherente con el contenido ya desarrollado.' if developed_text else '')}

REGLAS DE FORMATO:
- Devuelve SOLO JSON, sin texto fuera del JSON, sin campos adicionales.
- Estructura exacta:
{{
  "season_plan": {{
    "arc": {{
      "premise": "string",
      "climax": "string",
      "resolution": "string"
    }}
  }}
}}

Ahora define el arco de la temporada siguiendo TODAS las reglas."""
