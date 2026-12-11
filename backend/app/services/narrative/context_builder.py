"""ContextBuilder (H3.3): ensambla el contexto del LLM.

v3: biblia + resúmenes de capítulos anteriores +
resumen rodante disponible (temporada actual, o final de la anterior si esta
aún no tiene) + snapshot más reciente de la serie + fichas de personajes.
Solo lectura: nunca muta la base de datos ni llama al LLM.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chapter import Chapter
from app.models.season import Season
from app.models.series import Series
from app.repositories.character_repository import CharacterRepository
from app.repositories.location_repository import LocationRepository
from app.repositories.world_state_repository import WorldStateRepository
from app.repositories.chapter_repository import ChapterRepository


class ContextBuilder:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.chapter_repo = ChapterRepository(db)
        self.character_repo = CharacterRepository(db)
        self.location_repo = LocationRepository(db)
        self.world_state_repo = WorldStateRepository(db)

    async def build_next_chapter_context(self, season: Season) -> dict:
        """Contexto del PRÓXIMO capítulo de una temporada (DEC-055).

        Recibe la Season YA LEÍDA por el servicio (puerta del arco ya
        validada): calcula el número siguiente, y ensambla arco, biblia,
        catálogo, resúmenes previos, resumen rodante y snapshot. El capítulo
        todavía no existe: se crea dentro de la transacción del desarrollo.
        """
        series = await self.db.get(Series, season.series_id)
        next_number = await self.chapter_repo.next_number(season.id)
        previous_rows = await self.db.scalars(
            select(Chapter).where(Chapter.season_id == season.id).order_by(Chapter.number)
        )
        previous_all = previous_rows.all()
        previous = [
            {
                "number": ch.number,
                "title": ch.title,
                "summary": ch.summary,
                "narrative_status": ch.narrative_status,
            }
            for ch in previous_all
        ]
        characters = [
            {"name": c.name, "description": c.description}
            for c in await self.character_repo.list_by_series(series.id)
        ]
        locations = [loc.name for loc in await self.location_repo.list_by_series(series.id)]
        rolling = await self.world_state_repo.get_rolling_summary(season.id)
        if rolling is None:
            previous_season = await self.db.scalar(
                select(Season).where(
                    Season.series_id == series.id,
                    Season.number < season.number,
                )
            )
            if previous_season is not None:
                rolling = await self.world_state_repo.get_rolling_summary(previous_season.id)
        latest_snapshot = await self.world_state_repo.get_latest_snapshot_for_series(series.id)
        return {
            "series_name": series.name,
            "bible": series.bible,
            "max_chapters_per_season": series.max_chapters_per_season,
            "season_number": season.number,
            "chapter_number": next_number,
            "season_arc": season.arc,  # PL-B1: conductor del desarrollo dinámico
            "previous_chapters": previous,
            "characters": characters,
            "locations": locations,
            "rolling_summary": rolling.summary if rolling else None,
            "latest_snapshot": latest_snapshot.payload if latest_snapshot else None,
        }

    async def build_season_plan_context(
        self, season_id: int, include_developed: bool = False
    ) -> dict:
        """Contexto para la generación del arco de temporada (PL-B1).

        Base: biblia + catálogo + número de temporada. Regeneración
        (include_developed): añade los capítulos ya desarrollados (resúmenes)
        y el resumen rodante, para que la nueva propuesta respete la
        continuidad (R1.6).
        """
        season = await self.db.get(Season, season_id)
        if season is None:
            raise ValueError(f"Temporada {season_id} no encontrada")
        series = await self.db.get(Series, season.series_id)
        context = {
            "series_name": series.name,
            "bible": series.bible,
            "season_number": season.number,
            "characters": [
                {"name": c.name, "description": c.description}
                for c in await self.character_repo.list_by_series(series.id)
            ],
            "locations": [loc.name for loc in await self.location_repo.list_by_series(series.id)],
        }
        if include_developed:
            developed = await self.db.scalars(
                select(Chapter)
                .where(
                    Chapter.season_id == season.id,
                    Chapter.narrative_status.in_(("narrative_complete", "narrative_approved")),
                )
                .order_by(Chapter.number)
            )
            context["developed_chapters"] = [
                {
                    "number": ch.number,
                    "title": ch.title,
                    "summary": ch.summary,
                    "narrative_status": ch.narrative_status,
                }
                for ch in developed
            ]
            rolling = await self.world_state_repo.get_rolling_summary(season.id)
            context["rolling_summary"] = rolling.summary if rolling else None
        return context
