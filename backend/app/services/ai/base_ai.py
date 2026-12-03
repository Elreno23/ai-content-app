from abc import ABC, abstractmethod

from app.schemas.parsers.chapter_parser import ChapterStructure


class BaseAIProvider(ABC):
    @abstractmethod
    async def generate_chapter_structure(self, prompt: str) -> ChapterStructure:
        """Genera la estructura completa de un capítulo (escenas + beats +
        propuestas de acontecimientos).

        Contrato: en éxito retorna ``ChapterStructure`` validada contra
        CHAPTER_SCHEMA (límites 4-6 escenas, 2-5 beats, numeración
        consecutiva, máximo 12 eventos). En fallo lanza ``LLMProviderError``
        o una subclase de la jerarquía en ``app.core.exceptions``. Nunca
        retorna valores de error.
        """
        raise NotImplementedError

    @abstractmethod
    async def generate_rolling_summary(self, prompt: str) -> str:
        """Genera el resumen rodante de la temporada.

        Contrato: en éxito retorna un texto no vacío (<= 2000 caracteres).
        En fallo lanza ``LLMProviderError`` o una subclase. Nunca retorna
        valores de error.
        """
        raise NotImplementedError

    @abstractmethod
    async def generate_image_prompt(
        self, beat_text: str, visual_context: dict, token_limit: int | None
    ) -> str:
        """Traduce un beat narrativo a un prompt de difusión en inglés.

        ``visual_context`` incluye apariencias de personajes y visual prompts
        de ubicaciones. ``token_limit`` (del workflow/text encoder) limita la
        salida: None = sin límite. En fallo lanza ``LLMProviderError`` o una
        subclase. Nunca retorna valores de error.
        """
        raise NotImplementedError
