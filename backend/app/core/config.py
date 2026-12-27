"""Configuración central de ai-content (P1, DEC-042 pendiente de registro).

- Fuente formal: variables de entorno + backend/.env (python-dotenv ya instalado;
  pydantic-settings lee env_file nativamente).
- database_url es el único campo obligatorio (SecretStr: no expone credenciales
  en repr ni logs).
- Todos los demás campos tienen como default los valores idénticos a las
  constantes que estaban en el código (cero cambio de comportamiento).
- env_file anclado a la carpeta backend (independiente del cwd).
"""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py está en backend/app/core/ -> backend es parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[2]

ENV_FILE = BACKEND_DIR / ".env"


class Settings(BaseSettings):
    # --- requeridos ---
    database_url: SecretStr

    # --- LLM (Ollama) ---
    model_name: str = "qwen-local"
    ollama_chat_url: str = "http://127.0.0.1:11434/api/chat"
    llm_timeout: int = 1000
    summary_timeout: int = 600
    gen_num_ctx: int = 8192
    gen_num_predict: int = 4096
    gen_temperature: float = 0.7

    # --- ComfyUI ---
    comfy_base_url: str = "http://127.0.0.1:8188"
    workflow_path: str = str(
        BACKEND_DIR / "app" / "services" / "comfy" / "workflows" / "flux3_klein_base_int8_t2i.json"
    )
    generated_output_dir: str = str(BACKEND_DIR / "generated")
    # Instancia remota (RunPod Secure Cloud, DEC-056): cabecera de
    # autenticación opcional en formato "Nombre: valor" (p.ej.
    # "Authorization: Bearer <key>") y timeouts por llamada configurables.
    comfy_auth_header: str | None = None
    comfy_submit_timeout: int = 60
    comfy_history_timeout: int = 30
    comfy_output_timeout: int = 120

    # --- worker (SPEC §8.3, W-03) ---
    poll_interval_seconds: int = 30
    # Umbral de abandono (W-03): una generación 'queued'/'rendering' más vieja
    # que esto la cierra el worker como 'failed' (p. ej. ComfyUI reiniciado
    # sin completar el prompt; history deja de existir con el pod).
    poll_abandon_seconds: int = 3600

    # --- observabilidad ---
    log_format: str = "json"
    log_level: str = "INFO"

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
