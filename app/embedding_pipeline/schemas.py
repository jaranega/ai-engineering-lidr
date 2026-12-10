"""Budget, chunk and ingestion models, plus the vector-contract constants (design D3).

Input models (`ClientMetadata`, `BudgetComponent`, `Budget`, `IngestRequest`) reject
unknown fields. Identifiers follow `^[A-Za-z0-9._-]+$`, so `::` can never appear inside
one and `{budget_id}::{component_id}` always splits unambiguously. Output models
(`Chunk`, `EmbeddedChunk`, `IngestStats`, `IngestResponse`) accept what the code builds.

The constants live here, not in `embedder.py`, so the chunker, the service and S08 can
import them without loading the SDK. They are not settings: changing the model or the
dimension means re-embedding the whole corpus.
"""

from collections import Counter
from collections.abc import Iterable
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIM = 1536
# Maximum input tokens per text accepted by the embedding model.
MAX_INPUT_TOKENS = 8191

IDENTIFIER_PATTERN = r"^[A-Za-z0-9._-]+$"

Identifier = Annotated[str, Field(min_length=1, pattern=IDENTIFIER_PATTERN)]
NonEmptyStr = Annotated[str, Field(min_length=1)]
Sector = Literal["finance", "ecommerce", "healthcare", "industrial"]
Complexity = Literal["low", "medium", "high"]


def _duplicates(values: Iterable[str]) -> list[str]:
    """Values that appear more than once, in first-appearance order."""
    counts = Counter(values)
    return [value for value, count in counts.items() if count > 1]


class ClientMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: NonEmptyStr
    sector: Sector
    country: Annotated[str, Field(pattern=r"^[A-Z]{2}$")]


class BudgetComponent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    component_id: Identifier
    name: NonEmptyStr
    description: str
    tech_stack: list[str]
    estimated_hours: Annotated[int, Field(ge=0)]
    complexity: Complexity
    dependencies: list[str] = Field(default_factory=list)


class Budget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    budget_id: Identifier
    client_metadata: ClientMetadata
    project_summary: NonEmptyStr
    main_technology: NonEmptyStr
    year: Annotated[int, Field(ge=2000, le=2100)]
    total_estimated_hours: Annotated[int, Field(ge=0)]
    components: list[BudgetComponent]

    @model_validator(mode="after")
    def _unique_component_ids(self) -> Self:
        # Ids are codes, not client content, so naming them in the error is safe.
        repeated = _duplicates(component.component_id for component in self.components)
        if repeated:
            raise ValueError(f"duplicate component_id: {', '.join(repeated)}")
        return self


class Chunk(BaseModel):
    """One budget component ready to embed; `metadata` is for filtering, not embedded."""

    chunk_id: str
    text: str
    metadata: dict[str, str | int]
    token_count: int


class EmbeddedChunk(Chunk):
    embedding: list[float]


class IngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    budgets: list[Budget] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_budget_ids(self) -> Self:
        repeated = _duplicates(budget.budget_id for budget in self.budgets)
        if repeated:
            raise ValueError(f"duplicate budget_id: {', '.join(repeated)}")
        return self


class IngestStats(BaseModel):
    total_budgets: int
    total_chunks: int
    total_tokens: int
    estimated_cost_usd: float


class IngestResponse(BaseModel):
    chunks: list[EmbeddedChunk]
    stats: IngestStats
