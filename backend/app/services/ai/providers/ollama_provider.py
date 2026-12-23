import json
import logging

import httpx
from pydantic import ValidationError

from app.core.logging import log_event, log_op
from app.core.exceptions import (
    LLMConnectionError,
    LLMResponseError,
    LLMTimeoutError,
)
from app.schemas.parsers.chapter_parser import ChapterOutput, ChapterStructure
from app.schemas.parsers.planning_parser import SeasonPlanOutput, SeasonPlanStructure
from app.schemas.parsers.series_parser import (
    SeriesDefinitionOutput,
    SeriesDefinitionStructure,
)
from app.services.ai.base_ai import BaseAIProvider

logger = logging.getLogger(__name__)

MODEL_NAME = "qwen-local"
OLLAMA_CHAT_URL = "http://127.0.0.1:11434/api/chat"

# Pipeline de capítulos (H3.2): valores respaldados por el experimento de
# evaluación (4/4 runs válidos con qwen-local + think:false).
GENERATION_OPTIONS = {
    "num_ctx": 8192,
    "num_predict": 4096,
    "temperature": 0.7,
}
TIMEOUT = 1000
SUMMARY_TIMEOUT = 600


class OllamaProvider(BaseAIProvider):
    def __init__(self, settings=None):
        """settings opcional (app.core.config.Settings): si se inyecta, los
        valores de conexión/generación vienen de configuración; si no, se
        usan las constantes de módulo (retrocompatible con tests/scripts)."""
        if settings is not None:
            self.model_name = settings.model_name
            self.ollama_chat_url = settings.ollama_chat_url
            self.timeout = settings.llm_timeout
            self.summary_timeout = settings.summary_timeout
            self.generation_options = {
                "num_ctx": settings.gen_num_ctx,
                "num_predict": settings.gen_num_predict,
                "temperature": settings.gen_temperature,
            }
        else:
            self.model_name = MODEL_NAME
            self.ollama_chat_url = OLLAMA_CHAT_URL
            self.timeout = TIMEOUT
            self.summary_timeout = SUMMARY_TIMEOUT
            self.generation_options = dict(GENERATION_OPTIONS)

    async def generate_chapter_structure(self, prompt: str) -> ChapterStructure:
        """Prepara la petición, llama a Ollama y valida la respuesta con Pydantic.

        Contrato: en éxito retorna ``ChapterStructure`` validada contra
        CHAPTER_SCHEMA. En fallo lanza ``LLMProviderError`` o una subclase.
        Nunca retorna valores de error.
        """
        with log_op(
            "llm.call",
            call="chapter_structure",
            model=self.model_name,
            output="chapter_structure",
        ):
            payload = {
                "model": self.model_name,
                "messages": [{"role": "user", "content": prompt}],
                "format": "json",
                "stream": False,
                # qwen-local (Qwen3.5-9B) es un modelo "thinking" (capacidad
                # declarada en /api/show): sin este flag consume todo el
                # presupuesto de tokens en razonamiento y devuelve content vacío.
                "think": False,
                "options": dict(self.generation_options),
            }
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(
                        self.ollama_chat_url,
                        json=payload,
                        headers={"Content-Type": "application/json"},
                    )
            except httpx.TimeoutException as e:
                raise LLMTimeoutError("Ollama tardó demasiado en generar el capítulo.") from e
            except httpx.ConnectError as e:
                raise LLMConnectionError(
                    "No se pudo conectar con Ollama. ¿Está el servidor levantado?"
                ) from e
            except httpx.HTTPError as e:
                raise LLMConnectionError(f"Fallo de red contra Ollama: {e}") from e

            if response.status_code != 200:
                raise LLMResponseError(
                    f"Error en Ollama (status {response.status_code}): {response.text[:200]}"
                )

            try:
                data = response.json()
            except ValueError as e:
                raise LLMResponseError("La respuesta de Ollama no es un JSON válido") from e

            if "message" not in data:
                raise LLMResponseError(f"Respuesta de Ollama inesperada: {str(data)[:200]}")

            raw_json = data["message"].get("content")
            if not isinstance(raw_json, str) or not raw_json:
                raise LLMResponseError(
                    f"Respuesta de Ollama sin contenido de texto: {str(data)[:200]}"
                )

            try:
                output = ChapterOutput.model_validate_json(raw_json)
                return output.chapter
            except ValidationError as e:
                # R4.10: sin contenido crudo del LLM en los logs; diagnóstico
                # estructural (tamaño de la salida + rutas/reglas de error).
                log_event(
                    "llm.validation_failed",
                    level=logging.ERROR,
                    call="chapter_structure",
                    output_chars=len(raw_json),
                    locs=[[str(part) for part in err["loc"]] for err in e.errors()],
                    types=[err["type"] for err in e.errors()],
                )
                raise LLMResponseError(
                    "El LLM produjo un capítulo que no cumple CHAPTER_SCHEMA",
                    raw_detail=raw_json,
                ) from None  # R4.10: la cadena incluiría ValidationError con input_value (salida cruda)

    async def generate_rolling_summary(self, prompt: str) -> str:
        with log_op(
            "llm.call",
            call="rolling_summary",
            model=self.model_name,
            output="text",
        ):
            payload = {
                "model": self.model_name,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "think": False,
                "options": {**self.generation_options, "num_predict": 1024},
            }
            try:
                async with httpx.AsyncClient(timeout=self.summary_timeout) as client:
                    response = await client.post(
                        self.ollama_chat_url,
                        json=payload,
                        headers={"Content-Type": "application/json"},
                    )
            except httpx.TimeoutException as e:
                raise LLMTimeoutError(
                    "Ollama tardó demasiado en generar el resumen rodante."
                ) from e
            except httpx.ConnectError as e:
                raise LLMConnectionError(
                    "No se pudo conectar con Ollama. ¿Está el servidor levantado?"
                ) from e
            except httpx.HTTPError as e:
                raise LLMConnectionError(f"Fallo de red contra Ollama: {e}") from e

            if response.status_code != 200:
                raise LLMResponseError(
                    f"Error en Ollama (status {response.status_code}): {response.text[:200]}"
                )

            try:
                data = response.json()
            except ValueError as e:
                raise LLMResponseError("La respuesta de Ollama no es un JSON válido") from e

            if "message" not in data:
                raise LLMResponseError(f"Respuesta de Ollama inesperada: {str(data)[:200]}")

            summary = data["message"].get("content")
            if not isinstance(summary, str) or not summary.strip():
                raise LLMResponseError(
                    f"Respuesta de Ollama sin contenido de texto: {str(data)[:200]}"
                )
            summary = summary.strip()
            if len(summary) > 2000:
                summary = summary[:2000]
            return summary

    async def generate_image_prompt(
        self, beat_text: str, visual_context: dict, token_limit: int | None
    ) -> str:
        with log_op(
            "llm.call",
            call="image_prompt",
            model=self.model_name,
            output="image_prompt",
            token_limit=token_limit,
        ):
            payload = {
                "model": self.model_name,
                "messages": [
                    {
                        "role": "user",
                        "content": self._image_prompt_instruction(
                            beat_text, visual_context, token_limit
                        ),
                    }
                ],
                "stream": False,
                "think": False,
                "options": {**self.generation_options, "num_predict": 300, "temperature": 0.3},
            }
            try:
                async with httpx.AsyncClient(timeout=self.summary_timeout) as client:
                    response = await client.post(
                        self.ollama_chat_url,
                        json=payload,
                        headers={"Content-Type": "application/json"},
                    )
            except httpx.TimeoutException as e:
                raise LLMTimeoutError(
                    "Ollama tardó demasiado en generar el prompt de imagen."
                ) from e
            except httpx.ConnectError as e:
                raise LLMConnectionError(
                    "No se pudo conectar con Ollama. ¿Está el servidor levantado?"
                ) from e
            except httpx.HTTPError as e:
                raise LLMConnectionError(f"Fallo de red contra Ollama: {e}") from e
            if response.status_code != 200:
                raise LLMResponseError(
                    f"Error en Ollama (status {response.status_code}): {response.text[:200]}"
                )
            try:
                data = response.json()
            except ValueError as e:
                raise LLMResponseError("La respuesta de Ollama no es un JSON válido") from e
            if "message" not in data:
                raise LLMResponseError(f"Respuesta de Ollama inesperada: {str(data)[:200]}")
            prompt = data["message"].get("content")
            if not isinstance(prompt, str) or not prompt.strip():
                raise LLMResponseError(
                    f"Respuesta de Ollama sin contenido de texto: {str(data)[:200]}"
                )
            # Sin truncado: el límite de tokens del workflow lo aplica
            # VisualService (punto único, ver app/services/ai/prompt_utils.py).
            return prompt.strip().strip('"')

    async def generate_series_definition(self, prompt: str) -> SeriesDefinitionStructure:
        """Genera la definición narrativa de una serie (PL-A1).

        Contrato: en éxito retorna la definición validada contra
        SERIES_DEFINITION_SCHEMA. En fallo lanza LLMProviderError o subclase.
        Presupuesto de salida propio: la definición completa es mayor que un
        capítulo de contexto típico (num_predict 8192, medido en PL-A1).
        """
        with log_op(
            "llm.call",
            call="series_definition",
            model=self.model_name,
            output="series_definition",
        ):
            payload = {
                "model": self.model_name,
                "messages": [{"role": "user", "content": prompt}],
                "format": "json",
                "stream": False,
                "think": False,
                "options": {**self.generation_options, "num_predict": 8192},
            }
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(
                        self.ollama_chat_url,
                        json=payload,
                        headers={"Content-Type": "application/json"},
                    )
            except httpx.TimeoutException as e:
                raise LLMTimeoutError(
                    "Ollama tardó demasiado en generar la definición de serie."
                ) from e
            except httpx.ConnectError as e:
                raise LLMConnectionError(
                    "No se pudo conectar con Ollama. ¿Está el servidor levantado?"
                ) from e
            except httpx.HTTPError as e:
                raise LLMConnectionError(f"Fallo de red contra Ollama: {e}") from e

            if response.status_code != 200:
                raise LLMResponseError(
                    f"Error en Ollama (status {response.status_code}): {response.text[:200]}"
                )
            try:
                data = response.json()
            except ValueError as e:
                raise LLMResponseError("La respuesta de Ollama no es un JSON válido") from e
            if "message" not in data:
                raise LLMResponseError(f"Respuesta de Ollama inesperada: {str(data)[:200]}")
            raw_json = data["message"].get("content")
            if not isinstance(raw_json, str) or not raw_json:
                raise LLMResponseError(
                    f"Respuesta de Ollama sin contenido de texto: {str(data)[:200]}"
                )
            try:
                output = SeriesDefinitionOutput.model_validate_json(raw_json)
                return output.series_definition
            except ValidationError as e:
                log_event(
                    "llm.validation_failed",
                    level=logging.ERROR,
                    call="series_definition",
                    output_chars=len(raw_json),
                    locs=[[str(part) for part in err["loc"]] for err in e.errors()],
                    types=[err["type"] for err in e.errors()],
                )
                raise LLMResponseError(
                    "El LLM produjo una definición que no cumple SERIES_DEFINITION_SCHEMA",
                    raw_detail=raw_json,
                ) from None  # R4.10: la cadena incluiría ValidationError con input_value (salida cruda)

    async def generate_season_plan(self, prompt: str) -> SeasonPlanStructure:
        """Genera la propuesta de ARCO de temporada (PL-B1).

        Contrato: en éxito retorna SeasonPlanStructure validada contra
        PLANNING_SCHEMA. En fallo lanza LLMProviderError o subclase.
        """
        with log_op(
            "llm.call",
            call="season_plan",
            model=self.model_name,
            output="season_plan",
        ):
            payload = {
                "model": self.model_name,
                "messages": [{"role": "user", "content": prompt}],
                "format": "json",
                "stream": False,
                "think": False,
                "options": {**self.generation_options, "num_predict": 1024},
            }
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(
                        self.ollama_chat_url,
                        json=payload,
                        headers={"Content-Type": "application/json"},
                    )
            except httpx.TimeoutException as e:
                raise LLMTimeoutError(
                    "Ollama tardó demasiado en generar el arco de temporada."
                ) from e
            except httpx.ConnectError as e:
                raise LLMConnectionError(
                    "No se pudo conectar con Ollama. ¿Está el servidor levantado?"
                ) from e
            except httpx.HTTPError as e:
                raise LLMConnectionError(f"Fallo de red contra Ollama: {e}") from e

            if response.status_code != 200:
                raise LLMResponseError(
                    f"Error en Ollama (status {response.status_code}): {response.text[:200]}"
                )
            try:
                data = response.json()
            except ValueError as e:
                raise LLMResponseError("La respuesta de Ollama no es un JSON válido") from e
            if "message" not in data:
                raise LLMResponseError(f"Respuesta de Ollama inesperada: {str(data)[:200]}")
            raw_json = data["message"].get("content")
            if not isinstance(raw_json, str) or not raw_json:
                raise LLMResponseError(
                    f"Respuesta de Ollama sin contenido de texto: {str(data)[:200]}"
                )
            try:
                output = SeasonPlanOutput.model_validate_json(raw_json)
                return output.season_plan
            except ValidationError as e:
                log_event(
                    "llm.validation_failed",
                    level=logging.ERROR,
                    call="season_plan",
                    output_chars=len(raw_json),
                    locs=[[str(part) for part in err["loc"]] for err in e.errors()],
                    types=[err["type"] for err in e.errors()],
                )
                raise LLMResponseError(
                    "El LLM produjo un arco que no cumple PLANNING_SCHEMA",
                    raw_detail=raw_json,
                ) from None  # R4.10: la cadena incluiría ValidationError con input_value (salida cruda)

    def _image_prompt_instruction(
        self, beat_text: str, visual_context: dict, token_limit: int | None
    ) -> str:
        limit_line = (
            f"Máximo {token_limit} tokens (~{int(token_limit * 0.75)} palabras)."
            if token_limit is not None
            else "Sin límite estricto de longitud: una descripción rica y completa."
        )
        return f"""Eres el director de fotografía de una serie narrativa. Escribe el prompt
de imagen para el generador Flux3 Klein a partir del beat narrativo (en español)
y del contexto visual.

Beat narrativo (español): "{beat_text}"
Contexto visual:
{json.dumps(visual_context, ensure_ascii=False, indent=1)}

REGLAS:
- Escribe el prompt EN INGLÉS, en PROSA NATURAL: una descripción fotográfica
  fluida y continua (FLUX entiende lenguaje natural; NO uses listas de
  keywords separadas por comas al estilo Stable Diffusion).
- Describe lo que se VE en la imagen congelada: sujeto principal, acción,
  entorno, iluminación, atmósfera, estilo y detalles de piel/textura.
- No incluyas texto, tipografía, marcas de agua ni elementes gráficos.
- {limit_line}
- Devuelve SOLO el prompt, sin comillas ni explicaciones."""
