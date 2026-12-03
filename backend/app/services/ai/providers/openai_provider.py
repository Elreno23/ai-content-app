from app.schemas.parsers.chapter_parser import ChapterStructure
from app.services.ai.base_ai import BaseAIProvider


class OpenIAProvider(BaseAIProvider):
    async def generate_chapter_structure(self, prompt: str) -> ChapterStructure:
        raise NotImplementedError

    async def generate_rolling_summary(self, prompt: str) -> str:
        raise NotImplementedError

    async def generate_image_prompt(
        self, beat_text: str, visual_context: dict, token_limit: int | None
    ) -> str:
        raise NotImplementedError
