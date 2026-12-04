"""Utilidades compartidas de prompts de imagen (H3.4).

Punto único del truncado por límite de tokens del workflow/text encoder
(decisión de desacoplamiento DEC-035): VisualService trunca tanto el prompt
generado por el LLM como el fallback determinista antes de enviar a ComfyUI.
"""


def truncate_by_commas(prompt: str, token_limit: int | None) -> str:
    """Recorta por límites de coma hasta una estimación <= token_limit.

    Estimación de tokens: ~1.3 por palabra (no usa el tokenizer real de CLIP).
    Conserva los primeros fragmentos completos separados por comas.
    """
    if token_limit is None:
        return prompt
    words = prompt.split()
    if int(len(words) * 1.3) <= token_limit:
        return prompt
    kept: list[str] = []
    count = 0.0
    for part in prompt.split(", "):
        part_words = len(part.split())
        if count + part_words * 1.3 > token_limit and kept:
            break
        kept.append(part)
        count += part_words * 1.3
    return ", ".join(kept).rstrip(", ")
