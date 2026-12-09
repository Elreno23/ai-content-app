"""Tests del contrato de planificación de temporada (PL-B1)."""

import pytest
from pydantic import ValidationError

from app.schemas.parsers.planning_parser import SeasonPlanOutput

VALID_ARC = {
    "premise": "La temporada sigue la infiltración en la embajada y sus consecuencias.",
    "climax": "La agente descubre al traidor durante la cumbre diplomática.",
    "resolution": "La conspiración se expone pero la agente debe desaparecer.",
}


def wrap(arc: dict) -> dict:
    return {"season_plan": {"arc": arc}}


def test_valid_plan_parses():
    out = SeasonPlanOutput.model_validate(wrap(VALID_ARC))
    assert out.season_plan.arc.premise.startswith("La temporada")


def test_extra_fields_rejected():
    with pytest.raises(ValidationError):
        SeasonPlanOutput.model_validate(wrap({**VALID_ARC, "chapters": []}))


def test_missing_fields_rejected():
    with pytest.raises(ValidationError):
        SeasonPlanOutput.model_validate(
            wrap({"premise": VALID_ARC["premise"], "climax": VALID_ARC["climax"]})
        )


def test_min_lengths_enforced():
    with pytest.raises(ValidationError):
        SeasonPlanOutput.model_validate(wrap({**VALID_ARC, "climax": "corto"}))


def test_wrapper_required():
    with pytest.raises(ValidationError):
        SeasonPlanOutput.model_validate(VALID_ARC)
