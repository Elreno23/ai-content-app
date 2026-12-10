"""Observabilidad central de ai-content (fase de logging estructurado).

- JSON por defecto; texto legible configurable con LOG_FORMAT=text.
- Nivel configurable con LOG_LEVEL (default INFO).
- Correlación por contextvars: correlation_id (uuid por operación raíz),
  chapter_id / season_id / shot_id / generation_id cuando se conocen.
- Sin payloads completos: solo identificadores, longitudes, estados, errores.
"""

import contextvars
import json
import logging
import os
import time
import uuid
from contextlib import contextmanager

correlation_id_ctx: contextvars.ContextVar = contextvars.ContextVar("correlation_id", default=None)
chapter_id_ctx: contextvars.ContextVar = contextvars.ContextVar("chapter_id", default=None)
season_id_ctx: contextvars.ContextVar = contextvars.ContextVar("season_id", default=None)
shot_id_ctx: contextvars.ContextVar = contextvars.ContextVar("shot_id", default=None)
generation_id_ctx: contextvars.ContextVar = contextvars.ContextVar("generation_id", default=None)

RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


def new_correlation_id() -> str:
    cid = uuid.uuid4().hex[:12]
    correlation_id_ctx.set(cid)
    return cid


def bind_ids(**ids) -> None:
    """Propaga identificadores de negocio al contexto de la corrutina actual."""
    for key, value in ids.items():
        if value is not None:
            var = {
                "chapter_id": chapter_id_ctx,
                "season_id": season_id_ctx,
                "shot_id": shot_id_ctx,
                "generation_id": generation_id_ctx,
            }.get(key)
            if var is not None:
                var.set(value)


def reset_context() -> None:
    """Limpia el contexto de correlación de la tarea actual.

    Usado por el middleware HTTP al cerrar la petición para que ningún id
    contamine la tarea siguiente que reutilice el mismo contexto.
    """
    correlation_id_ctx.set(None)
    chapter_id_ctx.set(None)
    season_id_ctx.set(None)
    shot_id_ctx.set(None)
    generation_id_ctx.set(None)


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in RESERVED and not key.startswith("_"):
                payload[key] = value
        for name, var in (
            ("correlation_id", correlation_id_ctx),
            ("chapter_id", chapter_id_ctx),
            ("season_id", season_id_ctx),
            ("shot_id", shot_id_ctx),
            ("generation_id", generation_id_ctx),
        ):
            value = var.get()
            if value is not None and name not in payload:
                payload[name] = value
        if record.exc_info:
            payload["error"] = record.exc_info[0].__name__
            payload["error_msg"] = str(record.exc_info[1])[:200]
        return json.dumps(payload, ensure_ascii=False, default=str)


class _OpInfo:
    """Campos adicionales para el registro de cierre de una operación."""

    def __init__(self) -> None:
        self.fields: dict = {}

    def add(self, **fields) -> None:
        self.fields.update(fields)


def _build_handler(fmt: str) -> logging.Handler:
    handler = logging.StreamHandler()
    if fmt == "text":
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    else:
        handler.setFormatter(_JsonFormatter())
    return handler


def setup_logging(force: bool = False) -> None:
    """Configura el handler raíz según LOG_FORMAT (json|text) y LOG_LEVEL.

    Bajo pytest no se toca el logging raíz (los tests usan caplog), salvo
    force=True.
    """
    if "pytest" in sys_modules() and not force:
        return
    fmt = os.getenv("LOG_FORMAT", "json").lower()
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
    root.addHandler(_build_handler(fmt))
    root.setLevel(getattr(logging, level, logging.INFO))


def sys_modules():
    import sys

    return sys.modules


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


@contextmanager
def log_op(op: str, level: int = logging.INFO, **ids):
    """Context manager para operaciones de negocio y llamadas externas.

    Registra {op}.start / {op}.finish (con duración y campos añadidos via
    op.add) / {op}.error (nivel ERROR, con tipo de excepción) y genera o
    propaga el correlation_id. Los ids pasados se propagan por contextvars.
    """
    info = _OpInfo()
    corr = correlation_id_ctx.get()
    if corr is None:
        corr = new_correlation_id()
    bind_ids(**ids)
    logger = logging.getLogger("app.ops")
    start = time.perf_counter()
    logger.log(
        level,
        f"{op}.start",
        extra={
            "op": op,
            "correlation_id": corr,
            **ids,
        },
    )
    try:
        yield info
    except Exception as e:
        logger.log(
            logging.ERROR,
            f"{op}.error",
            extra={
                "op": op,
                "correlation_id": corr,
                **ids,
                "duration_ms": int((time.perf_counter() - start) * 1000),
                "outcome": "error",
                "error": type(e).__name__,
                "error_msg": str(e)[:200],
            },
            exc_info=True,
        )
        raise
    else:
        logger.log(
            level,
            f"{op}.finish",
            extra={
                "op": op,
                "correlation_id": corr,
                **ids,
                "duration_ms": int((time.perf_counter() - start) * 1000),
                "outcome": "ok",
                **info.fields,
            },
        )


def log_event(event: str, level: int = logging.INFO, **fields) -> None:
    """Evento puntual (cambios de estado, transacciones, validaciones)."""
    logging.getLogger("app.ops").log(level, event, extra=fields)


def state_change(entity: str, entity_id: int, from_state: str, to_state: str, **fields) -> None:
    """Cambio de estado del ciclo de vida (solo si hay cambio real)."""
    if from_state == to_state:
        return
    log_event(
        "state.change",
        entity=entity,
        entity_id=entity_id,
        from_state=from_state,
        to_state=to_state,
        **fields,
    )


def validation_rejected(kind: str, name: str, reason: str, **ids) -> None:
    """Propuesta del LLM rechazada en validación (sin fila persistida).

    Nota: 'name' es un campo reservado de LogRecord, por lo que se registra
    como 'proposed_name'.
    """
    log_event(
        "validation.rejected",
        level=logging.WARNING,
        kind=kind,
        proposed_name=name,
        reason=reason,
        **ids,
    )


def tx_commit(entity: str, entity_id: int, op: str, **fields) -> None:
    log_event("tx.commit", entity=entity, entity_id=entity_id, op=op, **fields)


def tx_rollback(entity: str, entity_id: int, op: str, error: str, **fields) -> None:
    log_event(
        "tx.rollback",
        level=logging.ERROR,
        entity=entity,
        entity_id=entity_id,
        op=op,
        error=error,
        **fields,
    )
