"""ContextBuilder (H3.3): ensambla el contexto del LLM.

v2: biblia + loglines de capítulos anteriores + logline del capítulo propio +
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


class ContextBuilder:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.character_repo = CharacterRepository(db)
        self.location_repo = LocationRepository(db)
        self.world_state_repo = WorldStateRepository(db)

    async def build_chapter_context(self, chapter_id: int) -> dict:
        chapter = await self.db.get(Chapter, chapter_id)
        if chapter is None:
            raise ValueError(f"Capítulo {chapter_id} no encontrado")
        season = await self.db.get(Season, chapter.season_id)
        series = await self.db.get(Series, season.series_id)
        previous_rows = await self.db.scalars(
            select(Chapter)
            .where(
                Chapter.season_id == season.id,
                Chapter.number < chapter.number,
            )
            .order_by(Chapter.number)
        )
        previous = [
            {
                "number": ch.number,
                "logline": ch.logline,
                "narrative_status": ch.narrative_status,
            }
            for ch in previous_rows
        ]
        characters = [
            {"name": c.name, "description": c.description}
            for c in await self.character_repo.list_by_series(series.id)
        ]
        locations = [l.name for l in await self.location_repo.list_by_series(series.id)]
        rolling = await self.world_state_repo.get_rolling_summary(season.id)
        if rolling is None:
            previous_season = await self.db.scalar(
                select(Season).where(
                    Season.series_id == series.id,
                    Season.number < season.number,
                )
            )
            if previous_season is not None:
                rolling = await self.world_state_repo.get_rolling_summary(
                    previous_season.id
                )
        latest_snapshot = await self.world_state_repo.get_latest_snapshot_for_series(
            series.id
        )
        return {
            "series_name": series.name,
            "bible": series.bible,
            "max_chapters_per_season": series.max_chapters_per_season,
            "season_number": season.number,
            "chapter_number": chapter.number,
            "chapter_logline": chapter.logline,
            "previous_chapters": previous,
            "characters": characters,
            "locations": locations,
            "rolling_summary": rolling.summary if rolling else None,
            "latest_snapshot": latest_snapshot.payload if latest_snapshot else None,
        }
