"""Structural chunker: one chunk per budget component (design D4, D5).

Each chunk's text starts with a contextual header taken from its parent budget, so a
component is understandable on its own. The client's name and country are never part of
the text; filterable fields go to `metadata`, which is not embedded. No size-based
splitting and no overlap: a component is the unit.

Tokens are counted with the tokenizer of the embedding model (`cl100k_base`), loaded
once per process from the copy bundled in the LiteLLM package, so it never downloads.
"""

import importlib.util
import os
from functools import lru_cache
from pathlib import Path

import tiktoken

from app.embedding_pipeline.schemas import EMBEDDING_MODEL, Budget, BudgetComponent, Chunk

# Inside the LiteLLM package; holds `cl100k_base` under tiktoken's cache key
# (9b5ad71b2ce5302211f9c61530b329a4922fc6a4, the SHA-1 of its download URL).
_LITELLM_TOKENIZERS_SUBDIR = ("litellm_core_utils", "tokenizers")

_TEXT_TEMPLATE = (
    "[Project: {project_summary}]\n"
    "[Client sector: {sector} | Year: {year} | Main tech: {main_technology}]\n"
    "\n"
    "Component: {name}\n"
    "Description: {description}\n"
    "Tech stack: {tech_stack}\n"
    "Complexity: {complexity}\n"
    "Estimated hours: {estimated_hours}"
)


def _bundled_bpe_dir() -> Path | None:
    """LiteLLM's bundled tokenizer folder, found without importing LiteLLM."""
    spec = importlib.util.find_spec("litellm")
    if spec is None or spec.origin is None:
        return None
    path = Path(spec.origin).parent.joinpath(*_LITELLM_TOKENIZERS_SUBDIR)
    return path if path.is_dir() else None


@lru_cache(maxsize=1)
def get_token_encoding() -> tiktoken.Encoding:
    """The embedding model's tokenizer, loaded once and without network.

    Points `TIKTOKEN_CACHE_DIR` at LiteLLM's bundled copy unless it is already set
    (LiteLLM itself sets the same path when it loads its encoding lazily). tiktoken
    checks the file's hash; if the file were missing it would try to download it, which
    the offline test of the suite catches.
    """
    bundled = _bundled_bpe_dir()
    if bundled is not None:
        os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(bundled))
    return tiktoken.encoding_for_model(EMBEDDING_MODEL)


class JSONStructuralChunker:
    """One chunk per component, in budget order and then component order."""

    def chunk(self, budgets: list[Budget]) -> list[Chunk]:
        return [
            self._chunk(budget, component) for budget in budgets for component in budget.components
        ]

    def _chunk(self, budget: Budget, component: BudgetComponent) -> Chunk:
        text = _TEXT_TEMPLATE.format(
            project_summary=budget.project_summary,
            sector=budget.client_metadata.sector,
            year=budget.year,
            main_technology=budget.main_technology,
            name=component.name,
            description=component.description,
            tech_stack=", ".join(component.tech_stack),
            complexity=component.complexity,
            estimated_hours=component.estimated_hours,
        )
        return Chunk(
            chunk_id=f"{budget.budget_id}::{component.component_id}",
            text=text,
            metadata={
                "budget_id": budget.budget_id,
                "component_id": component.component_id,
                "client_sector": budget.client_metadata.sector,
                "main_technology": budget.main_technology,
                "year": budget.year,
                "complexity": component.complexity,
                "estimated_hours": component.estimated_hours,
            },
            # `encode_ordinary`: same count as `encode` for any text `encode` accepts, but
            # it does not raise on client text that spells a special token.
            token_count=len(get_token_encoding().encode_ordinary(text)),
        )
