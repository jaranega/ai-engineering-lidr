"""Presidio `AnalyzerEngine` for Spanish text, without implicit network (design D11).

Presidio's default configuration loads an English spaCy model, which misses Hispanic
names ("Laura Fernández") silently. `build_analyzer` wires Presidio to a Spanish model
(`es_core_news_md` by default, installed by the `data` dependency group from a URL pinned
in `uv.lock`) and registers the domain recognizers.

Two sources of implicit network are closed here:

- **The spaCy model.** If it is not installed, Presidio would `spacy.cli.download` it.
  `build_analyzer` checks `spacy.util.is_package` first and raises
  `SpacyModelNotInstalledError` instead.
- **The public suffix list.** `EmailRecognizer` (active for `es`) validates domains with
  `tldextract.extract`, which downloads the list on first use and caches it on disk.
  The module-level extractor is replaced by one that only reads the snapshot bundled with
  `tldextract`: no network and no disk writes.

`log_decision_process` stays off: when on, Presidio logs the analyzed text.
"""

from functools import lru_cache

import spacy.util
import tldextract.tldextract
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import NlpEngineProvider

from app.ingestion.pii.recognizers import BudgetIdRecognizer, ClientCodeRecognizer

DEFAULT_SPACY_MODEL = "es_core_news_md"
ANALYZER_LANGUAGE = "es"


class SpacyModelNotInstalledError(RuntimeError):
    """The requested spaCy model is not installed; it is never downloaded at runtime."""

    def __init__(self, model: str) -> None:
        super().__init__(
            f"spaCy model {model!r} is not installed and is never downloaded at runtime. "
            f"'{DEFAULT_SPACY_MODEL}' comes with the `data` dependency group: run `uv sync` "
            "(or `uv sync --group data`); any other model must be added to the environment."
        )
        self.model = model


def build_analyzer(spacy_model: str = DEFAULT_SPACY_MODEL) -> AnalyzerEngine:
    """Return the Spanish Presidio analyzer for `spacy_model`, built once per model.

    Loading spaCy takes seconds and ~100 MB, and the analyzer is read-only once built, so
    it is cached per model name (`build_analyzer()` and `build_analyzer("es_core_news_md")`
    share the instance). Failures are not cached.

    Raises `SpacyModelNotInstalledError` if the model is not an installed package.
    """
    return _build_analyzer(spacy_model)


@lru_cache(maxsize=4)
def _build_analyzer(spacy_model: str) -> AnalyzerEngine:
    if not spacy.util.is_package(spacy_model):
        raise SpacyModelNotInstalledError(spacy_model)
    _use_bundled_suffix_list()
    provider = NlpEngineProvider(
        nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": ANALYZER_LANGUAGE, "model_name": spacy_model}],
        }
    )
    # Without `supported_languages`, Presidio defaults to `en` and loads an English model.
    analyzer = AnalyzerEngine(
        nlp_engine=provider.create_engine(),
        supported_languages=[ANALYZER_LANGUAGE],
        log_decision_process=False,
    )
    analyzer.registry.add_recognizer(BudgetIdRecognizer())
    analyzer.registry.add_recognizer(ClientCodeRecognizer())
    return analyzer


# Same cache controls as a plain `lru_cache` function (e.g. for tests).
build_analyzer.cache_clear = _build_analyzer.cache_clear  # type: ignore[attr-defined]
build_analyzer.cache_info = _build_analyzer.cache_info  # type: ignore[attr-defined]


def _use_bundled_suffix_list() -> None:
    """Make `tldextract.extract` use only the bundled public suffix list (no network)."""
    tldextract.tldextract.TLD_EXTRACTOR = tldextract.tldextract.TLDExtract(
        suffix_list_urls=(), cache_dir=None
    )
