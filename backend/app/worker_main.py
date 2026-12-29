"""Entrypoint del worker independiente de ComfyUI (SPEC §8.3, W-06).

Proceso separado de FastAPI: ejecuta `process_pending()` en un ciclo periódico
hasta recibir SIGINT/SIGTERM. Cada tick usa una sesión nueva de SQLAlchemy y el
engine se cierra de forma ordenada en `finally`. Los errores de conexión de
PostgreSQL se registran y se reintentan en el siguiente tick; el resto de
errores se propaga.
"""

import asyncio
import logging
import signal

from sqlalchemy.exc import InterfaceError, OperationalError

from app.core.config import get_settings
from app.core.logging import log_event, setup_logging
from app.db.connection import async_engine, async_session_maker
from app.dependencies import get_comfy_bridge
from app.worker import process_pending

logger = logging.getLogger(__name__)


async def run_worker_loop(
    session_maker,
    bridge,
    poll_interval_seconds: int,
    poll_abandon_seconds: int,
    stop_event: asyncio.Event,
) -> None:
    """Ejecuta ticks de `process_pending()` hasta que `stop_event` esté activo.

    - Cada tick abre y cierra su propia sesión (`async with`).
    - `OperationalError`/`InterfaceError` (conexión PostgreSQL) se registran
      como `worker.tick_error` y no abortan el bucle: el siguiente tick usa
      una sesión nueva.
    - El resto de excepciones se propaga.
    - La espera entre ticks termina de inmediato si llega la parada; un tick
      en curso no se cancela.
    """
    while not stop_event.is_set():
        try:
            async with session_maker() as session:
                await process_pending(session, bridge, poll_abandon_seconds)
        except (OperationalError, InterfaceError) as exc:
            log_event(
                "worker.tick_error",
                level=logging.ERROR,
                error=type(exc).__name__,
                error_msg=str(exc)[:200],
            )
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=poll_interval_seconds)
        except asyncio.TimeoutError:
            pass


def _install_signal_handlers(stop_event: asyncio.Event) -> None:
    """Activa `stop_event` con SIGINT/SIGTERM de forma multiplataforma."""
    loop = asyncio.get_running_loop()

    def _request_stop(signum, frame) -> None:
        loop.call_soon_threadsafe(stop_event.set)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except (NotImplementedError, RuntimeError):
            try:
                signal.signal(sig, _request_stop)
            except (ValueError, OSError):
                pass


async def _run_worker() -> None:
    """Ciclo de vida del proceso: configuración, señales, bucle y disposición."""
    settings = get_settings()
    stop_event = asyncio.Event()
    _install_signal_handlers(stop_event)
    try:
        bridge = get_comfy_bridge()
        await run_worker_loop(
            session_maker=async_session_maker,
            bridge=bridge,
            poll_interval_seconds=settings.poll_interval_seconds,
            poll_abandon_seconds=settings.poll_abandon_seconds,
            stop_event=stop_event,
        )
    finally:
        await async_engine.dispose()


def main() -> None:
    setup_logging()
    asyncio.run(_run_worker())


if __name__ == "__main__":
    main()
