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
