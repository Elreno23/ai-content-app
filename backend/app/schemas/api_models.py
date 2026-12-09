"""Contratos HTTP de la capa API (fase endpoints, DEC-043).

Nomenclatura: *In = entrada de petición, *Out = salida de respuesta.
Separados de los contratos LLM (schemas/parsers): el HTTP usa IDs y
estados, el LLM usa referencias por nombre con reglas propias.

Reglas aprobadas:
- *In: extra="forbid"; el backend asigna estados, numeración y timestamps.
- *Out: from_attributes; solo lectura para entidades append-only
  (Generation, Event) — la única mutación es vía endpoints de transición.
- GenerationOut no expone workflow_snapshot (JSONB grande; detalle interno).
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.parsers.planning_parser import ArcStructure, SeasonPlanStructure
from app.schemas.parsers.series_parser import SeriesDefinitionStructure


class StrictIn(BaseModel):
    """Entrada de petición: rechaza campos no declarados."""
    model_config = ConfigDict(extra="forbid")


class Out(BaseModel):
    """Salida de respuesta: se construye desde entidades SQLAlchemy."""
    model_config = ConfigDict(from_attributes=True)


# --- Series ---

class SeriesIn(StrictIn):
    name: str = Field(min_length=1, max_length=200)
    bible: dict | None = None
    max_chapters_per_season: int | None = Field(default=None, ge=1)


class SeriesIn(StrictIn):
    name: str = Field(min_length=1, max_length=200)
    bible: dict | None = None
    max_chapters_per_season: int | None = Field(default=None, ge=1)


class SeriesOut(Out):
    id: int
    name: str
    bible: dict | None
    max_chapters_per_season: int | None


class SeriesHintsIn(StrictIn):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    genre: str | None = Field(default=None, min_length=1, max_length=100)
    tone: str | None = Field(default=None, min_length=1, max_length=200)


class SeriesGenerateIn(StrictIn):
    """Entrada de generación de propuesta: brief opcional (DEC-045/049)."""
    brief: str | None = None
    hints: SeriesHintsIn | None = None


class SeriesApprovalIn(StrictIn):
    """Aprobación de una propuesta (DEC-049): la propuesta viaja desde el
    frontend y se revalida con series_parser antes de persistir nada."""
    definition: SeriesDefinitionStructure
    name: str | None = Field(default=None, min_length=1, max_length=200)
    max_chapters_per_season: int | None = Field(default=None, ge=1)


class SeriesProposalOut(SeriesDefinitionStructure):
    """Propuesta del LLM SIN estado: el frontend la retiene para revisión."""


class SeriesCreatedOut(BaseModel):
    """Resultado de POST /series/define: serie creada congelada + catálogo."""
    series: SeriesOut
    characters: list["CharacterOut"]
    locations: list["LocationOut"]


# --- Seasons ---

class SeasonIn(StrictIn):
    number: int | None = Field(default=None, ge=1)  # None = siguiente disponible
    title: str | None = Field(default=None, max_length=200)


class SeasonOut(Out):
    id: int
    series_id: int
    number: int
    title: str | None


# --- Planificación de temporada (PL-B1: solo el arco) ---

class SeasonPlanHintsIn(StrictIn):
    premise: str | None = Field(default=None, min_length=1, max_length=2000)
    climax: str | None = Field(default=None, min_length=1, max_length=2000)
    tone: str | None = Field(default=None, min_length=1, max_length=200)


class SeasonPlanGenerateIn(StrictIn):
    hints: SeasonPlanHintsIn | None = None


class SeasonArcOut(Out):
    premise: str
    climax: str
    resolution: str


class SeasonPlanProposalOut(SeasonPlanStructure):
    """Propuesta de arco SIN estado: el frontend la retiene."""


class SeasonPlanApprovalIn(StrictIn):
    plan: SeasonPlanStructure


class SeasonPlanOut(Out):
    season_id: int
    arc: SeasonArcOut


# --- Chapters ---

class ChapterIn(StrictIn):
    number: int | None = Field(default=None, ge=1)  # None = siguiente disponible
    title: str | None = Field(default=None, max_length=200)


class ChapterOut(Out):
    id: int
    season_id: int
    number: int
    title: str | None
    summary: str | None
    narrative_status: str
    visual_status: str


# --- Structure (solo lectura: la produce el pipeline LLM) ---

class BeatOut(Out):
    id: int
    scene_id: int
    number: int
    content: str


class SceneOut(Out):
    id: int
    chapter_id: int
    number: int
    title: str | None
    summary: str | None
    location_id: int | None


class SceneWithBeatsOut(SceneOut):
    beats: list[BeatOut]


class ChapterStructureOut(Out):
    id: int
    narrative_status: str
    visual_status: str
    title: str | None
    summary: str | None
    scenes: list[SceneWithBeatsOut]


# --- Catálogo ---

class CharacterIn(StrictIn):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    appearance_prompt: str | None = None


class CharacterOut(Out):
    id: int
    series_id: int
    name: str
    description: str | None
    appearance_prompt: str | None


class LocationIn(StrictIn):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    visual_prompt: str | None = None


class LocationOut(Out):
    id: int
    series_id: int
    name: str
    description: str | None
    visual_prompt: str | None


# --- Mundo (solo lectura) ---

class EventOut(Out):
    id: int
    chapter_id: int
    type: str
    description: str
    location_id: int | None


class WorldStateSnapshotOut(Out):
    chapter_id: int
    payload: dict


class RollingSummaryOut(Out):
    season_id: int
    summary: str


# --- Visual ---

class ShotIn(StrictIn):
    description: str | None = None  # None = descripción derivada del beat


class ShotOut(Out):
    id: int
    beat_id: int
    number: int
    description: str
    prompt_text: str | None


class DispatchIn(StrictIn):
    use_llm_prompt: bool = True


class GenerationOut(Out):
    id: int
    shot_id: int
    attempt_number: int
    status: str
    prompt_text: str
    prompt_id: str | None
    params: dict
    outputs: dict | None
    error_detail: str | None
    finished_at: datetime | None = None


# --- Resultados de flujo ---

class EventProposalOut(Out):
    """Propuesta de evento validada (DEC-052): la retiene el frontend hasta
    la aprobación narrativa; referencias por nombre, como el LLM las emite."""
    type: str
    description: str
    characters: list[str] = []
    location: str | None = None


class DevelopResultOut(Out):
    """Resultado de POST /chapters/{id}/develop."""
    proposals: list[EventProposalOut] = []


class ApproveNarrativeIn(StrictIn):
    """Propuestas de eventos retenidas por el frontend desde el develop."""
    proposals: list[EventProposalOut] = []


class ApproveNarrativeResultOut(Out):
    """Resultado de POST /chapters/{id}/approve-narrative."""
    events_created: int
    rolling_summary: str | None


class DevelopOutcome(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    chapter: ChapterOut
    result: DevelopResultOut


class ApproveOutcome(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    chapter: ChapterOut
    result: ApproveNarrativeResultOut


__all__ = [
    "SeriesIn", "SeriesOut",
    "SeriesHintsIn", "SeriesGenerateIn", "SeriesApprovalIn",
    "SeriesProposalOut", "SeriesCreatedOut",
    "SeasonIn", "SeasonOut",
    "ChapterIn", "ChapterOut", "ChapterStructureOut",
    "BeatOut", "SceneOut", "SceneWithBeatsOut",
    "CharacterIn", "CharacterOut", "LocationIn", "LocationOut",
    "EventOut", "WorldStateSnapshotOut", "RollingSummaryOut",
    "ShotIn", "ShotOut", "DispatchIn", "GenerationOut",
    "DevelopResultOut", "ApproveNarrativeResultOut", "EventProposalOut",
    "ApproveNarrativeIn",
    "DevelopOutcome", "ApproveOutcome",
]
