import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import asyncio
import os
import tempfile
import urllib.parse
from pathlib import Path as _Path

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
from app.schemas.parsers.chapter_parser import ChapterOutput
from app.services.ai.visual_bridge import GenerationSubmission

load_dotenv(_Path(BACKEND_DIR) / ".env")

DEV_URL = os.environ["DATABASE_URL"]
TEST_DB_URL = DEV_URL.rsplit("/", 1)[0] + "/ai_content_test"


def _psycopg2_connect(dbname: str):
    u = urllib.parse.urlparse(DEV_URL.replace("+asyncpg", "+psycopg2"))
    return psycopg2.connect(
        dbname=dbname,
        user=u.username,
        password=u.password,
        host=u.hostname,
        port=u.port,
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
                    {
                        "number": 1,
                        "content": f"Primer beat de la escena {n} del test.",
                        "characters": [],
                    },
                    {
                        "number": 2,
                        "content": f"Segundo beat de la escena {n} del test.",
                        "characters": [],
                    },
                ],
            }

        return ChapterOutput.model_validate(
            {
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
            }
        ).chapter

    async def generate_rolling_summary(self, prompt: str) -> str:
        self.summary_calls += 1
        return "Resumen rodante fake de la temporada."

    async def generate_image_prompt(self, beat_text: str, visual_context: dict, token_limit):
        return "cinematic shot, test prompt"


class FakeBridge:
    """ComfyUIBridge sin red: submission fija, historial controlable."""

    def __init__(self, output_dir):
        from app.services.ai.visual_bridge import WorkflowConfig

        self.output_dir = output_dir
        self.config = WorkflowConfig()  # prompt_token_limit=77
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

    tmpdir = _Path(tempfile.mkdtemp())
    fake_bridge = FakeBridge(tmpdir)
    fake_provider = FakeProvider()

    app.dependency_overrides[db_connection.get_db] = override_get_db
    app.dependency_overrides[deps.get_ollama_provider] = lambda: fake_provider
    app.dependency_overrides[deps.get_comfy_bridge] = lambda: fake_bridge

    with TestClient(app) as test_client:
        yield test_client, fake_bridge, fake_provider

    app.dependency_overrides.clear()
    asyncio.run(engine.dispose())
