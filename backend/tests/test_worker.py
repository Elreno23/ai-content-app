"""Tests del worker de ComfyUI (SPEC §8.3, ROADMAP §1).

W-01: listado de candidatas de polling (consulta en el repositorio).
W-02: reclamación atómica CAS.
W-03: abandono de generaciones estancadas.
W-04: ciclo de procesamiento (process_pending).
W-05: resiliencia ante errores transitorios de ComfyUI y propagación del resto.
"""


import logging

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.core.exceptions import (
    ComfyUIConnectionError,
    ComfyUIResponseError,
    ComfyUITimeoutError,
    ComfyUIWorkflowError,
    NotFoundError,
)
from app.models.generation import Generation
from app.repositories.generation_repository import GenerationRepository
from app.services.narrative.generation_service import GenerationService
from app.worker import process_pending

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


class FlakyBridge(FakeBridge):
    """FakeBridge que lanza excepciones configuradas por prompt/archivo."""

    def __init__(self, history_errors=None, output_errors=None):
        super().__init__()
        self.history_errors = dict(history_errors or {})
        self.output_errors = dict(output_errors or {})

    async def get_history(self, prompt_id):
        error = self.history_errors.get(prompt_id)
        if error is not None:
            raise error
        return await super().get_history(prompt_id)

    async def get_output(self, filename, subfolder="", folder_type="temp"):
        error = self.output_errors.get(filename)
        if error is not None:
            raise error
        return await super().get_output(filename, subfolder, folder_type)


async def _create_generation(
    session, shot_id: int, status: str, prompt_id: str | None = None
) -> Generation:
    """Crea una generación vía repo y fija su estado (el default es 'queued').

    prompt_id opcional: en producción dispatch siempre lo persiste (la fila
    nace tras el submit); los tests de historial necesitan uno real."""
    repo = GenerationRepository(session)
    generation = await repo.create(
        shot_id,
        await repo.next_attempt_number(shot_id),
        "prompt de prueba",
        {"prompt": {"P": {"inputs": {"text": "prompt de prueba"}}}},
        {"seed": 1},
        prompt_id=prompt_id,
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


# ---------- W-04: ciclo de procesamiento ----------


def test_process_pending_claims_and_polls_queued(fresh):
    """W-04: una 'queued' se reclama (CAS) y se pollea; sin history sigue
    'rendering' (pendiente en ComfyUI)."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            gen = await _create_generation(
                session, shot_id, "queued", prompt_id="11111111-2222-3333-4444-555555555555"
            )
            await session.commit()
            gen_id, prompt_id = gen.id, gen.prompt_id
        bridge = FakeBridge()
        bridge.history_results[prompt_id] = None  # ComfyUI aún renderizando
        async with make_session_maker(fresh)() as session:
            counts = await process_pending(session, bridge, poll_abandon_seconds=3600)
            assert counts == {
                "candidates": 1,
                "claimed": 1,
                "polled": 1,
                "abandoned": 0,
                "skipped": 0,
                "errors": 0,
            }
        async with make_session_maker(fresh)() as session:
            gen_db = await GenerationRepository(session).get(gen_id)
            assert gen_db.status == "rendering"

    run(body())


def test_process_pending_completes_rendering_with_history(fresh):
    """W-04: una 'rendering' con history completo se re-pollea (sin claim)
    y cierra 'done' con outputs descargados."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            gen = await _create_generation(
                session, shot_id, "rendering", prompt_id="22222222-3333-4444-5555-666666666666"
            )
            await session.commit()
            gen_id, prompt_id = gen.id, gen.prompt_id
        bridge = FakeBridge()
        bridge.history_results[prompt_id] = {
            "status": {"status_str": "success", "completed": True},
            "outputs": {
                "87": {
                    "images": [
                        {"filename": "out.png", "subfolder": "", "type": "temp"}
                    ]
                }
            },
        }
        async with make_session_maker(fresh)() as session:
            counts = await process_pending(session, bridge, poll_abandon_seconds=3600)
            assert counts == {
                "candidates": 1,
                "claimed": 0,
                "polled": 1,
                "abandoned": 0,
                "skipped": 0,
                "errors": 0,
            }
        async with make_session_maker(fresh)() as session:
            gen_db = await GenerationRepository(session).get(gen_id)
            assert gen_db.status == "done"
            assert gen_db.outputs is not None

    run(body())


def test_process_pending_abandons_stale(fresh):
    """W-04: una candidata más vieja que el umbral se abandona sin poll."""
    async def body():
        from datetime import datetime, timedelta, timezone

        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            gen = await _create_generation(session, shot_id, "rendering")
            gen.created_at = datetime.now(timezone.utc) - timedelta(seconds=3601)
            await session.commit()
            gen_id = gen.id
        bridge = FakeBridge()  # history vacío: nada que poll
        async with make_session_maker(fresh)() as session:
            counts = await process_pending(session, bridge, poll_abandon_seconds=3600)
            assert counts == {
                "candidates": 1,
                "claimed": 0,
                "polled": 0,
                "abandoned": 1,
                "skipped": 0,
                "errors": 0,
            }
        async with make_session_maker(fresh)() as session:
            gen_db = await GenerationRepository(session).get(gen_id)
            assert gen_db.status == "failed"
            assert "3600s" in gen_db.error_detail

    run(body())


def test_process_pending_mixed_tick(fresh):
    """W-04: un tick con las tres rutas a la vez (abandono de stale,
    claim+poll de queued, re-poll de rendering) y contadores exactos."""
    async def body():
        from datetime import datetime, timedelta, timezone

        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            stale = await _create_generation(session, shot_id, "rendering")
            stale.created_at = datetime.now(timezone.utc) - timedelta(seconds=7200)
            queued = await _create_generation(
                session, shot_id, "queued", prompt_id="33333333-4444-5555-6666-777777777777"
            )
            rendering = await _create_generation(
                session, shot_id, "rendering", prompt_id="44444444-5555-6666-7777-888888888888"
            )
            await session.commit()
            stale_id, queued_id, rendering_id = stale.id, queued.id, rendering.id
        bridge = FakeBridge()  # sin entradas: tanto queued como rendering siguen pendientes
        async with make_session_maker(fresh)() as session:
            counts = await process_pending(session, bridge, poll_abandon_seconds=3600)
            assert counts == {
                "candidates": 3,
                "claimed": 1,
                "polled": 2,
                "abandoned": 1,
                "skipped": 0,
                "errors": 0,
            }
        async with make_session_maker(fresh)() as session:
            statuses = {
                g.id: g.status for g in (await session.scalars(select(Generation))).all()
            }
            assert statuses[stale_id] == "failed"
            assert statuses[queued_id] == "rendering"  # claim + poll pendiente
            assert statuses[rendering_id] == "rendering"  # re-poll sin history

    run(body())


# ---------- W-05: resiliencia y gestión de errores ----------


@pytest.mark.parametrize(
    "error",
    [
        ComfyUIConnectionError("ComfyUI no responde"),
        ComfyUITimeoutError("timeout consultando el historial"),
        ComfyUIResponseError("ComfyUI devolvió status 502"),
    ],
    ids=["connection", "timeout", "response"],
)
def test_process_pending_isolates_transient_history_error(fresh, caplog, error):
    """W-05: error transitorio de get_history -> se registra y contabiliza,
    no aborta el tick y la generación sigue 'rendering' (no 'failed')."""
    caplog.set_level(logging.WARNING, logger="app.ops")

    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            gen = await _create_generation(
                session, shot_id, "rendering", prompt_id="55555555-6666-7777-8888-999999999999"
            )
            await session.commit()
            gen_id, prompt_id = gen.id, gen.prompt_id
        bridge = FlakyBridge(history_errors={prompt_id: error})
        async with make_session_maker(fresh)() as session:
            counts = await process_pending(session, bridge, poll_abandon_seconds=3600)
            assert counts == {
                "candidates": 1,
                "claimed": 0,
                "polled": 0,
                "abandoned": 0,
                "skipped": 0,
                "errors": 1,
            }
        async with make_session_maker(fresh)() as session:
            gen_db = await GenerationRepository(session).get(gen_id)
            assert gen_db.status == "rendering"
        return gen_id

    gen_id = run(body())
    records = [r for r in caplog.records if r.getMessage() == "worker.poll_error"]
    assert len(records) == 1
    record = records[0]
    assert record.levelname == "WARNING"
    assert record.generation_id == gen_id
    assert record.error == type(error).__name__
    assert record.error_msg == str(error)[:200]


def test_process_pending_claimed_queued_error_then_recovers_next_tick(fresh):
    """W-05: queued reclamada + error transitorio -> rendering; el siguiente
    tick la re-pollea sin reclamar y la completa."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            gen = await _create_generation(
                session, shot_id, "queued", prompt_id="66666666-7777-8888-9999-aaaaaaaaaaaa"
            )
            await session.commit()
            gen_id, prompt_id = gen.id, gen.prompt_id
        bridge = FlakyBridge(history_errors={prompt_id: ComfyUITimeoutError("timeout")})
        async with make_session_maker(fresh)() as session:
            first = await process_pending(session, bridge, poll_abandon_seconds=3600)
            assert first == {
                "candidates": 1,
                "claimed": 1,
                "polled": 0,
                "abandoned": 0,
                "skipped": 0,
                "errors": 1,
            }
        async with make_session_maker(fresh)() as session:
            gen_db = await GenerationRepository(session).get(gen_id)
            assert gen_db.status == "rendering"
        bridge.history_errors.clear()
        bridge.history_results[prompt_id] = {"completed": True}
        async with make_session_maker(fresh)() as session:
            second = await process_pending(session, bridge, poll_abandon_seconds=3600)
            assert second == {
                "candidates": 1,
                "claimed": 0,
                "polled": 1,
                "abandoned": 0,
                "skipped": 0,
                "errors": 0,
            }
        async with make_session_maker(fresh)() as session:
            gen_db = await GenerationRepository(session).get(gen_id)
            assert gen_db.status == "done"
            assert gen_db.outputs is not None

    run(body())


def test_process_pending_continues_after_transient_error(fresh):
    """W-05: dos candidatas en el tick; la primera falla por error transitorio
    y la segunda se reclama y procesa igualmente."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            failing = await _create_generation(
                session, shot_id, "rendering", prompt_id="77777777-8888-9999-aaaa-bbbbbbbbbbbb"
            )
            healthy = await _create_generation(
                session, shot_id, "queued", prompt_id="88888888-9999-aaaa-bbbb-cccccccccccc"
            )
            await session.commit()
            failing_id, healthy_id = failing.id, healthy.id
            failing_prompt, healthy_prompt = failing.prompt_id, healthy.prompt_id
        bridge = FlakyBridge(
            history_errors={failing_prompt: ComfyUIConnectionError("ComfyUI caído")}
        )
        bridge.history_results[healthy_prompt] = {"completed": True}
        async with make_session_maker(fresh)() as session:
            counts = await process_pending(session, bridge, poll_abandon_seconds=3600)
            assert counts == {
                "candidates": 2,
                "claimed": 1,
                "polled": 1,
                "abandoned": 0,
                "skipped": 0,
                "errors": 1,
            }
        async with make_session_maker(fresh)() as session:
            repo = GenerationRepository(session)
            assert (await repo.get(failing_id)).status == "rendering"
            assert (await repo.get(healthy_id)).status == "done"

    run(body())


def test_process_pending_isolates_transient_output_error(fresh):
    """W-05: error transitorio durante get_output() -> se contabiliza y la
    generación permanece 'rendering' (el commit previo del poll ya persistió)."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            gen = await _create_generation(
                session, shot_id, "rendering", prompt_id="99999999-aaaa-bbbb-cccc-dddddddddddd"
            )
            await session.commit()
            gen_id, prompt_id = gen.id, gen.prompt_id
        bridge = FlakyBridge(
            output_errors={
                f"{prompt_id[:8]}.png": ComfyUIConnectionError("descarga interrumpida")
            }
        )
        bridge.history_results[prompt_id] = {"completed": True}
        async with make_session_maker(fresh)() as session:
            counts = await process_pending(session, bridge, poll_abandon_seconds=3600)
            assert counts == {
                "candidates": 1,
                "claimed": 0,
                "polled": 0,
                "abandoned": 0,
                "skipped": 0,
                "errors": 1,
            }
        async with make_session_maker(fresh)() as session:
            gen_db = await GenerationRepository(session).get(gen_id)
            assert gen_db.status == "rendering"

    run(body())


def test_process_pending_propagates_postgres_error_on_listing(fresh, monkeypatch):
    """W-05: un error de PostgreSQL en el listado se propaga fuera del tick."""

    async def failing_list(self):
        raise OperationalError("SELECT ...", {}, Exception("db down"))

    monkeypatch.setattr(GenerationRepository, "list_poll_candidates", failing_list)

    async def body():
        async with make_session_maker(fresh)() as session:
            with pytest.raises(OperationalError):
                await process_pending(session, FakeBridge(), poll_abandon_seconds=3600)

    run(body())


def test_process_pending_propagates_postgres_error_during_poll(fresh, monkeypatch):
    """W-05: un error de PostgreSQL durante el polling no se confunde con un
    error transitorio de ComfyUI y se propaga fuera del tick."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            await _create_generation(
                session, shot_id, "rendering", prompt_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
            )
            await session.commit()

        async def failing_poll(self, generation_id):
            raise OperationalError("UPDATE ...", {}, Exception("db down"))

        monkeypatch.setattr(GenerationService, "poll_generation", failing_poll)
        async with make_session_maker(fresh)() as session:
            with pytest.raises(OperationalError):
                await process_pending(session, FakeBridge(), poll_abandon_seconds=3600)

    run(body())


@pytest.mark.parametrize(
    "error",
    [
        ComfyUIWorkflowError("workflow inválido"),
        RuntimeError("error de programación"),
    ],
    ids=["workflow", "runtime"],
)
def test_process_pending_propagates_non_transient_errors(fresh, error):
    """W-05: ComfyUIWorkflowError y errores no previstos no se capturan."""
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            gen = await _create_generation(
                session, shot_id, "rendering", prompt_id="bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
            )
            await session.commit()
            prompt_id = gen.prompt_id
        bridge = FlakyBridge(history_errors={prompt_id: error})
        async with make_session_maker(fresh)() as session:
            with pytest.raises(type(error)):
                await process_pending(session, bridge, poll_abandon_seconds=3600)

    run(body())


def test_engine_enables_pool_pre_ping():
    """W-05: el engine async de la app configura pool_pre_ping=True."""
    from app.db import connection

    assert connection.async_engine.pool._pre_ping is True
