"""Tests del contrato de definición de serie (PL-A1)."""

import pytest
from pydantic import ValidationError

from app.schemas.parsers.series_parser import (
    SeriesDefinitionOutput,
)

VALID_CHAR = {
    "name": "Ana",
    "description": "Protagonista, detective con un pasado turbio.",
    "appearance_prompt": "woman detective, trench coat, dramatic lighting",
}

VALID_PAYLOAD = {
    "title": "Operación Medianoche",
    "premise": "Una agente debe infiltrarse en una embajada bajo amenaza.",
    "genre": "thriller de espionaje",
    "tone": "tenso y realista",
    "universe": "Europa del Este contemporánea, posguerra fría, servicios de inteligencia.",
    "central_conflict": "La agente descubre una conspiración interna en su propia agencia.",
    "narrative_direction": "Cada capítulo revela una capa del complot interno.",
    "endgame": "La agente expone la conspiración al precio de su propia identidad.",
    "main_characters": [VALID_CHAR],
    "main_locations": [
        {
            "name": "Embajada",
            "description": "Sede diplomática con dobles fondos y pasillos vigilados.",
            "visual_prompt": "embassy building, night, dramatic lighting",
        }
    ],
}


def wrap(payload: dict) -> dict:
    return {"series_definition": payload}


def test_valid_definition_parses():
    out = SeriesDefinitionOutput.model_validate(wrap(VALID_PAYLOAD))
    d = out.series_definition
    assert d.title == "Operación Medianoche"
    assert len(d.main_characters) == 1
    assert len(d.main_locations) == 1


def test_extra_fields_rejected():
    bad = {**VALID_PAYLOAD, "rating": "PG-13"}
    with pytest.raises(ValidationError):
        SeriesDefinitionOutput.model_validate(wrap(bad))


def test_min_lengths_enforced():
    bad = {**VALID_PAYLOAD, "premise": "corta"}
    with pytest.raises(ValidationError):
        SeriesDefinitionOutput.model_validate(wrap(bad))


def test_wrapper_required():
    with pytest.raises(ValidationError):
        SeriesDefinitionOutput.model_validate(VALID_PAYLOAD)


def test_duplicate_character_names_rejected():
    bad = {**VALID_PAYLOAD, "main_characters": [VALID_CHAR, dict(VALID_CHAR)]}
    with pytest.raises(ValidationError, match="nombres duplicados"):
        SeriesDefinitionOutput.model_validate(wrap(bad))


def test_duplicate_location_names_rejected():
    bad = {
        **VALID_PAYLOAD,
        "main_locations": [
            dict(VALID_PAYLOAD["main_locations"][0]),
            dict(VALID_PAYLOAD["main_locations"][0]),
        ],
    }
    with pytest.raises(ValidationError, match="nombres duplicados"):
        SeriesDefinitionOutput.model_validate(wrap(bad))


def test_case_insensitive_duplicates_rejected():
    other = dict(VALID_CHAR, name="ANA")
    bad = {**VALID_PAYLOAD, "main_characters": [VALID_CHAR, other]}
    with pytest.raises(ValidationError, match="nombres duplicados"):
        SeriesDefinitionOutput.model_validate(wrap(bad))


def test_max_characters_enforced():
    bad = {
        **VALID_PAYLOAD,
        "main_characters": [dict(VALID_CHAR, name=f"Char{i}") for i in range(13)],
    }
    with pytest.raises(ValidationError):
        SeriesDefinitionOutput.model_validate(wrap(bad))
