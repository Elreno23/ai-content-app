import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings


def test_defaults_match_current_constants(monkeypatch):
    # Aislamiento: conftest carga backend/.env al proceso (load_dotenv) y
    # pydantic-settings lee variables de entorno aunque _env_file=None.
    # Se limpian los campos de Settings para validar SOLO los defaults.
    for field in (
        "DATABASE_URL",
        "MODEL_NAME",
        "OLLAMA_CHAT_URL",
        "LLM_TIMEOUT",
        "SUMMARY_TIMEOUT",
        "GEN_NUM_CTX",
        "GEN_NUM_PREDICT",
        "GEN_TEMPERATURE",
        "COMFY_BASE_URL",
        "WORKFLOW_PATH",
        "GENERATED_OUTPUT_DIR",
        "COMFY_AUTH_HEADER",
        "COMFY_SUBMIT_TIMEOUT",
        "COMFY_HISTORY_TIMEOUT",
        "COMFY_OUTPUT_TIMEOUT",
        "POLL_INTERVAL_SECONDS",
        "LOG_FORMAT",
        "LOG_LEVEL",
    ):
        monkeypatch.delenv(field, raising=False)
    s = Settings(database_url="postgresql+asyncpg://x", _env_file=None)
    assert s.model_name == "qwen-local"
    assert s.ollama_chat_url == "http://127.0.0.1:11434/api/chat"
    assert s.llm_timeout == 1000
    assert s.summary_timeout == 600
    assert s.gen_num_ctx == 8192
    assert s.gen_num_predict == 4096
    assert s.gen_temperature == 0.7
    assert s.comfy_base_url == "http://127.0.0.1:8188"
    assert s.poll_interval_seconds == 30
    assert s.poll_abandon_seconds == 3600  # W-03: umbral de abandono del worker
    assert s.log_format == "json"
    assert s.log_level == "INFO"
    # ComfyUI remoto (DEC-056): defaults = literales que estaban en el bridge
    assert s.comfy_auth_header is None
    assert s.comfy_submit_timeout == 60
    assert s.comfy_history_timeout == 30
    assert s.comfy_output_timeout == 120


def test_database_url_required(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_database_url_is_secretstr():
    s = Settings(database_url="postgresql+asyncpg://user:secretpass@host/db", _env_file=None)
    assert "secretpass" not in repr(s.database_url)
    assert "secretpass" not in str(s.database_url)
    assert s.database_url.get_secret_value() == "postgresql+asyncpg://user:secretpass@host/db"


def test_env_override(monkeypatch):
    monkeypatch.setenv("MODEL_NAME", "otro-modelo")
    monkeypatch.setenv("LLM_TIMEOUT", "99")
    s = Settings(database_url="x", _env_file=None)
    assert s.model_name == "otro-modelo"
    assert s.llm_timeout == 99


def test_get_settings_cached():
    a = get_settings()
    b = get_settings()
    assert a is b
