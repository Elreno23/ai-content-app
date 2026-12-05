import asyncio
import json
import logging

import pytest

from app.core import logging as obs


def test_json_formatter_includes_correlation_and_extras():
    obs.new_correlation_id()
    obs.bind_ids(chapter_id=42)
    formatter = obs._JsonFormatter()
    record = logging.LogRecord(
        "test.json", logging.INFO, "p", 1, "chapter.develop.finish", (), None
    )
    record.chapter_id = 42
    record.duration_ms = 15
    record.outcome = "ok"
    payload = json.loads(formatter.format(record))
    assert payload["event"] == "chapter.develop.finish"
    assert payload["chapter_id"] == 42
    assert payload["duration_ms"] == 15
    assert payload["outcome"] == "ok"
    assert payload["level"] == "INFO"
    assert payload["correlation_id"] == obs.correlation_id_ctx.get()


def test_log_op_logs_start_finish_and_duration(caplog):
    caplog.set_level(logging.DEBUG, logger="app.ops")
    logger = obs.get_logger("test.op")

    with obs.log_op("chapter.develop", chapter_id=7) as info:
        logger.info("inner")
        info.add(n_scenes=6, events_rejected=1)

    names = [r.getMessage() for r in caplog.records if r.name == "app.ops"]
    assert names[0] == "chapter.develop.start"
    assert names[-1] == "chapter.develop.finish"
    finish = [r for r in caplog.records if r.getMessage() == "chapter.develop.finish"][0]
    assert finish.duration_ms >= 0
    assert finish.n_scenes == 6
    assert finish.events_rejected == 1
    assert finish.outcome == "ok"


def test_log_op_error_logs_and_reraises(caplog):
    caplog.set_level(logging.DEBUG, logger="app.ops")
    with pytest.raises(ValueError):
        with obs.log_op("shot.dispatch", shot_id=3):
            raise ValueError("boom")
    error = [r for r in caplog.records if r.getMessage() == "shot.dispatch.error"][0]
    assert error.levelname == "ERROR"
    assert error.error == "ValueError"
    assert error.shot_id == 3


def test_correlation_generated_once_and_propagated():
    seen = []

    async def inner():
        seen.append(obs.correlation_id_ctx.get())
        seen.append(obs.correlation_id_ctx.get())

    with obs.log_op("chapter.develop", chapter_id=1):
        asyncio.run(inner())

    assert seen[0] == seen[1]  # la corrutina anidada comparte contexto
    assert seen[0] is not None


def test_build_handler_text_vs_json():
    text_handler = obs._build_handler("text")
    assert type(text_handler.formatter) is logging.Formatter
    json_handler = obs._build_handler("json")
    assert type(json_handler.formatter) is obs._JsonFormatter


def test_log_event_and_state_change(caplog):
    caplog.set_level(logging.DEBUG, logger="app.ops")
    obs.state_change("chapter", 5, "planned", "narrative_complete")
    obs.state_change("chapter", 5, "narrative_complete", "narrative_complete")
    events = [r.getMessage() for r in caplog.records if r.name == "app.ops"]
    assert events.count("state.change") == 1  # el segundo no cambia estado
    rec = [r for r in caplog.records if r.getMessage() == "state.change"][0]
    assert rec.from_state == "planned"
    assert rec.to_state == "narrative_complete"
    obs.validation_rejected(
        "character", "Fantasma", "personaje inexistente", chapter_id=1
    )
    rec2 = [r for r in caplog.records if r.getMessage() == "validation.rejected"][0]
    assert rec2.levelname == "WARNING"
    assert rec2.proposed_name == "Fantasma"
