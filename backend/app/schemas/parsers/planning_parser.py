"""Contrato de salida del LLM para la planificación de temporada (PL-B1).

La planificación es EXCLUSIVAMENTE el arco narrativo (DEC-053): premise,
climax y resolution. Sin lista de capítulos — los títulos y números los
decide el LLM en el desarrollo dinámico de cada capítulo.
"""

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ArcStructure(StrictModel):
    premise: str = Field(min_length=20, max_length=2000)
    climax: str = Field(min_length=20, max_length=2000)
    resolution: str = Field(min_length=20, max_length=2000)


class SeasonPlanStructure(StrictModel):
    arc: ArcStructure


class SeasonPlanOutput(StrictModel):
    """Envoltorio que el LLM debe devolver: {"season_plan": {...}}."""

    season_plan: SeasonPlanStructure
