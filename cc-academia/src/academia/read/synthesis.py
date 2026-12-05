"""Cross-paper synthesis — compare and theme across PaperCards."""

from __future__ import annotations

from academia.read.language import language_instruction
from academia.read.models import PaperCard

_SYNTHESIS_SYSTEM = """\
You are a research synthesizer. Compare the provided paper summaries and identify:
1. Common themes and patterns across papers
2. Contradictions or disagreements between papers
3. Gaps — what important questions remain unaddressed

Write a concise synthesis (3-5 paragraphs). Be specific; reference individual papers by title."""


def compare_papers(
    cards: list[PaperCard], model_spec: str | None = None, language: str = "en"
) -> str:
    """Identify themes, contradictions, and gaps across a set of papers.

    Args:
        cards: List of PaperCard objects from deep reading.
        model_spec: Optional model key (defaults to 'gemini-2.5-flash').
        language: Output language (BCP 47 tag, default "en").

    Returns:
        A synthesis string in natural language.
    """
    if not cards:
        return "No papers to compare."

    summaries: list[str] = []
    for i, card in enumerate(cards, 1):
        title = card.title or f"Paper {i}"
        core = "; ".join(card.technical_core) if card.technical_core else "N/A"
        limitations = "; ".join(card.limitations) if card.limitations else "none noted"
        summaries.append(
            f"[{i}] {title}\n"
            f"    Summary: {card.one_sentence}\n"
            f"    Technical core: {core}\n"
            f"    Limitations: {limitations}"
        )

    prompt = "## Paper Summaries\n\n" + "\n\n".join(summaries)
    model_key = model_spec or "gemini-2.5-flash"
    from academia.core.ai import chat_structured

    result = chat_structured(
        model_key, system=_SYNTHESIS_SYSTEM + language_instruction(language), prompt=prompt
    )
    return result or "Synthesis failed."
