"""Tests del worker de ComfyUI (SPEC §8.3, ROADMAP §1).

W-01: listado de candidatas de polling (consulta en el repositorio).
Los bloques W-02 (claim CAS), W-03 (abandono), W-04 (ciclo) y W-05
(resiliencia) añadirán aquí sus escenarios.
"""


import pytest
from sqlalchemy import select

from app.core.exceptions import NotFoundError
from app.models.generation import Generation
from app.repositories.generation_repository import GenerationRepository
from app.services.narrative.generation_service import GenerationService

from tests.test_h3_1_structure import (  # noqa: F401
    fresh,
    make_session_maker,
    run,
    test_db_url,
)
from tests.test_h3_4_production import (  # noqa: F401
    FakeBridge,
    _seed_approved_chapter_with_shot,
)


async def _create_generation(session, shot_id: int, status: str) -> Generation:
    """Crea una generación vía repo y fija su estado (el default es 'queued')."""
    repo = GenerationRepository(session)
    generation = await repo.create(
        shot_id,
        await repo.next_attempt_number(shot_id),
        "prompt de prueba",
        {"prompt": {"P": {"inputs": {"text": "prompt de prueba"}}}},
        {"seed": 1},
    )
    generation.status = status
    return generation


def test_list_poll_candidates_returns_queued_and_rendering(fresh):
    """W-01: solo 'queued' y 'rendering' son candidatas, ordenadas por id
    (creación invertida para probar el ORDER BY y no el orden de inserción)."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            await _create_generation(session, shot_id, "rendering")
            await _create_generation(session, shot_id, "queued")
            await _create_generation(session, shot_id, "done")
            await _create_generation(session, shot_id, "failed")
            await _create_generation(session, shot_id, "rejected")
            await _create_generation(session, shot_id, "approved")
            await session.commit()
            candidates = await GenerationRepository(session).list_poll_candidates()
            assert [g.status for g in candidates] == ["rendering", "queued"]

    run(body())


def test_list_poll_candidates_excludes_terminal_states(fresh):
    """W-01: solo estados terminales -> ninguna candidata (el worker duerme)."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            await _create_generation(session, shot_id, "done")
            await _create_generation(session, shot_id, "rejected")
            await _create_generation(session, shot_id, "approved")
            await _create_generation(session, shot_id, "failed")
            await session.commit()
            candidates = await GenerationRepository(session).list_poll_candidates()
            assert candidates == []

    run(body())


def test_list_poll_candidates_empty(fresh):
    """W-01: mundo sin generaciones -> lista vacía."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            candidates = await GenerationRepository(session).list_poll_candidates()
            assert candidates == []

    run(body())


def test_claim_queued_marks_rendering(fresh):
    """W-02: reclamar una 'queued' -> True y 'rendering' persistido en BD."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            await _create_generation(session, shot_id, "queued")
            await session.commit()
            gen_id = (
                await session.scalars(select(Generation).where(Generation.status == "queued"))
            ).first().id
        async with make_session_maker(fresh)() as session:
            claimed = await GenerationRepository(session).claim_queued(gen_id)
            await session.commit()
            assert claimed is True
        # estado PERSISTIDO, leído en sesión nueva
        async with make_session_maker(fresh)() as session:
            gen = await GenerationRepository(session).get(gen_id)
            assert gen.status == "rendering"

    run(body())


def test_claim_queued_cas_only_one_winner(fresh):
    """W-02/CAS: dos workers sobre la misma 'queued' — el segundo claim
    encuentra la fila ya 'rendering' (commiteada por el primero) -> False."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            await _create_generation(session, shot_id, "queued")
            await session.commit()
            gen_id = (
                await session.scalars(select(Generation).where(Generation.status == "queued"))
            ).first().id
        async with make_session_maker(fresh)() as worker1:
            first = await GenerationRepository(worker1).claim_queued(gen_id)
            await worker1.commit()
        async with make_session_maker(fresh)() as worker2:
            second = await GenerationRepository(worker2).claim_queued(gen_id)
            await worker2.rollback()  # no cambió nada
        assert (first, second) == (True, False)

    run(body())


def test_claim_queued_ignores_non_queued(fresh):
    """W-02: el claim solo aplica a 'queued' — 'rendering' y terminales -> False
    y estado intacto."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            await _create_generation(session, shot_id, "rendering")
            await _create_generation(session, shot_id, "done")
            await session.commit()
            gen_repo = GenerationRepository(session)
            rendering = (
                await session.scalars(select(Generation).where(Generation.status == "rendering"))
            ).first()
            done = (
                await session.scalars(select(Generation).where(Generation.status == "done"))
            ).first()
            # ids capturados ANTES del rollback (que expira los objetos)
            rendering_id, done_id = rendering.id, done.id
            assert await gen_repo.claim_queued(rendering_id) is False
            assert await gen_repo.claim_queued(done_id) is False
            await session.rollback()
        async with make_session_maker(fresh)() as session:
            statuses = {
                g.id: g.status for g in (await session.scalars(select(Generation))).all()
            }
            assert statuses[rendering_id] == "rendering"
            assert statuses[done_id] == "done"

    run(body())


def test_abandon_pending_generation_persists_failed(fresh):
    """W-03: 'queued' y 'rendering' estancadas -> failed + motivo + finished_at,
    persistido en BD."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            await _create_generation(session, shot_id, "queued")
            await _create_generation(session, shot_id, "rendering")
            await session.commit()
            pending = (await session.scalars(select(Generation))).all()
            pending_ids = [g.id for g in pending if g.status in ("queued", "rendering")]
        async with make_session_maker(fresh)() as session:
            svc = GenerationService(session, FakeBridge())
            for gid in pending_ids:
                gen = await svc.abandon_pending_generation(
                    gid, "abandonada: sin terminar en 3600s (¿pod reiniciado?)"
                )
                assert gen.status == "failed"
        # estado PERSISTIDO, leído en sesión nueva
        async with make_session_maker(fresh)() as session:
            for gid in pending_ids:
                gen = await GenerationRepository(session).get(gid)
                assert gen.status == "failed"
                assert "3600s" in gen.error_detail
                assert gen.finished_at is not None

    run(body())


def test_abandon_is_idempotent_on_terminal(fresh):
    """W-03: solape de dos workers sobre una gen ya cerrada -> no-op."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            gen = await _create_generation(session, shot_id, "done")
            await session.commit()
            gen_id = gen.id
        async with make_session_maker(fresh)() as session:
            svc = GenerationService(session, FakeBridge())
            untouched = await svc.abandon_pending_generation(gen_id, "motivo que no debe aplicarse")
            assert untouched.status == "done"
            assert untouched.error_detail is None
            assert untouched.finished_at is None

    run(body())


def test_abandon_missing_generation_404(fresh):
    """W-03: generación inexistente -> NotFoundError (404, patrón approve/reject)."""
    async def body():
        async with make_session_maker(fresh)() as session:
            svc = GenerationService(session, FakeBridge())
            with pytest.raises(NotFoundError):
                await svc.abandon_pending_generation(999999, "motivo")

    run(body())
