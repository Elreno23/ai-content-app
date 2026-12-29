"""Tests del entrypoint independiente del worker (W-06)."""

import asyncio
import logging
import signal
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import InterfaceError, OperationalError, ProgrammingError

from app import worker_main


class FakeSession:
    def __init__(self, events):
        self.events = events
        self.closed = False

    async def __aenter__(self):
        self.events.append("session_open")
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self.closed = True
        self.events.append("session_close")
        return False


class FakeSessionMaker:
    def __init__(self, events):
        self.events = events
        self.sessions = []

    def __call__(self):
        session = FakeSession(self.events)
        self.sessions.append(session)
        return session


class FakeEngine:
    def __init__(self):
        self.dispose_calls = 0

    async def dispose(self):
        self.dispose_calls += 1


def test_run_worker_loop_runs_ticks_and_closes_each_session(monkeypatch):
    async def body():
        events = []
        maker = FakeSessionMaker(events)
        bridge = object()
        stop_event = asyncio.Event()
        calls = []

        async def fake_process_pending(session, br, poll_abandon_seconds):
            calls.append((session, br, poll_abandon_seconds))
            if len(calls) == 3:
                stop_event.set()
            return {}

        monkeypatch.setattr(worker_main, "process_pending", fake_process_pending)
        await worker_main.run_worker_loop(
            session_maker=maker,
            bridge=bridge,
            poll_interval_seconds=0.001,
            poll_abandon_seconds=3600,
            stop_event=stop_event,
        )

        assert len(calls) == 3
        assert [call[1] for call in calls] == [bridge, bridge, bridge]
        assert [call[2] for call in calls] == [3600, 3600, 3600]
        assert len(maker.sessions) == 3
        assert all(session.closed for session in maker.sessions)
        assert len({id(call[0]) for call in calls}) == 3
        assert events.count("session_close") == 3

    asyncio.run(body())


def test_run_worker_loop_does_not_start_ticks_when_already_stopped(monkeypatch):
    async def body():
        maker = FakeSessionMaker([])
        stop_event = asyncio.Event()
        stop_event.set()
        calls = []

        async def fake_process_pending(*args, **kwargs):
            calls.append(args)

        monkeypatch.setattr(worker_main, "process_pending", fake_process_pending)
        await worker_main.run_worker_loop(
            session_maker=maker,
            bridge=object(),
            poll_interval_seconds=0.001,
            poll_abandon_seconds=3600,
            stop_event=stop_event,
        )

        assert calls == []
        assert maker.sessions == []

    asyncio.run(body())


@pytest.mark.parametrize(
    "error_cls",
    [OperationalError, InterfaceError],
    ids=["operational", "interface"],
)
def test_run_worker_loop_recovers_from_postgres_connection_error(
    monkeypatch, caplog, error_cls
):
    caplog.set_level(logging.ERROR, logger="app.ops")

    async def body():
        events = []
        maker = FakeSessionMaker(events)
        stop_event = asyncio.Event()
        calls = []
        error = error_cls("SELECT 1", {}, Exception("connection lost"))

        async def fake_process_pending(session, br, poll_abandon_seconds):
            calls.append(session)
            if len(calls) == 1:
                raise error
            stop_event.set()
            return {}

        monkeypatch.setattr(worker_main, "process_pending", fake_process_pending)
        await worker_main.run_worker_loop(
            session_maker=maker,
            bridge=object(),
            poll_interval_seconds=0.001,
            poll_abandon_seconds=3600,
            stop_event=stop_event,
        )

        assert len(calls) == 2
        assert len(maker.sessions) == 2
        assert all(session.closed for session in maker.sessions)
        assert calls[0] is not calls[1]
        return error

    error = asyncio.run(body())
    records = [r for r in caplog.records if r.getMessage() == "worker.tick_error"]
    assert len(records) == 1
    record = records[0]
    assert record.levelname == "ERROR"
    assert record.error == error_cls.__name__
    assert record.error_msg == str(error)[:200]


def test_run_worker_loop_propagates_non_connection_sqlalchemy_error(monkeypatch):
    async def body():
        events = []
        maker = FakeSessionMaker(events)
        stop_event = asyncio.Event()
        error = ProgrammingError("SELECT ...", {}, Exception("bad sql"))

        async def fake_process_pending(session, br, poll_abandon_seconds):
            raise error

        monkeypatch.setattr(worker_main, "process_pending", fake_process_pending)
        with pytest.raises(ProgrammingError):
            await worker_main.run_worker_loop(
                session_maker=maker,
                bridge=object(),
                poll_interval_seconds=0.001,
                poll_abandon_seconds=3600,
                stop_event=stop_event,
            )

        assert len(maker.sessions) == 1
        assert maker.sessions[0].closed is True
        assert not stop_event.is_set()

    asyncio.run(body())


def test_run_worker_loop_propagates_unexpected_errors(monkeypatch):
    async def body():
        events = []
        maker = FakeSessionMaker(events)
        stop_event = asyncio.Event()

        async def fake_process_pending(session, br, poll_abandon_seconds):
            raise RuntimeError("fallo inesperado")

        monkeypatch.setattr(worker_main, "process_pending", fake_process_pending)
        with pytest.raises(RuntimeError):
            await worker_main.run_worker_loop(
                session_maker=maker,
                bridge=object(),
                poll_interval_seconds=0.001,
                poll_abandon_seconds=3600,
                stop_event=stop_event,
            )

        assert len(maker.sessions) == 1
        assert maker.sessions[0].closed is True

    asyncio.run(body())


def test_run_worker_loop_interrupts_wait_on_stop_during_interval(monkeypatch):
    async def body():
        events = []
        maker = FakeSessionMaker(events)
        stop_event = asyncio.Event()

        async def fake_process_pending(session, br, poll_abandon_seconds):
            return {}

        monkeypatch.setattr(worker_main, "process_pending", fake_process_pending)
        loop = asyncio.get_running_loop()
        loop.call_later(0.02, stop_event.set)
        start = loop.time()
        await asyncio.wait_for(
            worker_main.run_worker_loop(
                session_maker=maker,
                bridge=object(),
                poll_interval_seconds=3600,
                poll_abandon_seconds=3600,
                stop_event=stop_event,
            ),
            timeout=2,
        )

        assert loop.time() - start < 2
        assert len(maker.sessions) == 1
        assert maker.sessions[0].closed is True

    asyncio.run(body())


def test_install_signal_handlers_uses_loop_add_signal_handler(monkeypatch):
    async def body():
        loop = asyncio.get_running_loop()
        installed = {}

        def fake_add_signal_handler(sig, callback, *args):
            installed[sig] = (callback, args)

        monkeypatch.setattr(loop, "add_signal_handler", fake_add_signal_handler)
        stop_event = asyncio.Event()
        worker_main._install_signal_handlers(stop_event)

        assert set(installed) == {signal.SIGINT, signal.SIGTERM}
        callback, args = installed[signal.SIGINT]
        callback(*args)
        assert stop_event.is_set()

    asyncio.run(body())


def test_install_signal_handlers_falls_back_to_signal_signal(monkeypatch):
    async def body():
        loop = asyncio.get_running_loop()

        def unsupported(sig, callback, *args):
            raise NotImplementedError

        registered = {}

        def fake_signal(sig, handler):
            registered[sig] = handler
            return handler

        monkeypatch.setattr(loop, "add_signal_handler", unsupported)
        monkeypatch.setattr(worker_main.signal, "signal", fake_signal)
        stop_event = asyncio.Event()
        worker_main._install_signal_handlers(stop_event)

        assert set(registered) == {signal.SIGINT, signal.SIGTERM}
        registered[signal.SIGINT](signal.SIGINT, None)
        await asyncio.sleep(0)
        assert stop_event.is_set()

    asyncio.run(body())


def test_run_worker_disposes_engine_and_passes_settings(monkeypatch):
    async def body():
        settings = SimpleNamespace(poll_interval_seconds=17, poll_abandon_seconds=1234)
        bridge = object()
        session_maker = object()
        captured = {}
        signal_events = []

        async def fake_loop(**kwargs):
            captured.update(kwargs)

        monkeypatch.setattr(worker_main, "get_settings", lambda: settings)
        monkeypatch.setattr(worker_main, "get_comfy_bridge", lambda: bridge)
        monkeypatch.setattr(worker_main, "async_session_maker", session_maker)
        monkeypatch.setattr(worker_main, "run_worker_loop", fake_loop)
        monkeypatch.setattr(
            worker_main,
            "_install_signal_handlers",
            lambda event: signal_events.append(event),
        )
        engine = FakeEngine()
        monkeypatch.setattr(worker_main, "async_engine", engine)
        await worker_main._run_worker()

        assert engine.dispose_calls == 1
        assert signal_events == [captured["stop_event"]]
        assert captured["session_maker"] is session_maker
        assert captured["bridge"] is bridge
        assert captured["poll_interval_seconds"] == 17
        assert captured["poll_abandon_seconds"] == 1234
        assert isinstance(captured["stop_event"], asyncio.Event)

    asyncio.run(body())


def test_run_worker_disposes_engine_on_error(monkeypatch):
    async def body():
        settings = SimpleNamespace(poll_interval_seconds=1, poll_abandon_seconds=2)

        async def failing_loop(**kwargs):
            raise RuntimeError("boom")

        engine = FakeEngine()
        monkeypatch.setattr(worker_main, "get_settings", lambda: settings)
        monkeypatch.setattr(worker_main, "get_comfy_bridge", lambda: object())
        monkeypatch.setattr(worker_main, "run_worker_loop", failing_loop)
        monkeypatch.setattr(worker_main, "_install_signal_handlers", lambda event: None)
        monkeypatch.setattr(worker_main, "async_engine", engine)

        with pytest.raises(RuntimeError):
            await worker_main._run_worker()

        assert engine.dispose_calls == 1

    asyncio.run(body())


def test_main_sets_up_logging_and_runs_worker(monkeypatch):
    calls = []

    monkeypatch.setattr(worker_main, "setup_logging", lambda: calls.append("logging"))

    async def fake_run_worker():
        calls.append("run")

    monkeypatch.setattr(worker_main, "_run_worker", fake_run_worker)
    worker_main.main()
    assert calls == ["logging", "run"]
