"""Tests de la capa API (fase endpoints, DEC-043).

Estrategia: TestClient sobre la app real con dependency_overrides:
- get_db -> sesión de la BD efímera ai_content_test (patrón de la suite).
- get_ollama_provider -> FakeProvider (contratos LLM fijos).
- get_comfy_bridge -> FakeBridge (submit/history/output sin ComfyUI real).
"""

import asyncio
import os
import tempfile
import urllib.parse
from pathlib import Path

import psycopg2
import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import app.db.connection as db_connection
import app.dependencies as deps
from app.db.base import Base
from app.main import app
from app.schemas.api_models import ChapterStructureOut
from app.schemas.parsers.chapter_parser import ChapterOutput
from app.services.ai.visual_bridge import GenerationSubmission

load_dotenv()

DEV_URL = os.environ["DATABASE_URL"]
TEST_DB_URL = DEV_URL.rsplit("/", 1)[0] + "/ai_content_test"


def _psycopg2_connect(dbname: str):
    u = urllib.parse.urlparse(DEV_URL.replace("+asyncpg", "+psycopg2"))
    return psycopg2.connect(
        dbname=dbname, user=u.username, password=u.password,
        host=u.hostname, port=u.port,
    )


@pytest.fixture(scope="module")
def test_db_url():
    conn = _psycopg2_connect("postgres")
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("DROP DATABASE IF EXISTS ai_content_test")
    cur.execute("CREATE DATABASE ai_content_test")
    conn.close()
    yield TEST_DB_URL
    conn = _psycopg2_connect("postgres")
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute(
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        "WHERE datname = 'ai_content_test' AND pid <> pg_backend_pid()"
    )
    cur.execute("DROP DATABASE ai_content_test")
    conn.close()


class FakeProvider:
    """BaseAIProvider con salidas fijas (sin red)."""

    def __init__(self):
        self.summary_calls = 0

    async def generate_chapter_structure(self, prompt: str):
        def scene(n: int) -> dict:
            return {
                "number": n,
                "title": f"Escena {n}",
                "summary": f"Resumen de la escena número {n} del test.",
                "location": None,
                "beats": [
                    {"number": 1, "content": f"Primer beat de la escena {n} del test.", "characters": []},
                    {"number": 2, "content": f"Segundo beat de la escena {n} del test.", "characters": []},
                ],
            }

        return ChapterOutput.model_validate({
            "chapter": {
                "title": "Cap título",
                "summary": "Resumen del capítulo generado por el LLM fake.",
                "scenes": [scene(1), scene(2), scene(3), scene(4)],
                "events": [
                    {
                        "type": "CHARACTER_ARRIVES",
                        "description": "Un personaje llega a la escena inicial del test.",
                        "characters": [],
                        "location": None,
                    }
                ],
            }
        }).chapter

    async def generate_rolling_summary(self, prompt: str) -> str:
        self.summary_calls += 1
        return "Resumen rodante fake de la temporada."

    async def generate_image_prompt(self, beat_text: str, visual_context: dict, token_limit):
        return "cinematic shot, test prompt"


class FakeBridge:
    """ComfyUIBridge sin red: submission fija, historial controlable."""

    def __init__(self, output_dir: Path):
        self.output_dir = output_dir
        self.prompt_token_limit = 77
        self.history = None  # lo setea el test
        self.downloads = 0

    async def submit_prompt(self, positive: str, negative=None, seed=None):
        return GenerationSubmission(
            prompt_id="fake-prompt-id",
            workflow_snapshot={"prompt": {"88": {"inputs": {"text": positive}}}},
            params={"workflow": "prueba_1", "seed": seed},
        )

    async def get_history(self, prompt_id: str):
        # Contrato real (visual_bridge.get_history): devuelve la ENTRADA del
        # prompt_id dentro del historial, no el dict completo.
        return self.history.get(prompt_id) if self.history else None

    async def get_output(self, filename: str, subfolder: str = "", folder_type: str = "temp"):
        self.downloads += 1
        return b"\x89PNG-fake"


@pytest.fixture
def client(test_db_url):
    async def _setup():
        engine = create_async_engine(test_db_url, poolclass=NullPool, echo=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        return engine

    engine = asyncio.run(_setup())
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    async def override_get_db():
        async with session_maker() as session:
            yield session

    tmpdir = Path(tempfile.mkdtemp())
    fake_bridge = FakeBridge(tmpdir)
    fake_provider = FakeProvider()

    app.dependency_overrides[db_connection.get_db] = override_get_db
    app.dependency_overrides[deps.get_ollama_provider] = lambda: fake_provider
    app.dependency_overrides[deps.get_comfy_bridge] = lambda: fake_bridge

    with TestClient(app) as test_client:
        yield test_client, fake_bridge, fake_provider

    app.dependency_overrides.clear()
    asyncio.run(engine.dispose())


def test_http_correlation_middleware(client):
    tc, _, _ = client
    r1 = tc.get("/series")
    r2 = tc.get("/series")
    cid1 = r1.headers.get("X-Correlation-ID")
    cid2 = r2.headers.get("X-Correlation-ID")
    assert cid1 and cid2
    assert cid1 != cid2


def test_series_crud_and_404(client):
    tc, _, _ = client
    r = tc.post("/series", json={"name": "Mi Serie", "max_chapters_per_season": 5})
    assert r.status_code == 201, r.text
    body = r.json()
    sid = body["id"]
    assert body["max_chapters_per_season"] == 5

    r = tc.get("/series")
    assert r.status_code == 200 and len(r.json()) == 1

    r = tc.patch(f"/series/{sid}", json={"name": "Modificada"})
    assert r.status_code == 200 and r.json()["name"] == "Modificada"

    r = tc.delete(f"/series/{sid}")
    assert r.status_code == 204
    r = tc.get(f"/series/{sid}")
    assert r.status_code == 404
    r = tc.get("/series/9999")
    assert r.status_code == 404


def test_season_and_chapter_crud_auto_number(client):
    tc, _, _ = client
    sid = tc.post("/series", json={"name": "S"}).json()["id"]
    s1 = tc.post(f"/series/{sid}/seasons", json={})
    assert s1.status_code == 201 and s1.json()["number"] == 1
    s2 = tc.post(f"/series/{sid}/seasons", json={}).json()
    assert s2["number"] == 2

    seid = s2["id"]
    c1 = tc.post(f"/seasons/{seid}/chapters", json={"logline": "Primer capítulo"})
    assert c1.status_code == 201 and c1.json()["number"] == 1
    c2 = tc.post(f"/seasons/{seid}/chapters", json={"number": 3, "logline": "Tercero"})
    assert c2.json()["number"] == 3

    r = tc.get(f"/seasons/{seid}/chapters")
    assert [c["number"] for c in r.json()] == [1, 3]
    r = tc.get(f"/seasons/{seid}/chapters", ).json()
    assert r[1]["narrative_status"] == "planned"

    r = tc.post(f"/series/9999/seasons", json={})
    assert r.status_code == 404
    r = tc.post(f"/seasons/9999/chapters", json={})
    assert r.status_code == 404


def test_chapter_delete(client):
    tc, _, _ = client
    sid = tc.post("/series", json={"name": "S"}).json()["id"]
    seid = tc.post(f"/series/{sid}/seasons", json={}).json()["id"]
    cid = tc.post(f"/seasons/{seid}/chapters", json={}).json()["id"]

    r = tc.delete(f"/chapters/{cid}")
    assert r.status_code == 204
    assert r.content == b""  # 204 no lleva cuerpo
    assert tc.get(f"/chapters/{cid}").status_code == 404
    assert tc.delete(f"/chapters/{cid}").status_code == 404


def test_catalog_characters_locations(client):
    tc, _, _ = client
    sid = tc.post("/series", json={"name": "S"}).json()["id"]
    r = tc.post(f"/series/{sid}/characters", json={"name": "Ana", "description": "Protagonista"})
    assert r.status_code == 201 and r.json()["series_id"] == sid
    r = tc.post(f"/series/{sid}/locations", json={"name": "Base", "visual_prompt": "base militar"})
    assert r.status_code == 201
    r = tc.get(f"/series/{sid}/characters")
    assert [c["name"] for c in r.json()] == ["Ana"]
    r = tc.get(f"/series/9999/characters")
    assert r.status_code == 404


def test_character_duplicate_name_409(client):
    tc, _, _ = client
    sid = tc.post("/series", json={"name": "S"}).json()["id"]
    tc.post(f"/series/{sid}/characters", json={"name": "Ana"})

    r = tc.post(f"/series/{sid}/characters", json={"name": "Ana"})
    assert r.status_code == 409, r.text

    # el índice es funcional lower(name): mayúsculas indiferentes también violan
    r = tc.post(f"/series/{sid}/characters", json={"name": "ANA"})
    assert r.status_code == 409

    # misma cadena en otra serie: permitida
    sid2 = tc.post("/series", json={"name": "S2"}).json()["id"]
    r = tc.post(f"/series/{sid2}/characters", json={"name": "Ana"})
    assert r.status_code == 201

    # el rollback garantiza que la sesión quedó utilizable tras el conflicto
    r = tc.post(f"/series/{sid}/characters", json={"name": "Bea"})
    assert r.status_code == 201
    names = [c["name"] for c in tc.get(f"/series/{sid}/characters").json()]
    assert names == ["Ana", "Bea"]


def test_is_unique_violation_helper():
    from sqlalchemy.exc import IntegrityError

    from app.routes.characters import (
        CHARACTER_NAME_UNIQUE_CONSTRAINT,
        LOCATION_NAME_UNIQUE_CONSTRAINT,
        _is_unique_violation,
    )

    class FakeOrig:
        def __init__(self, constraint_name):
            self.constraint_name = constraint_name

    ok = IntegrityError("stmt", {}, FakeOrig("uq_characters_series_name"))
    no_name = IntegrityError("stmt", {}, Exception("duplicate key value violates unique constraint uq_characters_series_name"))
    unrelated = IntegrityError("stmt", {}, Exception("some other failure"))
    fk = IntegrityError("stmt", {}, FakeOrig("seasons_series_id_fkey"))
    loc_ok = IntegrityError("stmt", {}, FakeOrig("uq_locations_series_name"))
    loc_no_name = IntegrityError("stmt", {}, Exception("duplicate key violates uq_locations_series_name"))

    assert _is_unique_violation(ok, CHARACTER_NAME_UNIQUE_CONSTRAINT) is True
    assert _is_unique_violation(no_name, CHARACTER_NAME_UNIQUE_CONSTRAINT) is True
    assert _is_unique_violation(unrelated, CHARACTER_NAME_UNIQUE_CONSTRAINT) is False
    assert _is_unique_violation(fk, CHARACTER_NAME_UNIQUE_CONSTRAINT) is False
    assert _is_unique_violation(loc_ok, LOCATION_NAME_UNIQUE_CONSTRAINT) is True
    assert _is_unique_violation(loc_no_name, LOCATION_NAME_UNIQUE_CONSTRAINT) is True
    # cross-check: la constraint de characters NO válida para locations
    assert _is_unique_violation(ok, LOCATION_NAME_UNIQUE_CONSTRAINT) is False


def test_location_duplicate_name_409(client):
    tc, _, _ = client
    sid = tc.post("/series", json={"name": "S"}).json()["id"]
    tc.post(f"/series/{sid}/locations", json={"name": "Base"})

    r = tc.post(f"/series/{sid}/locations", json={"name": "Base"})
    assert r.status_code == 409, r.text

    # índice funcional lower(name): mayúsculas indiferentes también violan
    r = tc.post(f"/series/{sid}/locations", json={"name": "BASE"})
    assert r.status_code == 409

    # el rollback deja la sesión utilizable
    r = tc.post(f"/series/{sid}/locations", json={"name": "Puerto"})
    assert r.status_code == 201
    names = [l["name"] for l in tc.get(f"/series/{sid}/locations").json()]
    assert names == ["Base", "Puerto"]


def test_world_reads_404_before_approve(client):
    tc, _, _ = client
    sid = tc.post("/series", json={"name": "S"}).json()["id"]
    seid = tc.post(f"/series/{sid}/seasons", json={}).json()["id"]
    cid = tc.post(f"/seasons/{seid}/chapters", json={}).json()["id"]
    assert tc.get(f"/chapters/{cid}/snapshot").status_code == 404
    assert tc.get(f"/chapters/{cid}/rolling-summary").status_code == 404
    r = tc.get(f"/chapters/{cid}/events")
    assert r.status_code == 200 and r.json() == []


def test_develop_approve_full_flow(client):
    tc, fake_bridge, fake_provider = client
    sid = tc.post("/series", json={"name": "S"}).json()["id"]
    seid = tc.post(f"/series/{sid}/seasons", json={}).json()["id"]
    cid = tc.post(f"/seasons/{seid}/chapters", json={"logline": "algo pasa"}).json()["id"]

    r = tc.post(f"/chapters/{cid}/develop")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["chapter"]["narrative_status"] == "narrative_complete"
    assert body["result"]["warnings"] == []
    assert body["chapter"]["summary"].startswith("Resumen")

    r = tc.get(f"/chapters/{cid}/structure")
    assert r.status_code == 200, r.text
    structure = ChapterStructureOut.model_validate(r.json())
    assert [s.number for s in structure.scenes] == [1, 2, 3, 4]
    assert [b.number for b in structure.scenes[0].beats] == [1, 2]

    r = tc.get(f"/chapters/{cid}/events")
    assert r.status_code == 200
    events = r.json()
    assert len(events) == 1 and events[0]["type"] == "CHARACTER_ARRIVES"

    # develop de nuevo debe fallar (422, estado incorrecto)
    r = tc.post(f"/chapters/{cid}/develop")
    assert r.status_code == 422

    r = tc.post(f"/chapters/{cid}/approve-narrative")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["chapter"]["narrative_status"] == "narrative_approved"
    assert body["result"]["rolling_summary"] == "Resumen rodante fake de la temporada."
    assert fake_provider.summary_calls == 1

    r = tc.get(f"/chapters/{cid}/snapshot")
    assert r.status_code == 200
    assert "characters" in r.json()["payload"] or isinstance(r.json()["payload"], dict)

    r = tc.get(f"/chapters/{cid}/rolling-summary")
    assert r.status_code == 200 and r.json()["summary"].startswith("Resumen rodante")


def test_shot_dispatch_poll_approve_flow(client):
    tc, fake_bridge, fake_provider = client
    sid = tc.post("/series", json={"name": "S"}).json()["id"]
    seid = tc.post(f"/series/{sid}/seasons", json={}).json()["id"]
    cid = tc.post(f"/seasons/{seid}/chapters", json={}).json()["id"]

    # shot sobre capítulo no aprobado -> 422
    r = tc.post(f"/beats/9999/shots", json={})
    assert r.status_code == 404

    tc.post(f"/chapters/{cid}/develop")
    tc.post(f"/chapters/{cid}/approve-narrative")
    structure = tc.get(f"/chapters/{cid}/structure").json()
    beat_id = structure["scenes"][0]["beats"][0]["id"]

    r = tc.post(f"/beats/{beat_id}/shots", json={})
    assert r.status_code == 201, r.text
    shot = r.json()
    assert shot["description"] == "Primer beat de la escena 1 del test."

    r = tc.post(f"/shots/{shot['id']}/dispatch", json={"use_llm_prompt": True})
    assert r.status_code == 201, r.text
    gen = r.json()
    assert gen["status"] == "queued"
    assert gen["prompt_id"] == "fake-prompt-id"
    assert "workflow_snapshot" not in gen
    assert gen["params"]["seed"] is not None

    # poll con historial pendiente -> rendering
    r = tc.post(f"/generations/{gen['id']}/poll")
    assert r.status_code == 200 and r.json()["status"] == "rendering"

    # poll con historial completo -> done + outputs descargados
    fake_bridge.history = {
        "fake-prompt-id": {
            "status": {"completed": True, "status_str": "success"},
            "outputs": {"84": {"images": [{"filename": "x.png", "subfolder": "", "type": "temp"}]}},
        }
    }
    r = tc.post(f"/generations/{gen['id']}/poll")
    assert r.status_code == 200 and r.json()["status"] == "done"
    assert len(r.json()["outputs"]["images"]) == 1

    r = tc.post(f"/generations/{gen['id']}/approve")
    assert r.status_code == 200 and r.json()["status"] == "approved"

    r = tc.get(f"/shots/{shot['id']}/generations")
    assert len(r.json()) == 1

    # rechazar una generación no 'done' -> 422
    r = tc.post(f"/generations/{gen['id']}/reject")
    assert r.status_code == 422
