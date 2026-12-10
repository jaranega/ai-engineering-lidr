"""data-catalog: Decisión de arquitectura CAG, híbrido o RAG."""

import subprocess
import sys
from dataclasses import replace

from app.ingestion.architecture import (
    GPT_4O_MINI,
    PROJECT_CORPUS,
    CAGViability,
    CorpusProfile,
    assess_cag_viability,
    main,
    recommend_architecture,
)
from tests.ingestion.support import REPO_ROOT

SMALL = CorpusProfile(
    name="pequeño",
    estimated_tokens=20_000,
    refresh_frequency_days=30,
    traceability_required=False,
    access_control_required=False,
)


def test_project_corpus_is_not_cag_viable_and_recommends_rag():
    """Scenario: Corpus del proyecto."""
    viability = assess_cag_viability(PROJECT_CORPUS, GPT_4O_MINI)
    assert not viability.viable
    assert {"context_window", "latency", "lost_in_the_middle"} <= set(
        viability.failing_constraints()
    )
    assert viability.cost_ok  # weekly refresh with prefix caching
    assert recommend_architecture(PROJECT_CORPUS, GPT_4O_MINI) == "RAG"


def test_small_stable_corpus_is_cag():
    """Scenario: Corpus pequeño y estable."""
    viability = assess_cag_viability(SMALL, GPT_4O_MINI)
    assert viability.viable and viability.failing_constraints() == []
    assert recommend_architecture(SMALL, GPT_4O_MINI) == "CAG"


def test_small_corpus_with_traceability_or_access_control_is_hybrid():
    """Scenario: Cabe pero exige trazabilidad."""
    assert recommend_architecture(replace(SMALL, traceability_required=True), GPT_4O_MINI) == (
        "Hybrid"
    )
    assert recommend_architecture(replace(SMALL, access_control_required=True), GPT_4O_MINI) == (
        "Hybrid"
    )


def test_context_window_uses_70_percent_of_the_window():
    """Requirement: `context_window_ok` es el 70 % de la ventana (límite inclusivo)."""
    at_limit = replace(SMALL, estimated_tokens=89_600)
    over = replace(SMALL, estimated_tokens=89_601)
    assert assess_cag_viability(at_limit, GPT_4O_MINI).context_window_ok
    assert not assess_cag_viability(over, GPT_4O_MINI).context_window_ok


def test_cost_needs_prefix_caching_and_a_week_of_stability():
    """Requirement: `cost_ok` = prefix caching y refresco de al menos 7 días."""
    no_cache = replace(GPT_4O_MINI, prefix_caching=False)
    assert not assess_cag_viability(SMALL, no_cache).cost_ok
    assert assess_cag_viability(replace(SMALL, refresh_frequency_days=7), GPT_4O_MINI).cost_ok
    assert not assess_cag_viability(replace(SMALL, refresh_frequency_days=6), GPT_4O_MINI).cost_ok


def test_latency_and_lost_in_the_middle_share_the_100k_budget():
    """Requirement: `latency_ok` y `lost_in_the_middle_ok` (corpus <= 100 000 tokens)."""
    big_window = replace(GPT_4O_MINI, context_window=1_000_000)
    at_limit = assess_cag_viability(replace(SMALL, estimated_tokens=100_000), big_window)
    over = assess_cag_viability(replace(SMALL, estimated_tokens=100_001), big_window)
    assert at_limit.latency_ok and at_limit.lost_in_the_middle_ok
    assert not over.latency_ok and not over.lost_in_the_middle_ok
    assert over.context_window_ok


def test_viable_is_the_conjunction_of_the_four_constraints():
    """Requirement: `viable` MUST ser la conjunción de las cuatro."""
    for index in range(4):
        flags = [True] * 4
        flags[index] = False
        viability = CAGViability(*flags)
        assert not viability.viable
        assert len(viability.failing_constraints()) == 1


def test_unstable_corpus_that_fits_goes_rag():
    """Requirement: `recommend_architecture` devuelve RAG en otro caso."""
    assert recommend_architecture(replace(SMALL, refresh_frequency_days=1), GPT_4O_MINI) == "RAG"


def test_cli_prints_the_project_diagnosis(capsys):
    """Requirement: CLI de `app.ingestion.architecture`."""
    assert main([]) == 0
    out = capsys.readouterr().out
    assert "250,000" in out and "gpt-4o-mini" in out and "128,000" in out
    assert "NOT viable" in out and "context_window" in out
    assert "Recommended architecture: RAG" in out
    assert main(["x"]) == 2


def test_cli_runs_with_python_dash_m_without_runpy_warning():
    """Design D14: `python -m` run of the architecture CLI."""
    result = subprocess.run(
        [sys.executable, "-m", "app.ingestion.architecture"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "RuntimeWarning" not in result.stderr
    assert "Recommended architecture: RAG" in result.stdout
