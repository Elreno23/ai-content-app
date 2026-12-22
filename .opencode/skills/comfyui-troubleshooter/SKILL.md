---
name: comfyui-troubleshooter
description: Diagnostica errores de ComfyUI (servidor, workflow, calidad y rendimiento), fallos en el envio o polling y salidas inesperadas. Use when ComfyUI workflows fail, the RunPod proxy returns 401/403/404, history stays empty, or generations are slow, OOM, or produce unexpected results in the AI Content Factory backend.
---

# ComfyUI Troubleshooter (AI Content Factory)

Diagnostica problemas de ComfyUI en el contexto real del proyecto: un Pod remoto (RunPod) expuesto tras proxy con autenticación, consumido por `ComfyUIBridge` mediante HTTP (`backend/app/services/ai/visual_bridge.py`). El objetivo es localizar la causa antes de cambiar workflows, parámetros o infraestructura.

## Contexto del proyecto

- **Cliente:** `ComfyUIBridge` en `backend/app/services/ai/visual_bridge.py`. Envía `POST /prompt`, consulta `GET /history/{prompt_id}` y descarga `GET /view`; adjunta la cabecera de `COMFY_AUTH_HEADER` en todas las llamadas.
- **URL base:** `COMFY_BASE_URL` (por defecto `http://127.0.0.1:8188`, pero en producción apunta al proxy del Pod).
- **Workflow activo:** `backend/app/services/comfy/workflows/flux3_klein_base_int8_t2i.json`, configurado por `WorkflowConfig` (nodo positivo `28`, campo `value`, seed en `128:107`, sin nodo negativo y sin límite de 77 tokens de CLIP).
- **Contrato de errores:** `submit_prompt`, `get_history` y `get_output` lanzan subclases de `ComfyUIBridgeError` (`ComfyUIConnectionError`, `ComfyUITimeoutError`, `ComfyUIResponseError`, `ComfyUIWorkflowError`). Los 401/403 se traducen en una pista sobre `COMFY_AUTH_HEADER`; no ocultes el error real con mensajes genéricos.
- **Estado:** el historial vacío (`None`) significa que el prompt aún no ha terminado o no existe en ese servidor; no es por sí solo un error de red.
- **Autorización:** `AGENTS.md` prohíbe instalar nodos/modelos, ejecutar comandos destructivos o modificar configuración sin aprobación. Propón la acción y espera autorización.

## Proceso de diagnóstico

### 1. Clasificar el fallo

| Categoría | Síntomas | Primera comprobación |
|---|---|---|
| **Servidor/proxy** | `ConnectError`, timeout, 401/403, 404 del proxy | ¿La URL responde en `/system_stats`? ¿La cabecera de auth es correcta? ¿El Pod sigue activo? |
| **Workflow** | 400, `node_errors`, `Node type not found`, `No model found` | Validar el JSON contra `/object_info` y revisar `class_type`, modelos y conexiones |
| **Contrato/cliente** | Respuesta invalida, `prompt_id` ausente, error al parsear historial | Revisar formato de respuesta y mapeo de errores en `visual_bridge.py` |
| **Calidad** | Artefactos, identidad incorrecta, imagen borrosa | Revisar pasos, CFG/scheduler, resolución y modelo del workflow actual |
| **Rendimiento** | Tarda mucho, OOM, cola atascada | Revisar tiempos reales, `/history`, VRAM y carga del workflow (pasos, resolución, upscaler) |

### 2. Recoger evidencia antes de tocar nada

1. Mensaje de error exacto y excepción concreta (`ComfyUI*Error`) o log `comfy.*`.
2. `prompt_id` y el snapshot del workflow guardado en la generación.
3. Si el fallo ocurre al enviar, al consultar historial o al descargar el output.
4. Configuración del workflow: nodos, modelo, pasos, resolución, sampler/scheduler y seed.
5. Tiempos: hora de envío, última consulta de historial y descarga del output. No confundas el tiempo de encolado/arranque con el tiempo real de generación.
6. Estado del Pod mediante `GET /system_stats` y, si hace falta, nodos disponibles con `GET /object_info`, siempre a través de la URL y cabecera configuradas.

No existe `state/inventory.json` en este proyecto. No asumas acceso al sistema de archivos del Pod ni al `ComfyUI-Manager`; la API HTTP es la fuente de verdad.

### 3. Diagnóstico rápido por síntoma

**401/403 al llamar al proxy**
→ Revisar `COMFY_AUTH_HEADER` (formato `Nombre: valor`), que la variable esté cargada en el entorno y que la URL base corresponda al Pod activo. El cliente ya añade la pista de credenciales rechazadas.

**404 en `/prompt`, `/history` o `/view`**
→ Distinguir entre path incorrecto, Pod reiniciado/recreado, proxy caído o prompt que ya no existe. Comprobar `/system_stats` con la misma URL y cabecera. Un `prompt_id` de un Pod anterior no existe tras un reinicio.

**`ConnectError` o timeout**
→ Confirmar conectividad con el proxy y si el Pod está arrancado. Aumentar timeouts solo si hay evidencia de que el servidor está lento; no ocultar un Pod caído.

**`Node type not found` / `Required input not provided` / `No model found`**
→ Comparar el JSON del snapshot con `GET /object_info` y con los modelos disponibles en el Pod. En un Pod remoto no se resuelve con `git clone` ni ComfyUI-Manager local. Propón actualizar la imagen/entorno del Pod o corregir el workflow; no descargues modelos ni instales nodos sin autorización.

**`CUDA out of memory` / VRAM**
→ Revisar resolución, batch, pasos y upscalers del workflow. Reducir resolución o carga es una decisión de producto que debe aprobarse; no asumas que existe `--lowvram` configurable desde la API.

**Cola atascada / no avanza**
→ Verificar si el Pod está ocupado o caído. `POST /interrupt` y `POST /free` existen, pero cancelar o liberar VRAM puede afectar a otros trabajos del Pod: solicita autorización y confirma el alcance. Un reinicio del Pod es una operación de infraestructura externa, no una acción automática del backend.

**Generación lenta**
→ Medir por separado envío, espera en historial y descarga. Revisar el workflow real: pasos del KSampler, resolución, offloading/upsampler y tamaño del snapshot. No atribuyas lentitud a arranque en frío sin evidencia; usa los timestamps y el historial.

**Calidad inesperada**
→ No apliques recomendaciones de SDXL/InstantID/Wan a ciegas: el workflow activo es Flux3 Klein, sin prompt negativo y sin límite de 77 tokens de CLIP. Ajusta solo parámetros presentes en el workflow y valida el cambio con una generación controlada.

### 4. Base de errores ampliada

Consulta `references/troubleshooting.md` para el catálogo heredado de errores comunes (VRAM, nodos, modelos, calidad, vídeo, audio, servidor). Muchas de sus soluciones asumen ComfyUI local con SDXL/InstantID/Wan; contrástalas con el contexto de este proyecto antes de proponerlas.

### 5. Escalado

Si la evidencia apunta a un fallo del Pod o de la infraestructura, documenta: mensaje exacto, `prompt_id`, snapshot, endpoint afectado, hora y estado observado. No improvises cambios de infraestructura ni reintentos destructivos. Si el fallo es del contrato del cliente o del workflow, propón el cambio en `ComfyUIBridge` o en el workflow con pruebas en `backend/tests/test_comfy_bridge.py` y espera autorización.

## Referencias

- `references/troubleshooting.md`: catálogo orientativo de errores y soluciones (adaptado con avisos del proyecto).
- `backend/app/services/ai/visual_bridge.py`: contrato real del cliente HTTP.
- `backend/app/services/comfy/workflows/flux3_klein_base_int8_t2i.json`: workflow activo.
