import copy
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from app.core.logging import log_op
from app.core.exceptions import (
    ComfyUIConnectionError,
    ComfyUIResponseError,
    ComfyUITimeoutError,
    ComfyUIWorkflowError,
)

logger = logging.getLogger(__name__)

DEFAULT_WORKFLOW_PATH = (
    Path(__file__).resolve().parents[1] / "comfy" / "workflows" / "flux3_klein_base_int8_t2i.json"
)
DEFAULT_BASE_URL = "http://127.0.0.1:8188"
DEFAULT_NEGATIVE = (
    "low quality, worst quality, blurry, lowres, deformed, disfigured, "
    "bad anatomy, extra limbs, extra fingers, watermark, text, signature, "
    "jpeg artifacts, ugly, duplicate, out of frame"
)
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[2] / "generated"


@dataclass
class WorkflowConfig:
    """Puntos de inyección y límites del workflow cargado.

    Todo lo específico del modelo/flujo (nodos, límite de tokens del text
    encoder, seed, campo de inyección del prompt) vive aquí: cambiar de
    workflow o modelo no debe requerir tocar VisualService ni los
    proveedores.

    Defaults = Flux3 Klein (DEC-057): sin prompt negativo, prosa natural
    (FLUX usa T5: sin límite de 77 tokens de CLIP) y el prompt se inyecta en
    el campo `value` de un PrimitiveStringMultiline.
    """

    positive_node_id: str = "28"
    negative_node_id: str | None = None  # FLUX3: no hay prompt negativo
    seed_node_id: str | None = "128:107"
    prompt_token_limit: int | None = None
    prompt_field: str = "value"  # campo de `inputs` donde se inyecta el prompt


@dataclass
class GenerationSubmission:
    prompt_id: str
    workflow_snapshot: dict
    params: dict
    field_default: dict = field(default_factory=dict)


class ComfyUIBridge:
    """Adaptador de ComfyUI: envía workflows, consulta historial y descarga outputs.

    Contrato: en éxito retorna datos estructurados; en fallo lanza una
    subclase de ``ComfyUIBridgeError``. Nunca retorna valores de error.
    El conocimiento del workflow concreto (nodos, límite de tokens) vive en
    ``WorkflowConfig`` — los servicios no conocen SD1.5 ni node ids.
    """

    def __init__(
        self,
        workflow_path: Path = DEFAULT_WORKFLOW_PATH,
        base_url: str = DEFAULT_BASE_URL,
        output_dir: Path = DEFAULT_OUTPUT_DIR,
        config: WorkflowConfig | None = None,
        auth_header: str | None = None,
        submit_timeout: float = 60.0,
        history_timeout: float = 30.0,
        output_timeout: float = 120.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.output_dir = output_dir
        self.config = config or WorkflowConfig()
        self.workflow_name = workflow_path.stem
        self.workflow_template: dict = self._load_workflow(workflow_path)
        # Instancia remota (RunPod, DEC-056): cabecera de autenticación
        # opcional en formato "Nombre: valor", aplicada a todas las llamadas.
        self._headers: dict[str, str] = {}
        if auth_header:
            name, _, value = auth_header.partition(":")
            self._headers = {name.strip(): value.strip()}
        self.submit_timeout = submit_timeout
        self.history_timeout = history_timeout
        self.output_timeout = output_timeout

    def _load_workflow(self, workflow_path: Path) -> dict:
        try:
            with open(workflow_path, "r", encoding="utf-8") as file:
                workflow = json.load(file)
        except FileNotFoundError as e:
            raise ComfyUIWorkflowError(
                f"No se encontró el workflow de ComfyUI: {workflow_path}"
            ) from e
        except ValueError as e:
            raise ComfyUIWorkflowError(
                f"El workflow de ComfyUI no es un JSON válido: {workflow_path}"
            ) from e

        node = workflow.get(self.config.positive_node_id)
        if (
            not isinstance(node, dict)
            or not isinstance(node.get("inputs"), dict)
            or self.config.prompt_field not in node["inputs"]
        ):
            raise ComfyUIWorkflowError(
                f"El workflow no contiene el nodo '{self.config.positive_node_id}' "
                f"con el campo '{self.config.prompt_field}' para inyectar el "
                "prompt positivo"
            )
        if self.config.negative_node_id is not None:
            neg = workflow.get(self.config.negative_node_id)
            if not isinstance(neg, dict) or neg.get("class_type") != "CLIPTextEncode":
                raise ComfyUIWorkflowError(
                    f"El workflow no contiene el nodo negativo "
                    f"'{self.config.negative_node_id}' (CLIPTextEncode)"
                )
        if self.config.seed_node_id is not None:
            seed_node = workflow.get(self.config.seed_node_id)
            if (
                not isinstance(seed_node, dict)
                or not isinstance(seed_node.get("inputs"), dict)
                or "seed" not in seed_node["inputs"]
            ):
                raise ComfyUIWorkflowError(
                    f"El workflow no contiene el nodo '{self.config.seed_node_id}' "
                    "con campo 'seed' para la semilla"
                )
        return workflow

    # Los valores del workflow (límite de tokens del text encoder, negative
    # por defecto) se consumen DIRECTAMENTE de config/constante (DEC-056):
    # los consumidores importan DEFAULT_NEGATIVE y leen bridge.config.
    def _apply_injection(
        self,
        positive: str,
        negative: str | None,
        seed: int | None,
    ) -> dict:
        workflow = copy.deepcopy(self.workflow_template)
        workflow[self.config.positive_node_id]["inputs"][self.config.prompt_field] = positive
        if self.config.negative_node_id is not None:
            workflow[self.config.negative_node_id]["inputs"]["text"] = (
                negative if negative is not None else DEFAULT_NEGATIVE
            )
        if seed is not None and self.config.seed_node_id is not None:
            workflow[self.config.seed_node_id]["inputs"]["seed"] = seed
        return workflow

    def build_submission(
        self,
        positive: str,
        negative: str | None = None,
        seed: int | None = None,
    ) -> GenerationSubmission:
        """Compone el payload inyectado sin contactar ComfyUI (útil para tests
        y para que VisualService persista el snapshot antes del envío)."""
        workflow = self._apply_injection(positive, negative, seed)
        params: dict = {
            "workflow": self.workflow_name,
            "positive_node": self.config.positive_node_id,
        }
        if seed is not None:
            params["seed"] = seed
        if self.config.seed_node_id is not None:
            params["seed_node"] = self.config.seed_node_id
        return GenerationSubmission(
            prompt_id="",  # lo asigna ComfyUI al enviar
            workflow_snapshot={"prompt": workflow},
            params=params,
        )

    @staticmethod
    def _status_detail(response: httpx.Response, context: str) -> str:
        """Detalle de error HTTP, con pista específica para 401/403 de proxy."""
        if response.status_code in (401, 403):
            return (
                f"credenciales de acceso rechazadas ({response.status_code}) "
                f"al {context}: revise COMFY_AUTH_HEADER"
            )
        return f"status {response.status_code}"

    async def submit_prompt(
        self,
        positive: str,
        negative: str | None = None,
        seed: int | None = None,
    ) -> GenerationSubmission:
        with log_op("comfy.submit", level=logging.INFO, seed=seed) as op:
            submission = self.build_submission(positive, negative, seed)
            try:
                async with httpx.AsyncClient(timeout=self.submit_timeout) as client:
                    response = await client.post(
                        f"{self.base_url}/prompt",
                        json=submission.workflow_snapshot,
                        headers=self._headers,
                    )
            except httpx.TimeoutException as e:
                raise ComfyUITimeoutError("ComfyUI tardó demasiado en aceptar el prompt.") from e
            except httpx.ConnectError as e:
                raise ComfyUIConnectionError(
                    "No se pudo conectar con ComfyUI. ¿Está el servidor levantado?"
                ) from e
            except httpx.HTTPError as e:
                raise ComfyUIConnectionError(f"Fallo de red contra ComfyUI: {e}") from e

            if response.status_code != 200:
                raise ComfyUIResponseError(
                    f"ComfyUI rechazó el prompt "
                    f"({self._status_detail(response, 'envío del prompt')}): "
                    f"{response.text[:200]}"
                )
            try:
                data = response.json()
            except ValueError as e:
                raise ComfyUIResponseError("La respuesta de ComfyUI no es un JSON válido") from e

            prompt_id = data.get("prompt_id")
            if not isinstance(prompt_id, str) or not prompt_id:
                raise ComfyUIResponseError(f"ComfyUI no devolvió prompt_id: {str(data)[:200]}")
            node_errors = data.get("node_errors") or {}
            if node_errors:
                raise ComfyUIResponseError(
                    f"ComfyUI reportó errores de nodos: {str(node_errors)[:200]}"
                )
            submission.prompt_id = prompt_id
            op.add(
                prompt_id=prompt_id, workflow_chars=len(json.dumps(submission.workflow_snapshot))
            )
            return submission

    async def get_history(self, prompt_id: str) -> dict | None:
        """Historial de una ejecución. None si aún no existe (en cola/render)."""
        with log_op("comfy.history", level=logging.DEBUG, comfy_prompt_id=prompt_id) as op:
            try:
                async with httpx.AsyncClient(timeout=self.history_timeout) as client:
                    response = await client.get(
                        f"{self.base_url}/history/{prompt_id}",
                        headers=self._headers,
                    )
            except httpx.TimeoutException as e:
                raise ComfyUITimeoutError(
                    "ComfyUI tardó demasiado en responder el historial."
                ) from e
            except httpx.ConnectError as e:
                raise ComfyUIConnectionError(
                    "No se pudo conectar con ComfyUI. ¿Está el servidor levantado?"
                ) from e
            except httpx.HTTPError as e:
                raise ComfyUIConnectionError(f"Fallo de red contra ComfyUI: {e}") from e
            if response.status_code != 200:
                raise ComfyUIResponseError(
                    f"ComfyUI devolvió "
                    f"{self._status_detail(response, f'el historial de {prompt_id}')} "
                    f"consultando el historial de {prompt_id}"
                )
            try:
                history = response.json()
            except ValueError as e:
                raise ComfyUIResponseError(
                    "La respuesta de historial de ComfyUI no es un JSON válido"
                ) from e
            result = history.get(prompt_id) if history else None
            op.add(found=result is not None)
            return result

    async def get_output(
        self, filename: str, subfolder: str = "", folder_type: str = "temp"
    ) -> bytes:
        # 'filename' es un atributo reservado de logging.LogRecord: usar
        # 'output_file' evita el KeyError "Attempt to overwrite 'filename'".
        with log_op("comfy.output", level=logging.INFO, output_file=filename) as op:
            try:
                async with httpx.AsyncClient(timeout=self.output_timeout) as client:
                    response = await client.get(
                        f"{self.base_url}/view",
                        params={
                            "filename": filename,
                            "subfolder": subfolder,
                            "type": folder_type,
                        },
                        headers=self._headers,
                    )
            except httpx.TimeoutException as e:
                raise ComfyUITimeoutError("ComfyUI tardó demasiado en servir el output.") from e
            except httpx.ConnectError as e:
                raise ComfyUIConnectionError(
                    "No se pudo conectar con ComfyUI para descargar el output."
                ) from e
            except httpx.HTTPError as e:
                raise ComfyUIConnectionError(f"Fallo de red contra ComfyUI: {e}") from e
            if response.status_code != 200:
                raise ComfyUIResponseError(
                    f"ComfyUI no sirvió el output {filename} "
                    f"({self._status_detail(response, 'la descarga del output')})"
                )
            op.add(bytes=len(response.content))
            return response.content
