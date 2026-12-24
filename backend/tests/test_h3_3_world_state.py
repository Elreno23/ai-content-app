import logging

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import LLMResponseError
from app.models.chapter import Chapter
from app.models.character import Character
from app.models.event import Event
from app.models.location import Location
from app.models.rolling_summary import RollingSummary
from app.models.season import Season
from app.models.series import Series
from app.repositories.character_repository import CharacterRepository
from app.repositories.event_repository import EventRepository
from app.repositories.location_repository import LocationRepository
from app.repositories.relationship_repository import RelationshipRepository
from app.repositories.beat_repository import BeatRepository
from app.repositories.scene_repository import SceneRepository
from app.repositories.world_state_repository import WorldStateRepository
from app.schemas.parsers.chapter_parser import ChapterOutput, EventProposal
from app.services.narrative.chapter_service import ChapterService
from app.services.narrative.context_builder import ContextBuilder
from app.services.narrative.world_state_service import WorldStateService

from tests.test_h3_1_structure import (  # noqa: F401
    fresh,
    make_session_maker,
    run,
    test_db_url,
)
from tests.test_h3_2_narrative import valid_chapter_payload


def payload_with_events() -> dict:
    payload = valid_chapter_payload()
    payload["chapter"]["events"] = [
        {
            "type": "CHARACTER_ARRIVES",
            "description": "Andres llega a la casa de Juan con una maleta llena de papeles.",
            "characters": ["Juan", "Andres"],
            "location": "Sala",
        },
        {
            "type": "OFFER_MADE",
            "description": "Andres presenta la oferta de negocio a Juan sobre la mesa.",
            "characters": ["Andres"],
            "location": "Sala",
        },
        {
            "type": "CHARACTER_ARRIVES",
            "description": "Un personaje que no existe aparece de la nada en la escena.",
            "characters": ["PersonajeInexistente"],
            "location": "Sala",
        },
    ]
    return payload


def structure_with_events():
    return ChapterOutput.model_validate(payload_with_events()).chapter


class FakeProvider:
    def __init__(self, structure=None, error=None):
        self.structure = structure
        self.error = error
        self.last_summary_prompt = None

    async def generate_chapter_structure(self, prompt):
        if self.error is not None:
            raise self.error
        return self.structure

    async def generate_rolling_summary(self, prompt):
        self.last_summary_prompt = prompt
        return "Resumen simulado de la historia acumulada hasta ahora."

    async def generate_image_prompt(self, beat_text, visual_context, token_limit):
        raise NotImplementedError


async def _seed_full_world(session) -> tuple[int, int]:
    """Serie + temporada + capítulo + personajes Juan/Andres + ubicación Sala.

    Retorna (chapter_id, season_id).
    """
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
        session.add(Character(series_id=series.id, name=name, description=f"{name} desc."))
    session.add(Location(series_id=series.id, name="Sala", description="Salon de la casa."))
    await session.commit()
    return chapter.id, season.id


# ---------- Repos del plano 2 ----------


def test_character_and_location_unique_per_series(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            characters = CharacterRepository(session)
            locations = LocationRepository(session)
            series = Series(name="S")
            session.add(series)
            await session.flush()
            await characters.create(series.id, "Juan")
            await locations.create(series.id, "Sala")
            await session.commit()
            series_id = series.id
        # duplicados (case-insensitive) violan el índice único funcional
        async with make_session_maker(fresh)() as session:
            characters = CharacterRepository(session)
            locations = LocationRepository(session)
            with pytest.raises(IntegrityError):
                await characters.create(series_id, "juan")
            await session.rollback()
            with pytest.raises(IntegrityError):
                await locations.create(series_id, "sala")
            await session.rollback()
            assert (await characters.find_by_name(series_id, "JUAN")).name == "Juan"

    run(body())


def test_relationship_ordered_and_unique(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            series = Series(name="S")
            session.add(series)
            await session.flush()
            characters = CharacterRepository(session)
            c1 = await characters.create(series.id, "Juan")
            c2 = await characters.create(series.id, "Andres")
            rels = RelationshipRepository(session)
            rel = await rels.create(series.id, c2.id, c1.id, "hermanos", "tenso")
            assert rel.character_a_id == min(c1.id, c2.id)
            with pytest.raises(IntegrityError):
                await rels.create(series.id, c1.id, c2.id, "hermanos", "tenso")
            await session.rollback()

    run(body())


# ---------- propose_validate (P2/P3/P9) ----------


def test_validate_proposals_partial_rejection(fresh):
    """DEC-052: validate_proposals devuelve SOLO las válidas; no persiste nada."""

    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id, season_id = await _seed_full_world(session)
            chapter = await session.get(Chapter, chapter_id)
            season = await session.get(Season, season_id)
            service = WorldStateService(session, FakeProvider())
            valid = await service.validate_proposals(
                chapter, season.series_id, structure_with_events().events
            )
            assert len(valid) == 2
            assert all(p.type != "CHARACTER_LEAVES" for p in valid)
            # sin persistencia: la tabla de eventos queda vacía
            assert (
                await session.scalars(select(Event).where(Event.chapter_id == chapter_id)).first()
                is None
            )


def test_validate_proposals_location_rejection(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id, season_id = await _seed_full_world(session)
            chapter = await session.get(Chapter, chapter_id)
            season = await session.get(Season, season_id)
            service = WorldStateService(session, FakeProvider())
            structure = structure_with_events()
            structure.events[0].location = "CocinaInexistente"
            valid = await service.validate_proposals(chapter, season.series_id, structure.events)
            assert len(valid) == 2
            assert all(p.location != "CocinaInexistente" for p in valid)


def test_validate_proposals_rejects_type_out_of_convention(fresh):
    """R6.2/DEC-062 (D1): type fuera de la convención VERBO_OBJETO -> rechazo."""
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id, season_id = await _seed_full_world(session)
            chapter = await session.get(Chapter, chapter_id)
            season = await session.get(Season, season_id)
            service = WorldStateService(session, FakeProvider())
            structure = structure_with_events()
            structure.events[0].type = "Character_Arrives"  # minúsculas: fuera de convención
            valid = await service.validate_proposals(chapter, season.series_id, structure.events)
            # el 3er evento ya caía por referencia inexistente; ahora cae el 1º por formato
            assert [p.type for p in valid] == ["OFFER_MADE"]

    run(body())


def test_validate_proposals_rejects_duplicate_events(fresh):
    """R6.2/DEC-062 (D2): type+description idénticos -> el duplicado se rechaza
    y el primero se conserva."""
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id, season_id = await _seed_full_world(session)
            chapter = await session.get(Chapter, chapter_id)
            season = await session.get(Season, season_id)
            service = WorldStateService(session, FakeProvider())
            structure = structure_with_events()
            duplicate = EventProposal(
                type="CHARACTER_ARRIVES",
                description="Andres llega a la casa de Juan con una maleta llena de papeles.",
                characters=["Juan", "Andres"],
                location="Sala",
            )
            valid = await service.validate_proposals(
                chapter, season.series_id, structure.events + [duplicate]
            )
            # 3º rechazado por refs, duplicado rechazado: quedan 1º y 2º
            assert len(valid) == 2
            assert sum(1 for p in valid if p.type == "CHARACTER_ARRIVES") == 1

    run(body())


def test_coherence_warnings_without_rejection(fresh, caplog):
    """R6.2/DEC-062 (D3): personajes del evento ausentes de los beats y
    location ajena a las escenas -> warning, la propuesta sigue válida."""
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id, season_id = await _seed_full_world(session)
            chapter = await session.get(Chapter, chapter_id)
            season = await session.get(Season, season_id)
            service = WorldStateService(session, FakeProvider())
            caplog.set_level(logging.WARNING, logger="app.ops")
            valid = await service.validate_proposals(
                chapter, season.series_id, structure_with_events().events[:2]
            )
            assert len(valid) == 2  # los warnings NO descartan
        kinds = {r.kind for r in caplog.records if r.getMessage() == "coherence.warning"}
        assert "event.characters_not_in_beats" in kinds
        assert "event.location_not_in_scenes" in kinds

    run(body())


def test_coherence_warning_only_for_missing(fresh, caplog):
    """R6.2/DEC-062 (D3): los personajes presentes en los beats y la location
    de una escena no generan warning; solo lo que falta."""
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id, season_id = await _seed_full_world(session)
            chapter = await session.get(Chapter, chapter_id)
            season = await session.get(Season, season_id)
            scene = await SceneRepository(session).create(
                chapter_id, 1, title=None, summary="Escena en la sala del test."
            )
            location = (
                await session.scalars(select(Location).where(Location.name == "Sala"))
            ).first()
            scene.location_id = location.id
            juan = (
                await session.scalars(select(Character).where(Character.name == "Juan"))
            ).first()
            await BeatRepository(session).create(
                scene.id, 1, "Juan cruza la sala del test.", characters=[juan]
            )
            await session.commit()
            service = WorldStateService(session, FakeProvider())
            proposal = EventProposal(
                type="CHARACTER_ARRIVES",
                description="Andres llega a la casa de Juan con una maleta llena de papeles.",
                characters=["Juan", "Andres"],
                location="Sala",
            )
            caplog.set_level(logging.WARNING, logger="app.ops")
            valid = await service.validate_proposals(chapter, season.series_id, [proposal])
            assert len(valid) == 1
        warnings = [r for r in caplog.records if r.getMessage() == "coherence.warning"]
        assert len(warnings) == 1
        assert warnings[0].kind == "event.characters_not_in_beats"
        assert "Andres" in warnings[0].detail and "Juan" not in warnings[0].detail

    run(body())


# ---------- snapshot + resumen rodante (solo al aprobar) ----------


def test_approve_freezes_snapshot_and_rolling_summary(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id, season_id = await _seed_full_world(session)
            provider = FakeProvider(structure=structure_with_events())
            service = ChapterService(session, provider)
            result = await service.develop_next_chapter(season_id)
            chapter_id = result.chapter.id
            # DEC-052: develop-next valida y devuelve propuestas; no persiste eventos
            assert len(result.proposals) == 2
            assert result.snapshot is None
            events = (
                await session.scalars(select(Event).where(Event.chapter_id == chapter_id))
            ).all()
            assert len(events) == 0
            # la aprobación recibe las propuestas y materializa los oficiales
            approved = await service.approve_narrative(chapter_id, proposals=result.proposals)
            assert approved.chapter.narrative_status == "narrative_approved"
            assert sorted(approved.snapshot["characters_present"]) == ["Andres", "Juan"]
            assert "Sala" in approved.snapshot["locations_used"]
            assert approved.events_created == 2
            assert approved.rolling_summary.startswith("Resumen simulado")
            assert "CAPÍTULO 2 - RESUMEN" in provider.last_summary_prompt
            assert "CHARACTER_ARRIVES" in provider.last_summary_prompt

    run(body())


def test_rolling_summary_chains_from_previous_season(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id, season1_id = await _seed_full_world(session)
            series_id = (await session.get(Season, season1_id)).series_id
            season2 = Season(
                series_id=series_id,
                number=2,
                arc={
                    "premise": "Premisa del arco del test de la temporada.",
                    "climax": "Clímax del arco del test de la temporada.",
                    "resolution": "Resolución del arco del test de la temporada.",
                },
            )
            session.add(season2)
            await session.flush()
            ch2 = Chapter(season_id=season2.id, number=1)
            session.add(ch2)
            await session.commit()
            repo = WorldStateRepository(session)
            await repo.upsert_rolling_summary(season1_id, "resumen final de la temporada 1")
            provider = FakeProvider(structure=structure_with_events())
            service = ChapterService(session, provider)
            result = await service.develop_next_chapter(season2.id)
            ch2_id = result.chapter.id
            await service.approve_narrative(ch2_id)
            assert "resumen final de la temporada 1" in provider.last_summary_prompt

    run(body())


def test_rolling_summary_upsert_single_row(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id, season_id = await _seed_full_world(session)
            repo = WorldStateRepository(session)
            await repo.upsert_rolling_summary(season_id, "primera version del resumen")
            await repo.upsert_rolling_summary(season_id, "segunda version del resumen")
            rows = (await session.scalars(select(RollingSummary))).all()
            assert len(rows) == 1
            assert rows[0].summary == "segunda version del resumen"

    run(body())


def test_develop_atomic_on_llm_failure(fresh):
    """DEC-055: un fallo del LLM no deja filas ni consume número."""

    async def body():
        chapter_id, season_id = None, None
        async with make_session_maker(fresh)() as session:
            chapter_id, season_id = await _seed_full_world(session)
        provider = FakeProvider(error=LLMResponseError("salida invalida"))
        async with make_session_maker(fresh)() as session:
            service = ChapterService(session, provider)
            with pytest.raises(LLMResponseError):
                await service.develop_next_chapter(season_id)
        async with make_session_maker(fresh)() as session:
            # ni capítulo nuevo ni eventos: la transacción nunca abrió
            chapters = (await session.scalars(select(Chapter))).all()
            assert len(chapters) == 1  # solo el chapter_id del seed
            assert await EventRepository(session).list_by_chapter(chapter_id) == []

    run(body())


def test_context_builder_v2_includes_world_state(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id, season_id = await _seed_full_world(session)
            provider = FakeProvider(structure=structure_with_events())
            service = ChapterService(session, provider)
            result = await service.develop_next_chapter(season_id)
            chapter_id = result.chapter.id
            await service.approve_narrative(chapter_id)
        async with make_session_maker(fresh)() as session:
            season = await session.get(Season, season_id)
            context = await ContextBuilder(session).build_next_chapter_context(season)
            assert context["rolling_summary"] == (
                "Resumen simulado de la historia acumulada hasta ahora."
            )
            assert context["latest_snapshot"]["chapter_number"] == 2
            assert context["chapter_number"] == 3  # next_number cuenta todos los capítulos
            assert [c["name"] for c in context["characters"]] == ["Andres", "Juan"]

    run(body())


def test_snapshot_unique_per_chapter(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id, _ = await _seed_full_world(session)
            repo = WorldStateRepository(session)
            await repo.save_snapshot(chapter_id, {"chapter_number": 1})
            with pytest.raises(IntegrityError):
                await repo.save_snapshot(chapter_id, {"chapter_number": 1})
            await session.rollback()

    run(body())
