"""Contrato de salida del LLM para la definición de serie (PL-A1).

Reglas aprobadas: entrada opcional (brief) y generación desde cero (DEC-045);
el desenlace global se define en la definición (OPEN-10); los personajes
principales y ubicaciones van en el contrato y solo se materializan como filas
al aprobar la versión (OPEN-14). Nombres de personajes/ubicaciones únicos
case-insensitive dentro de la definición.
"""

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_MAIN_CHARACTERS = 12
MAX_MAIN_LOCATIONS = 12


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CharacterDef(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=20, max_length=1000)
    appearance_prompt: str = Field(min_length=20, max_length=500)


class LocationDef(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=20, max_length=1000)
    visual_prompt: str = Field(min_length=20, max_length=500)


class SeriesDefinitionStructure(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    premise: str = Field(min_length=20, max_length=2000)
    genre: str | None = Field(default=None, min_length=1, max_length=100)
    tone: str | None = Field(default=None, min_length=1, max_length=200)
    universe: str = Field(min_length=20, max_length=2000)
    central_conflict: str = Field(min_length=20, max_length=2000)
    narrative_direction: str = Field(min_length=20, max_length=2000)
    endgame: str = Field(min_length=20, max_length=2000)
    main_characters: list[CharacterDef] = Field(
        min_length=1, max_length=MAX_MAIN_CHARACTERS
    )
    main_locations: list[LocationDef] = Field(
        default_factory=list, max_length=MAX_MAIN_LOCATIONS
    )

    @model_validator(mode="after")
    def check_unique_names(self) -> "SeriesDefinitionStructure":
        char_names = [c.name.strip().lower() for c in self.main_characters]
        if len(char_names) != len(set(char_names)):
            raise ValueError("main_characters: nombres duplicados dentro de la definición")
        loc_names = [l.name.strip().lower() for l in self.main_locations]
        if len(loc_names) != len(set(loc_names)):
            raise ValueError("main_locations: nombres duplicados dentro de la definición")
        return self


class SeriesDefinitionOutput(StrictModel):
    """Envoltorio que el LLM debe devolver: {"series_definition": {...}}."""

    series_definition: SeriesDefinitionStructure
