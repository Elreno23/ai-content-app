import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import LLMResponseError
from app.models.beat import Beat
from app.models.chapter import Chapter
from app.models.character import Character
from app.models.location import Location
from app.models.season import Season
from app.models.series import Series
from app.models.scene import Scene
from app.services.narrative.chapter_service import ChapterService
from app.services.narrative.visual_service import FALLBACK_STYLE_SUFFIX, VisualService
from tests.test_h3_1_structure import (  # noqa: F401
    fresh,
    make_session_maker,
    run,
    test_db_url,
)
from tests.test_h3_3_world_state import FakeProvider


def payload_with_visual_context() -> dict:
    """Estructura válida + ubicación por escena + personajes por beat."""
    payload = {
        "chapter": {
            "title": "La Oferta",
            "summary": "Andres llega con una propuesta que Juan no puede rechazar.",
            "scenes": [
                {
                    "number": i,
                    "title": f"Escena {i}",
                    "summary": f"Resumen concreto de la escena {i} del capitulo.",
                    "location": "Sala",
                    "beats": [
                        {
                            "number": 1,
                            "content": f"Primera accion concreta de la escena {i} del test.",
                            "characters": ["Juan", "Andres"],
                        },
                        {
                            "number": 2,
                            "content": f"Segunda accion concreta de la escena {i} del test.",
                            "characters": ["Andres"],
                        },
                    ],
                }
                for i in range(1, 5)
            ],
        }
    }
    # la escena 3 referencia una ubicación inexistente y un personaje inexistente
    payload["chapter"]["scenes"][2]["location"] = "CocinaInexistente"
    payload["chapter"]["scenes"][2]["beats"][0]["characters"].append("Fantasma")
    return payload


class VisualContextProvider(FakeProvider):
    def __init__(self, structure=None, error=None):
        super().__init__(structure=structure, error=error)
        self.image_prompts = []

    async def generate_image_prompt(self, beat_text, visual_context, token_limit):
        self.image_prompts.append(visual_context)
        if self.error is not None:
            raise self.error
        return "door, warm light, cinematic"


async def _seed_world(session) -> int:
    """Serie + temporada + capítulo + personajes + ubicación. Retorna chapter_id."""
    series = Series(name="S", bible={"tone": "drama"})
    session.add(series)
    await session.flush()
    season = Season(
        series_id=series.id,
        number=1,
        arc={
            "premise": "Premisa del arco del test de la temporada.",
            "climax": "Clímax del arco del test de la temporada.",
            "resolution": "Resolución del arco del test de la temporada.",
        },
    )
    session.add(season)
    await session.flush()
    chapter = Chapter(season_id=season.id, number=1)
    session.add(chapter)
    await session.flush()
    for name in ("Juan", "Andres"):
        session.add(
            Character(
                series_id=series.id,
                name=name,
                description=f"{name}",
                appearance_prompt=f"{name.lower()} visual appearance",
            )
        )
    session.add(
        Location(
            series_id=series.id,
            name="Sala",
            visual_prompt="dim living room",
        )
    )
    await session.commit()
    return chapter.id


def structure_with_visual_context():
    from app.schemas.parsers.chapter_parser import ChapterOutput

    return ChapterOutput.model_validate(payload_with_visual_context()).chapter


def test_scene_location_and_beat_characters_persisted(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id = await _seed_world(session)
            provider = VisualContextProvider(structure=structure_with_visual_context())
            service = ChapterService(session, provider)
            season_id = (await session.get(Chapter, chapter_id)).season_id
            result = await service.develop_next_chapter(season_id)
            chapter_id = result.chapter.id
            assert result.chapter.narrative_status == "narrative_complete"
            # escenas 1,2,4 con ubicación resuelta; 3 con warning y sin ubicación
            scenes = (
                await session.scalars(
                    select(Scene).where(Scene.chapter_id == chapter_id).order_by(Scene.number)
                )
            ).all()
            assert [s.location.name if s.location else None for s in scenes] == [
                "Sala",
                "Sala",
                None,
                "Sala",
            ]
            # beats con personajes enlazados
            beats_sc1 = (
                await session.scalars(
                    select(Beat).where(Beat.scene_id == scenes[0].id).order_by(Beat.number)
                )
            ).all()
            assert sorted(c.name for c in beats_sc1[0].characters) == ["Andres", "Juan"]
            assert [c.name for c in beats_sc1[1].characters] == ["Andres"]
            # escena 3: personajes válidos enlazados, Fantasma rechazado
            beats_sc3 = (
                await session.scalars(
                    select(Beat).where(Beat.scene_id == scenes[2].id).order_by(Beat.number)
                )
            ).all()
            assert sorted(c.name for c in beats_sc3[0].characters) == ["Andres", "Juan"]

    run(body())


def test_beat_characters_unique_per_beat(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id = await _seed_world(session)
            provider = VisualContextProvider(structure=structure_with_visual_context())
            season_id = (await session.get(Chapter, chapter_id)).season_id
            result = await ChapterService(session, provider).develop_next_chapter(season_id)
            chapter_id = result.chapter.id
            scenes = (
                await session.scalars(select(Scene).where(Scene.chapter_id == chapter_id))
            ).all()
            beats = (
                await session.scalars(
                    select(Beat).where(Beat.scene_id == scenes[0].id).order_by(Beat.number)
                )
            ).all()
            # insertar la fila de enlace duplicada a nivel BD: PK compuesta lo impide
            from sqlalchemy import text

            link = (
                await session.execute(
                    text("SELECT character_id FROM beat_characters WHERE beat_id = :b LIMIT 1"),
                    {"b": beats[0].id},
                )
            ).scalar()
            with pytest.raises(IntegrityError):
                await session.execute(
                    text("INSERT INTO beat_characters (beat_id, character_id) VALUES (:b, :c)"),
                    {"b": beats[0].id, "c": link},
                )
            await session.rollback()

    run(body())


def test_cascade_character_deletes_beat_links(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id = await _seed_world(session)
            provider = VisualContextProvider(structure=structure_with_visual_context())
            season_id = (await session.get(Chapter, chapter_id)).season_id
            await ChapterService(session, provider).develop_next_chapter(season_id)
            juan = (
                await session.scalars(select(Character).where(Character.name == "Juan"))
            ).first()
            await session.delete(juan)
            await session.commit()
            beats = (await session.scalars(select(Beat))).all()
            linked = [c.name for b in beats for c in b.characters]
            assert "Juan" not in linked

    run(body())


def test_dispatch_builds_visual_context_internally(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id = await _seed_world(session)
            provider = VisualContextProvider(structure=structure_with_visual_context())
            service = ChapterService(session, provider)
            season_id = (await session.get(Chapter, chapter_id)).season_id
            result = await service.develop_next_chapter(season_id)
            chapter_id = result.chapter.id
            await service.approve_narrative(chapter_id)
            scenes = (
                await session.scalars(
                    select(Scene).where(Scene.chapter_id == chapter_id).order_by(Scene.number)
                )
            ).all()
            beats = (
                await session.scalars(
                    select(Beat).where(Beat.scene_id == scenes[0].id).order_by(Beat.number)
                )
            ).all()
            from app.repositories.shot_repository import ShotRepository

            shot = await ShotRepository(session).create(
                beats[0].id, 1, description=beats[0].content
            )
            await session.commit()
        fake_bridge = __import__("tests.test_h3_4_production", fromlist=["FakeBridge"]).FakeBridge()
        visual_provider = VisualContextProvider()
        visual = VisualService(session, visual_provider, fake_bridge)
        # SIN parámetro visual_context: el contexto sale de la BD (A)
        result = await visual.dispatch_shot(shot.id)
        ctx = visual_provider.image_prompts[0]
        assert sorted(ctx["character_appearances"]) == [
            "andres visual appearance",
            "juan visual appearance",
        ]  # beat 1: Juan + Andres
        assert ctx["location_visual"] == "dim living room"
        gen = result.generation
        assert gen.prompt_text == gen.workflow_snapshot["prompt"]["P"]["inputs"]["text"]

    run(body())


def test_dispatch_fallback_uses_db_context(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id = await _seed_world(session)
            provider = VisualContextProvider(structure=structure_with_visual_context())
            service = ChapterService(session, provider)
            season_id = (await session.get(Chapter, chapter_id)).season_id
            result = await service.develop_next_chapter(season_id)
            chapter_id = result.chapter.id
            await service.approve_narrative(chapter_id)
            scenes = (
                await session.scalars(
                    select(Scene).where(Scene.chapter_id == chapter_id).order_by(Scene.number)
                )
            ).all()
            beats = (
                await session.scalars(
                    select(Beat).where(Beat.scene_id == scenes[0].id).order_by(Beat.number)
                )
            ).all()
            from app.repositories.shot_repository import ShotRepository

            shot = await ShotRepository(session).create(
                beats[0].id, 1, description=beats[0].content
            )
            await session.commit()
        fake_bridge = __import__("tests.test_h3_4_production", fromlist=["FakeBridge"]).FakeBridge()
        failing = VisualContextProvider(error=LLMResponseError("fallo"))
        visual = VisualService(session, failing, fake_bridge)
        result = await visual.dispatch_shot(shot.id)
        p = result.generation.prompt_text
        assert "juan visual appearance" in p  # apariencia del personaje del beat
        assert "dim living room" in p  # visual prompt de la ubicación
        # sufijo de estilo vigente (prosa natural Flux3, DEC-057): se aserta
        # contra la constante para que el test sobreviva a futuros ajustes
        assert p.endswith(FALLBACK_STYLE_SUFFIX + ".")

    run(body())
