"""CAG, Hybrid or RAG? The decision of article 1 of the module as code (design D5).

An offline CLI, not part of any request path: run it to reason about the corpus before
ingesting anything::

    uv run python -m app.ingestion.architecture

- `assess_cag_viability` derives the four CAG constraints (context window, cost, latency
  and lost-in-the-middle). `viable` is their AND: one red constraint rules CAG out.
- `recommend_architecture` weighs the four decision axes (volume, refresh frequency,
  traceability and access control) and returns `"CAG"`, `"Hybrid"` or `"RAG"`.

Fine-tuning is absent on purpose: it changes how a model answers, it neither adds data
nor solves traceability. The heuristics are pedagogical, not a calibrated cost model.
Standard library only.
"""

import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

Architecture = Literal["CAG", "Hybrid", "RAG"]

# A corpus fits CAG only if it leaves headroom in the window for instructions and output.
USABLE_WINDOW_FRACTION = 0.7
# Prefix caching only pays off if the corpus stays stable for at least a week.
CACHE_FRIENDLY_REFRESH_DAYS = 7
# Above this size latency and lost-in-the-middle bite: the model stops using the middle.
CENTER_RECALL_TOKEN_BUDGET = 100_000

USAGE = "usage: python -m app.ingestion.architecture"


@dataclass(frozen=True)
class CAGViability:
    """The four CAG constraints. `viable` is the AND of all four."""

    context_window_ok: bool  # does the whole corpus fit in the usable window?
    cost_ok: bool  # does prefix caching keep the per-turn cost affordable?
    latency_ok: bool  # does a full-corpus prompt stay under the latency SLO?
    lost_in_the_middle_ok: bool  # does the model still use the middle of the context?

    @property
    def viable(self) -> bool:
        return all(
            (self.context_window_ok, self.cost_ok, self.latency_ok, self.lost_in_the_middle_ok)
        )

    def failing_constraints(self) -> list[str]:
        """Names of the red constraints; empty if and only if `viable`."""
        checks = (
            ("context_window", self.context_window_ok),
            ("cost", self.cost_ok),
            ("latency", self.latency_ok),
            ("lost_in_the_middle", self.lost_in_the_middle_ok),
        )
        return [name for name, ok in checks if not ok]


@dataclass(frozen=True)
class CorpusProfile:
    name: str
    estimated_tokens: int
    refresh_frequency_days: float  # how often the data changes
    traceability_required: bool  # must answers cite their source?
    access_control_required: bool  # must content be filtered per user?


@dataclass(frozen=True)
class ModelProfile:
    name: str
    context_window: int  # tokens
    cost_per_1k_input: float  # USD; informative, no rule uses it
    prefix_caching: bool


def _fits_in_window(corpus: CorpusProfile, model: ModelProfile) -> bool:
    return corpus.estimated_tokens <= model.context_window * USABLE_WINDOW_FRACTION


def _cache_friendly(corpus: CorpusProfile) -> bool:
    return corpus.refresh_frequency_days >= CACHE_FRIENDLY_REFRESH_DAYS


def assess_cag_viability(corpus: CorpusProfile, model: ModelProfile) -> CAGViability:
    """Derive the four CAG constraints from the corpus and model profiles."""
    within_center = corpus.estimated_tokens <= CENTER_RECALL_TOKEN_BUDGET
    return CAGViability(
        context_window_ok=_fits_in_window(corpus, model),
        cost_ok=model.prefix_caching and _cache_friendly(corpus),
        latency_ok=within_center,
        lost_in_the_middle_ok=within_center,
    )


def recommend_architecture(corpus: CorpusProfile, model: ModelProfile) -> Architecture:
    """Recommend an architecture over the four decision axes.

    CAG cannot filter per user before the prompt nor point at the source of an answer
    (there is no retriever metadata to cite), so traceability or access control rule it
    out. A corpus that fits and is stable but needs either one goes Hybrid: CAG for the
    stable part, RAG for what must be cited or filtered.
    """
    fits = _fits_in_window(corpus, model)
    stable = _cache_friendly(corpus)
    if fits and stable and not (corpus.traceability_required or corpus.access_control_required):
        return "CAG"
    if fits and stable:
        return "Hybrid"
    return "RAG"


# The course project's corpus: budgets, transcripts, rate cards and addenda.
PROJECT_CORPUS = CorpusProfile(
    name="Proyecto 2",
    estimated_tokens=250_000,
    refresh_frequency_days=7,  # weekly commercial close
    traceability_required=True,  # legal requires citing the source
    access_control_required=True,  # confidential client information
)

# 128K context window; $0.15 per 1M input tokens, as in app/services/pricing.py
# (verified there on 2026-10-21 against the official OpenAI pricing page).
GPT_4O_MINI = ModelProfile(
    name="gpt-4o-mini",
    context_window=128_000,
    cost_per_1k_input=0.00015,
    prefix_caching=True,
)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args:
        print(USAGE, file=sys.stderr)
        return 2
    corpus, model = PROJECT_CORPUS, GPT_4O_MINI
    viability = assess_cag_viability(corpus, model)
    print(
        f"Corpus '{corpus.name}': {corpus.estimated_tokens:,} tokens, "
        f"refresh every {corpus.refresh_frequency_days:g} days, "
        f"traceability={corpus.traceability_required}, "
        f"access_control={corpus.access_control_required}"
    )
    print(
        f"Model '{model.name}': context window {model.context_window:,} tokens, "
        f"prefix_caching={model.prefix_caching}"
    )
    print()
    if viability.viable:
        print("CAG viability: viable (all four constraints green)")
    else:
        print("CAG viability: NOT viable")
        print(f"  Failing constraints: {', '.join(viability.failing_constraints())}")
    print(f"Recommended architecture: {recommend_architecture(corpus, model)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
