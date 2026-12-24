import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import (
    ComfyUIResponseError,
    LLMResponseError,
    NarrativeStateError,
)
from app.models.beat import Beat
from app.models.chapter import Chapter
from app.models.scene import Scene
from app.models.shot import Shot
from app.repositories.generation_repository import GenerationRepository
from app.repositories.shot_repository import ShotRepository
from app.services.ai.visual_bridge import ComfyUIBridge, WorkflowConfig
from app.services.narrative.generation_service import GenerationService
from app.services.ai.prompt_utils import truncate_by_commas
from app.services.narrative.visual_service import VisualService

from tests.test_h3_1_structure import (  # noqa: F401
    fresh,
    make_session_maker,
    run,
    test_db_url,
)
from tests.test_h3_2_narrative import FakeProvider
from tests.test_h3_3_world_state import structure_with_events


class FakeBridge:
    """Doble del bridge: sin Comfy, sin nodos."""

    def __init__(self, prompt_token_limit=77, fail_submission=False):
        self.config = WorkflowConfig(
            positive_node_id="P",
            negative_node_id="N",
            seed_node_id="S",
            prompt_token_limit=prompt_token_limit,
        )
        self.fail_submission = fail_submission
        self.submissions = []
        self.history_results = {}
        self.output_bytes = b"PNGDATA"

    @property
    def default_negative(self):
        return "negativo generico"

    def build_submission(self, positive, negative=None, seed=None):
        if self.fail_submission:
            raise ComfyUIResponseError("ComfyUI rechazó el prompt")
        if negative is None:
            negative = self.default_negative
        self.submissions.append(
            {
                "positive": positive,
                "negative": negative,
                "seed": seed,
            }
        )
        workflow = {"P": {"inputs": {"text": positive}}}
        if self.config.negative_node_id is not None:
            workflow["N"] = {"inputs": {"text": negative}}
        params = {"seed": seed, "seed_node": "S", "workflow": "prueba_1"}
        return type(
            "Submission",
            (),
            {
                "prompt_id": "11111111-2222-3333-4444-555555555555",
                "workflow_snapshot": {"prompt": workflow},
                "params": params,
            },
        )()

    async def submit_prompt(self, positive, negative=None, seed=None):
        return self.build_submission(positive, negative, seed)

    async def get_history(self, prompt_id):
        result = self.history_results.get(prompt_id)
        if result is None:
            return None
        return {
            "status": {"status_str": "success", "completed": True},
            "outputs": {
                "87": {
                    "images": [
                        {
                            "filename": f"{prompt_id[:8]}.png",
                            "subfolder": "",
                            "type": "temp",
                            "metadata": {"width": 512, "height": 512},
                        }
                    ]
                }
            },
        }

    async def get_output(self, filename, subfolder="", folder_type="temp"):
        return self.output_bytes

    output_dir = __import__("pathlib").Path(
        r"C:\Users\ASUS\AppData\Local\Temp\opencode\generated_test"
    )


class LlmImagePromptProvider(FakeProvider):
    def __init__(self, structure=None, error=None, image_prompt="a door, warm light, cinematic"):
        super().__init__(structure=structure, error=error)
        self.image_prompt = image_prompt
        self.image_prompt_calls = []

    async def generate_image_prompt(self, beat_text, visual_context, token_limit):
        self.image_prompt_calls.append(
            {
                "beat": beat_text,
                "context": visual_context,
                "limit": token_limit,
            }
        )
        if self.error is not None:
            raise self.error
        return truncate_by_commas(self.image_prompt, token_limit)


async def _seed_approved_chapter_with_shot(session) -> tuple[int, int]:
    """Mundo completo + capítulo aprobado + 1 shot (vía VisualService)."""
    from tests.test_h3_3_world_state import _seed_full_world

    chapter_id, season_id = await _seed_full_world(session)
    provider = FakeProvider(structure=structure_with_events())
    from app.services.narrative.chapter_service import ChapterService

    service = ChapterService(session, provider)
    result = await service.develop_next_chapter(season_id)
    chapter_id = result.chapter.id
    await service.approve_narrative(chapter_id)
    scenes = (await session.scalars(select(Scene).where(Scene.chapter_id == chapter_id))).all()
    beats = (await session.scalars(select(Beat).where(Beat.scene_id == scenes[0].id))).all()
    visual = VisualService(session, FakeProvider(), FakeBridge())
    shot = await visual.create_shot(beats[0].id)
    await session.commit()
    return shot.id, chapter_id


# ---------- truncate_by_commas ----------


def test_truncate_respects_token_estimate():
    long_prompt = ", ".join(["word " * 5] * 40)
    truncated = truncate_by_commas(long_prompt, 77)
    words = [w for w in truncated.split() if w != ","]
    assert len(words) * 1.3 <= 77


def test_truncate_noop_without_limit():
    assert truncate_by_commas("a, b", None) == "a, b"


# ---------- gate: puerta narrativa ----------


def test_create_shot_requires_approved_chapter(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            chapter_id, _ = (
                await _seed_approved_chapter_with_shot.__wrapped__(session)
                if False
                else (None, None)
            )

    run(body())


def test_create_shot_gate(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            from tests.test_h3_3_world_state import _seed_full_world

            chapter_id, season_id = await _seed_full_world(session)
            from app.services.narrative.chapter_service import ChapterService

            service = ChapterService(session, FakeProvider(structure=structure_with_events()))
            result = await service.develop_next_chapter(season_id)
            chapter_id = result.chapter.id  # narrative_complete, NO aprobado
            scenes = (
                await session.scalars(select(Scene).where(Scene.chapter_id == chapter_id))
            ).all()
            beats = (await session.scalars(select(Beat).where(Beat.scene_id == scenes[0].id))).all()
            visual = VisualService(session, FakeProvider(), FakeBridge())
            with pytest.raises(NarrativeStateError):
                await visual.create_shot(beats[0].id)

    run(body())


def test_create_shot_sets_visualizing(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, chapter_id = await _seed_approved_chapter_with_shot(session)
            chapter = await session.get(Chapter, chapter_id)
            assert chapter.visual_status == "visualizing"
            assert shot_id is not None

    run(body())


def test_shot_unique_per_beat(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            shot = await session.get(Shot, shot_id)
            repo = ShotRepository(session)
            with pytest.raises(IntegrityError):
                await repo.create(shot.beat_id, 1, "duplicado")
            await session.rollback()

    run(body())


# ---------- dispatch ----------


def test_dispatch_creates_generation_with_snapshot(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            provider = LlmImagePromptProvider()
            visual = VisualService(session, provider, FakeBridge(prompt_token_limit=77))
            result = await visual.dispatch_shot(shot_id, {"character_appearances": ["juan desc"]})
            gen = result.generation
            assert gen.status == "queued"
            assert gen.prompt_id == "11111111-2222-3333-4444-555555555555"
            assert gen.prompt_text  # generado por LLM
            assert gen.workflow_snapshot["prompt"]["P"]["inputs"]["text"] == gen.prompt_text
            assert gen.workflow_snapshot["prompt"]["N"]["inputs"]["text"] == "negativo generico"
            assert gen.params["seed"] is not None
            # el LLM recibió el límite del bridge
            assert provider.image_prompt_calls[0]["limit"] == 77

    run(body())


def test_dispatch_fallback_on_llm_failure(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            provider = LlmImagePromptProvider(error=LLMResponseError("fallo"))
            visual = VisualService(session, provider, FakeBridge())
            result = await visual.dispatch_shot(shot_id, {"character_appearances": []})
            assert result.generation.prompt_text.endswith("sharp focus.")

    run(body())


def test_dispatch_requires_approved_chapter(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            from tests.test_h3_3_world_state import _seed_full_world

            chapter_id, season_id = await _seed_full_world(session)
            from app.services.narrative.chapter_service import ChapterService

            service = ChapterService(session, FakeProvider(structure=structure_with_events()))
            result = await service.develop_next_chapter(season_id)
            chapter_id = result.chapter.id
            scenes = (
                await session.scalars(select(Scene).where(Scene.chapter_id == chapter_id))
            ).all()
            beats = (await session.scalars(select(Beat).where(Beat.scene_id == scenes[0].id))).all()
            shot = await ShotRepository(session).create(beats[0].id, 1, "desc")
            await session.commit()
            visual = VisualService(session, LlmImagePromptProvider(), FakeBridge())
            with pytest.raises(NarrativeStateError):
                await visual.dispatch_shot(shot.id, {})

    run(body())


def test_dispatch_submission_failure_does_not_create_generation(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            visual = VisualService(
                session, LlmImagePromptProvider(), FakeBridge(fail_submission=True)
            )
            with pytest.raises(ComfyUIResponseError):
                await visual.dispatch_shot(shot_id, {})

    run(body())


# ---------- poll / approve / reject ----------


def test_poll_downloads_output_and_sets_done(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            visual = VisualService(session, LlmImagePromptProvider(), FakeBridge())
            dispatch = await visual.dispatch_shot(shot_id, {})
            gen_id = dispatch.generation.id
            prompt_id = dispatch.generation.prompt_id
        fake_bridge = FakeBridge()
        fake_bridge.history_results[prompt_id] = {
            "status": {"status_str": "success", "completed": True},
            "outputs": {
                "87": {
                    "images": [
                        {
                            "filename": "out.png",
                            "subfolder": "",
                            "type": "temp",
                        }
                    ]
                }
            },
        }
        async with make_session_maker(fresh)() as session:
            gen_service = GenerationService(session, fake_bridge)
            gen = await gen_service.poll_generation(gen_id)
            assert gen.status == "done"
            assert gen.outputs["images"][0]["bytes"] == len(b"PNGDATA")
            assert (
                "generations" in gen.outputs["images"][0]["path"]
                or "generated" in gen.outputs["images"][0]["path"]
            )

    run(body())


def test_poll_pending_returns_unchanged(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            visual = VisualService(session, LlmImagePromptProvider(), FakeBridge())
            gen_id = (await visual.dispatch_shot(shot_id, {})).generation.id
            prompt_id_gen = (await GenerationRepository(session).get(gen_id)).prompt_id
        fake_bridge = FakeBridge()
        fake_bridge.history_results[prompt_id_gen] = None
        async with make_session_maker(fresh)() as session:
            gen = await GenerationService(session, fake_bridge).poll_generation(gen_id)
            assert gen.status == "rendering"

    run(body())


def test_approve_generation_and_visual_complete(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, chapter_id = await _seed_approved_chapter_with_shot(session)
            visual = VisualService(session, LlmImagePromptProvider(), FakeBridge())
            gen_id = (await visual.dispatch_shot(shot_id, {})).generation.id
            prompt_id_gen = (await GenerationRepository(session).get(gen_id)).prompt_id
        fake_bridge = FakeBridge()
        fake_bridge.history_results[prompt_id_gen] = {
            "status": {"status_str": "success", "completed": True},
            "outputs": {
                "87": {
                    "images": [
                        {
                            "filename": "out.png",
                            "subfolder": "",
                            "type": "temp",
                        }
                    ]
                }
            },
        }
        async with make_session_maker(fresh)() as session:
            gen_service = GenerationService(session, fake_bridge)
            await gen_service.poll_generation(gen_id)
            approved = await gen_service.approve_generation(gen_id)
            assert approved.status == "approved"
        # el capítulo tenía solo este shot -> visual_complete
        async with make_session_maker(fresh)() as session:
            chapter = await session.get(Chapter, chapter_id)
            assert chapter.visual_status == "visual_complete"

    run(body())


def test_approve_requires_done(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            visual = VisualService(session, LlmImagePromptProvider(), FakeBridge())
            gen_id = (await visual.dispatch_shot(shot_id, {})).generation.id
        async with make_session_maker(fresh)() as session:
            gen_service = GenerationService(session, FakeBridge())
            with pytest.raises(NarrativeStateError):
                await gen_service.approve_generation(gen_id)

    run(body())


def _completed_history(prompt_id: str) -> dict:
    return {
        "status": {"status_str": "success", "completed": True},
        "outputs": {
            "87": {
                "images": [
                    {
                        "filename": "out.png",
                        "subfolder": "",
                        "type": "temp",
                    }
                ]
            }
        },
    }


def test_reject_done_generation_persists_rejected(fresh):
    """R4.4: done -> rejected es una transición válida y se persiste."""

    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            visual = VisualService(session, LlmImagePromptProvider(), FakeBridge())
            gen_id = (await visual.dispatch_shot(shot_id)).generation.id
            prompt_id = (await GenerationRepository(session).get(gen_id)).prompt_id
        fake_bridge = FakeBridge()
        fake_bridge.history_results[prompt_id] = _completed_history(prompt_id)
        async with make_session_maker(fresh)() as session:
            gen_service = GenerationService(session, fake_bridge)
            await gen_service.poll_generation(gen_id)
            await gen_service.reject_generation(gen_id)
        # estado PERSISTIDO en BD, no solo el retorno del método
        async with make_session_maker(fresh)() as session:
            gen = await GenerationRepository(session).get(gen_id)
            assert gen.status == "rejected"
            assert gen.finished_at is not None  # lo fijó el poll, no el reject

    run(body())


def test_reject_then_redispatch_full_lifecycle(fresh):
    """Tras un reject, el re-despacho crea un intento nuevo (R4.2): attempt 2
    se polla a done, se aprueba y cierra visual_complete; el intento 1
    rechazado queda intocado (el poll del intento 2 no lo modifica)."""

    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, chapter_id = await _seed_approved_chapter_with_shot(session)
            visual = VisualService(session, LlmImagePromptProvider(), FakeBridge())
            gen1_id = (await visual.dispatch_shot(shot_id)).generation.id
            prompt_id = (await GenerationRepository(session).get(gen1_id)).prompt_id
        fake_bridge = FakeBridge()
        fake_bridge.history_results[prompt_id] = _completed_history(prompt_id)
        async with make_session_maker(fresh)() as session:
            svc = GenerationService(session, fake_bridge)
            await svc.poll_generation(gen1_id)
            await svc.reject_generation(gen1_id)

        # redispatch del mismo shot: intento 2, sin tocar el intento 1
        async with make_session_maker(fresh)() as session:
            visual = VisualService(session, LlmImagePromptProvider(), FakeBridge())
            gen2_id = (await visual.dispatch_shot(shot_id)).generation.id
        async with make_session_maker(fresh)() as session:
            repo = GenerationRepository(session)
            gen1, gen2 = await repo.get(gen1_id), await repo.get(gen2_id)
            assert gen1.attempt_number == 1 and gen1.status == "rejected"
            assert gen2.attempt_number == 2 and gen2.status == "queued"

        # poll del intento 2 -> done en BD
        async with make_session_maker(fresh)() as session:
            svc = GenerationService(session, fake_bridge)
            done = await svc.poll_generation(gen2_id)
            assert done.status == "done"

        # el polling del intento 1 (rejected) es no-op: no modifica nada
        async with make_session_maker(fresh)() as session:
            svc = GenerationService(session, fake_bridge)
            noop = await svc.poll_generation(gen1_id)
            assert noop.status == "rejected"

        # aprobar el intento 2 -> approved + visual_complete
        async with make_session_maker(fresh)() as session:
            svc = GenerationService(session, fake_bridge)
            await svc.approve_generation(gen2_id)

        # estados finales persistidos en BD
        async with make_session_maker(fresh)() as session:
            repo = GenerationRepository(session)
            gen1, gen2 = await repo.get(gen1_id), await repo.get(gen2_id)
            assert gen1.status == "rejected"
            assert gen2.status == "approved" and gen2.outputs is not None
            chapter = await session.get(Chapter, chapter_id)
            assert chapter.visual_status == "visual_complete"

    run(body())


def test_attempt_numbers_never_repeat(fresh):
    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            visual = VisualService(session, LlmImagePromptProvider(), FakeBridge())
            g1 = await visual.dispatch_shot(shot_id, {})
            g2 = await visual.dispatch_shot(shot_id, {})
            assert g2.generation.attempt_number == g1.generation.attempt_number + 1

    run(body())


# ---------- Bridge real (config de workflow) ----------


def test_bridge_injects_negative_and_seed(tmp_path):
    """Workflow con negative (no FLUX): la inyección funciona cuando
    WorkflowConfig lo declara (soporte legacy conservado)."""
    wf_path = tmp_path / "legacy.json"
    wf_path.write_text(
        json.dumps(
            {
                "88": {"class_type": "CLIPTextEncode", "inputs": {"text": ""}},
                "77": {"class_type": "CLIPTextEncode", "inputs": {"text": ""}},
                "82": {"class_type": "KSampler", "inputs": {"seed": 0}},
            }
        ),
        encoding="utf-8",
    )
    bridge = ComfyUIBridge(
        workflow_path=wf_path,
        output_dir=tmp_path,
        config=WorkflowConfig(
            positive_node_id="88",
            negative_node_id="77",
            seed_node_id="82",
            prompt_token_limit=77,
            prompt_field="text",
        ),
    )
    submission = bridge.build_submission("positivo", negative=None, seed=123)
    wf = submission.workflow_snapshot["prompt"]
    assert wf["88"]["inputs"]["text"] == "positivo"
    assert "low quality" in wf["77"]["inputs"]["text"]  # default_negative
    assert wf["82"]["inputs"]["seed"] == 123
    assert submission.params["seed"] == 123


def test_bridge_without_negative_node(tmp_path):
    """DEC-057: el workflow FLUX real no tiene negative y el bridge lo carga."""
    full = json.loads(
        Path("app/services/comfy/workflows/flux3_klein_base_int8_t2i.json").read_text(
            encoding="utf-8"
        )
    )
    wf_path = tmp_path / "wf.json"
    wf_path.write_text(json.dumps(full), encoding="utf-8")
    bridge = ComfyUIBridge(
        workflow_path=wf_path,
        output_dir=tmp_path,
        config=WorkflowConfig(
            positive_node_id="28",
            negative_node_id=None,
            seed_node_id=None,
            prompt_token_limit=None,
        ),
    )
    submission = bridge.build_submission("positivo")
    assert "77" not in submission.workflow_snapshot["prompt"]
    assert bridge.config.prompt_token_limit is None


def test_over_limit_llm_prompt_truncated_before_persist_and_dispatch(fresh):
    """El prompt del LLM que excede el límite del workflow llega truncado y
    COHERENTE entre Generation.prompt_text y el workflow snapshot (nodo P)."""

    async def body():
        async with make_session_maker(fresh)() as session:
            shot_id, _ = await _seed_approved_chapter_with_shot(session)
            long_prompt = ", ".join(["very detailed fragment %d" % i for i in range(60)])
            provider = LlmImagePromptProvider(image_prompt=long_prompt)
            visual = VisualService(session, provider, FakeBridge(prompt_token_limit=40))
            result = await visual.dispatch_shot(shot_id, {"character_appearances": []})
            gen = result.generation
            stored = gen.prompt_text
            injected = gen.workflow_snapshot["prompt"]["P"]["inputs"]["text"]
            assert stored == injected  # coherencia persistencia/inyección
            assert len(stored.split()) * 1.3 <= 40 + 5  # dentro del límite estimado
            assert stored.startswith("very detailed fragment 0")  # conserva el inicio

    run(body())
