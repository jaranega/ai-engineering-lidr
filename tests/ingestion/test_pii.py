"""pii-pseudonymization: recognizers, mapping store, pseudonymizer, analyzer and demo."""

import re

import pytest
from presidio_analyzer import RecognizerResult

from app.ingestion.pii import (
    DEFAULT_ENTITIES,
    BudgetIdRecognizer,
    ClientCodeRecognizer,
    ConsistentPseudonymizer,
    InMemoryMappingStore,
    MappingStore,
    PseudonymPoolExhaustedError,
    SpacyModelNotInstalledError,
    build_analyzer,
)
from app.ingestion.pii import pseudonymizer as pseudonymizer_module
from app.ingestion.pii.mapping_store import MAX_PSEUDONYM_ATTEMPTS
from app.ingestion.pii.recognizers import DOMAIN_ID_ENTITIES
from tests.ingestion.support import BETANORTE, load_script

SALT = "unit-test-salt"


# --- Fake analyzer (scripted results, filtered by the requested entities like Presidio) ---


class FakeAnalyzer:
    def __init__(self, *results: tuple[str, str, float] | tuple[str, str]):
        """Each result is `(entity_type, substring[, score])`, located in the analyzed text."""
        self._specs = results
        self.calls: list[dict] = []

    def analyze(self, *, text, language, entities=None):
        self.calls.append({"text": text, "language": language, "entities": entities})
        found = []
        for entity, needle, *score in self._specs:
            start = 0
            while (index := text.find(needle, start)) != -1:
                found.append(
                    RecognizerResult(
                        entity, index, index + len(needle), score[0] if score else 0.85
                    )
                )
                start = index + len(needle)
        return [r for r in found if entities is None or r.entity_type in entities]


def pseudonymizer(analyzer, store=None, salt=SALT):
    return ConsistentPseudonymizer(
        analyzer=analyzer,
        mapping_store=store if store is not None else InMemoryMappingStore(),
        salt=salt,
    )


class RegionAnalyzer:
    """Answers depend on the analyzed region: `rules` maps its exact text to its spans.

    Each span is `(entity_type, substring[, score])`, located in the region text. A region
    without a rule finds nothing, so a re-analysis is only seen if the code really asks.
    """

    def __init__(self, rules: dict[str, list[tuple]]):
        self._rules = rules
        self.calls: list[dict] = []

    def analyze(self, *, text, language, entities=None):
        self.calls.append({"text": text, "language": language, "entities": entities})
        found = []
        for entity, needle, *score in self._rules.get(text, []):
            index = text.index(needle)
            found.append(
                RecognizerResult(entity, index, index + len(needle), score[0] if score else 0.85)
            )
        return [r for r in found if entities is None or r.entity_type in entities]

    @property
    def texts(self) -> list[str]:
        return [call["text"] for call in self.calls]


class ColonAnalyzer:
    """Returns the whole region as `PERSON` whenever it contains a colon."""

    def __init__(self):
        self.calls: list[str] = []

    def analyze(self, *, text, language, entities=None):
        self.calls.append(text)
        return [RecognizerResult("PERSON", 0, len(text), 0.9)] if ":" in text else []


class ScriptedGenerator:
    """A pseudonym generator that replays `candidates` and then repeats the last one."""

    def __init__(self, *candidates: str):
        self._candidates = list(candidates)
        self.calls = 0

    def __call__(self) -> str:
        index = min(self.calls, len(self._candidates) - 1)
        self.calls += 1
        return self._candidates[index]


# --- Recognizers ---


@pytest.mark.parametrize(
    ("recognizer", "entity", "text", "expected"),
    [
        (
            BudgetIdRecognizer(),
            "BUDGET_ID",
            "El presupuesto BUDGET-2024-0001 firmado",
            ["BUDGET-2024-0001"],
        ),
        (ClientCodeRecognizer(), "CLIENT_CODE", "del cliente CLI-0042.", ["CLI-0042"]),
        (BudgetIdRecognizer(), "BUDGET_ID", "BUDGET-24-1 y BUDGET-2024-00012", []),
        (ClientCodeRecognizer(), "CLIENT_CODE", "CLI-12345 y XCLI-0042", []),
    ],
    ids=["budget_valid", "client_valid", "budget_malformed", "client_malformed"],
)
def test_domain_recognizers(recognizer, entity, text, expected):
    """Requirement: Reconocedores / Scenarios: Identificadores válidos y mal formados."""
    results = recognizer.analyze(text, [entity])
    assert [text[r.start : r.end] for r in results] == expected
    assert all(r.entity_type == entity and r.score == 0.95 for r in results)


def test_domain_recognizers_support_spanish():
    """Requirement: Reconocedores (para `es`, puntuación 0,95)."""
    assert BudgetIdRecognizer().supported_language == "es"
    assert ClientCodeRecognizer().supported_language == "es"


# --- Mapping store ---


def test_store_factory_is_lazy():
    """Requirement: Almacén / Scenario: Factoría perezosa."""
    store = InMemoryMappingStore()
    calls = []
    first = store.lookup_or_create("PERSON", "h", lambda: calls.append(1) or "Ana")
    again = store.lookup_or_create("PERSON", "h", lambda: calls.append(1) or "Otro")
    assert (first, again, len(calls)) == ("Ana", "Ana", 1)
    assert isinstance(store, MappingStore)


def test_store_keys_include_the_entity_type():
    """Requirement: Almacén (clave `(entity_type, hash)`)."""
    store = InMemoryMappingStore()
    assert store.lookup_or_create("PERSON", "h", lambda: "a") == "a"
    assert store.lookup_or_create("LOCATION", "h", lambda: "b") == "b"


def test_forget_returns_true_then_false_and_recreates():
    """Requirement: Almacén / Scenarios: Derecho al olvido y Olvidar algo inexistente."""
    store = InMemoryMappingStore()
    assert store.forget("PERSON", "h") is False
    store.lookup_or_create("PERSON", "h", lambda: "a")
    assert store.forget("PERSON", "h") is True
    assert store.forget("PERSON", "h") is False
    calls = []
    assert store.lookup_or_create("PERSON", "h", lambda: calls.append(1) or "nuevo") == "nuevo"
    assert calls == [1]


def test_store_skips_a_pseudonym_already_in_use():
    """Requirement: Almacén / Scenario: Seudónimo en uso."""
    store = InMemoryMappingStore()
    assert store.lookup_or_create("CLIENT_CODE", "h1", lambda: "CLI-0001") == "CLI-0001"
    generator = ScriptedGenerator("CLI-0001", "CLI-0002")
    assert store.lookup_or_create("CLIENT_CODE", "h2", generator) == "CLI-0002"
    assert generator.calls == 2


def test_store_uniqueness_is_per_entity_type():
    """Requirement: Almacén (un seudónimo en uso lo es «para ese `entity_type`»)."""
    store = InMemoryMappingStore()
    store.lookup_or_create("PERSON", "h1", lambda: "Ana Ruiz")
    generator = ScriptedGenerator("Ana Ruiz")
    assert store.lookup_or_create("LOCATION", "h2", generator) == "Ana Ruiz"
    assert generator.calls == 1


def test_store_never_reassigns_a_forgotten_pseudonym():
    """Requirement: Almacén / Scenario: Seudónimo olvidado."""
    store = InMemoryMappingStore()
    store.lookup_or_create("PERSON", "h1", lambda: "Ana Ruiz")
    assert store.forget("PERSON", "h1") is True
    assert store.lookup_or_create("PERSON", "h2", ScriptedGenerator("Ana Ruiz", "Eva Sanz")) == (
        "Eva Sanz"
    )


def test_store_contains_reflects_the_mapping_and_forget():
    """Requirement: Almacén / Scenario: Comprobar un mapping."""
    store = InMemoryMappingStore()
    assert store.contains("PERSON", "h") is False
    store.lookup_or_create("PERSON", "h", lambda: "Ana")
    assert store.contains("PERSON", "h") is True
    assert store.contains("LOCATION", "h") is False
    store.forget("PERSON", "h")
    assert store.contains("PERSON", "h") is False


def test_store_pool_exhausted_after_100_calls_naming_only_the_type():
    """Requirement: Almacén (máximo de 100 llamadas; el mensaje solo nombra el tipo)."""
    store = InMemoryMappingStore()
    store.lookup_or_create("PERSON", "h1", lambda: "Ana Ruiz")
    generator = ScriptedGenerator("Ana Ruiz")
    with pytest.raises(PseudonymPoolExhaustedError) as info:
        store.lookup_or_create("PERSON", "h2", generator)
    assert MAX_PSEUDONYM_ATTEMPTS == 100 and generator.calls == 100
    assert (info.value.entity_type, info.value.attempts) == ("PERSON", 100)
    assert "PERSON" in str(info.value) and "Ana Ruiz" not in str(info.value)
    assert "h2" not in str(info.value)
    assert not store.contains("PERSON", "h2")


# --- Pseudonymizer with a fake analyzer ---


def test_same_name_same_pseudonym_within_a_text():
    """Requirement: Seudonimización / Scenario: Mismo nombre, mismo seudónimo."""
    text = "Laura Fernández llegó. Después, Laura Fernández se fue."
    result = pseudonymizer(FakeAnalyzer(("PERSON", "Laura Fernández"))).pseudonymize(text)
    assert "Laura Fernández" not in result.pseudonymized_text
    assert len(result.applied) == 2
    assert result.applied[0].pseudonym == result.applied[1].pseudonym
    assert result.applied[0].original_hash == result.applied[1].original_hash
    assert result.pseudonymized_text.count(result.applied[0].pseudonym) == 2


def test_different_values_get_different_pseudonyms():
    """Requirement: Seudonimización (valores distintos, seudónimos distintos)."""
    text = "Ana Gil y Luis Pardo"
    result = pseudonymizer(
        FakeAnalyzer(("PERSON", "Ana Gil"), ("PERSON", "Luis Pardo"))
    ).pseudonymize(text)
    assert len({m.pseudonym for m in result.applied}) == 2


def test_consistency_across_documents_with_a_shared_store():
    """Requirement: Seudonimización / Scenario: Consistencia entre documentos."""
    store = InMemoryMappingStore()
    analyzer = FakeAnalyzer(("CLIENT_CODE", "CLI-0042"))
    one = pseudonymizer(analyzer, store).pseudonymize("Cliente CLI-0042 aquí")
    two = pseudonymizer(analyzer, store).pseudonymize("Otro texto: CLI-0042.")
    assert one.applied[0].pseudonym == two.applied[0].pseudonym
    assert re.fullmatch(r"CLI-\d{4}", one.applied[0].pseudonym)


def test_hash_depends_on_the_salt():
    """Requirement: Seudonimización / Scenario: El hash depende de la sal."""
    analyzer = FakeAnalyzer(("PERSON", "Ana Gil"))
    a = pseudonymizer(analyzer, salt="sal-a").pseudonymize("Hola Ana Gil")
    b = pseudonymizer(analyzer, salt="sal-b").pseudonymize("Hola Ana Gil")
    assert a.applied[0].original_hash != b.applied[0].original_hash
    assert re.fullmatch(r"[0-9a-f]{64}", a.applied[0].original_hash)


def test_empty_salt_raises_value_error():
    """Requirement: Seudonimización / Scenario: Sal vacía."""
    with pytest.raises(ValueError):
        pseudonymizer(FakeAnalyzer(), salt="")


def test_email_containing_a_domain_is_replaced_once_without_leftovers():
    """Requirement: Seudonimización / Scenario: Email que contiene un dominio."""
    text = "Escribe a laura.fernandez@acme.es hoy"
    email = "laura.fernandez@acme.es"
    analyzer = FakeAnalyzer(
        ("EMAIL_ADDRESS", email, 1.0),
        ("URL", "acme.es", 0.5),
        ("LOCATION", "laura", 0.4),
    )
    result = pseudonymizer(analyzer).pseudonymize(
        text, entities=["EMAIL_ADDRESS", "URL", "LOCATION"]
    )
    assert [m.entity_type for m in result.applied] == ["EMAIL_ADDRESS"]
    assert "acme" not in result.pseudonymized_text and "laura" not in result.pseudonymized_text
    assert result.pseudonymized_text.startswith("Escribe a ")
    assert result.pseudonymized_text.endswith(" hoy")
    assert "@" in result.applied[0].pseudonym


def test_overlap_same_length_prefers_the_higher_score():
    """Requirement: Seudonimización (solapamientos: a igual longitud, mayor puntuación)."""
    analyzer = FakeAnalyzer(("PERSON", "Madrid", 0.5), ("LOCATION", "Madrid", 0.9))
    result = pseudonymizer(analyzer).pseudonymize("Vive en Madrid")
    assert [m.entity_type for m in result.applied] == ["LOCATION"]


def test_partial_overlap_leftover_of_the_loser_is_analyzed_again():
    """Requirement: Seudonimización / Scenario: Resto de un solape parcial."""
    text = "Hola Ana Gil Pardo adiós"
    analyzer = RegionAnalyzer(
        {
            text: [("PERSON", "Ana Gil Pardo"), ("PERSON", "Gil Pardo adiós")],
            "Ana": [("PERSON", "Ana")],
        }
    )
    result = pseudonymizer(analyzer).pseudonymize(text)
    # "Gil Pardo adiós" (15) beats "Ana Gil Pardo" (13); the rest of the loser, "Ana", is
    # looked at again and replaced instead of leaking.
    assert [text[m.start : m.end] for m in result.applied] == ["Ana", "Gil Pardo adiós"]
    assert analyzer.texts == [text, "Ana"]
    out = result.pseudonymized_text
    assert out.startswith("Hola ")
    assert out == f"Hola {result.applied[0].pseudonym} {result.applied[1].pseudonym}"


def test_speaker_glued_to_the_text_is_clipped_and_the_leftover_analyzed_again():
    """Requirement: Seudonimización / Scenario: Hablante pegado al texto."""
    line = "[09:15:40] Diego Marín: Hola Laura"
    analyzer = RegionAnalyzer(
        {
            line: [("PERSON", "Diego Marín: Hola Laura")],
            "Hola Laura": [("PERSON", "Laura")],
        }
    )
    result = pseudonymizer(analyzer).pseudonymize(line)
    assert [line[m.start : m.end] for m in result.applied] == ["Diego Marín", "Laura"]
    assert analyzer.texts == [line, "Hola Laura"]
    diego, laura = (m.pseudonym for m in result.applied)
    assert result.pseudonymized_text == f"[09:15:40] {diego}: Hola {laura}"
    assert "Diego" not in result.pseudonymized_text and "Marín" not in result.pseudonymized_text
    assert not result.pseudonymized_text.endswith("Hola Laura")


def test_identical_leftovers_of_several_detections_are_merged_and_analyzed_once():
    """Requirement: Seudonimización (restos que se solapan se unen y se analizan una vez)."""
    text = "x: aa bb cc"
    analyzer = RegionAnalyzer(
        {
            text: [("PERSON", "x: aa bb"), ("PERSON", "x: aa bb cc")],
            "aa bb cc": [("PERSON", "aa bb cc")],
        }
    )
    result = pseudonymizer(analyzer).pseudonymize(text)
    assert analyzer.texts == [text, "aa bb cc"]
    assert [text[m.start : m.end] for m in result.applied] == ["x", "aa bb cc"]


def test_domain_identifier_beats_a_longer_overlapping_span():
    """Requirement: Seudonimización / Scenario: El identificador del dominio gana a un tramo más largo."""  # noqa: E501
    text = "El presupuesto BUDGET-2024-0002 está firmado"
    analyzer = FakeAnalyzer(
        ("LOCATION", "presupuesto BUDGET-2024-0002", 0.99), ("BUDGET_ID", "BUDGET-2024-0002", 0.5)
    )
    result = pseudonymizer(analyzer).pseudonymize(text)
    assert "BUDGET_ID" in DOMAIN_ID_ENTITIES and "CLIENT_CODE" in DOMAIN_ID_ENTITIES
    assert [(m.entity_type, text[m.start : m.end]) for m in result.applied] == [
        ("BUDGET_ID", "BUDGET-2024-0002")
    ]
    assert re.fullmatch(r"BUDGET-20\d\d-\d{4}", result.applied[0].pseudonym)
    assert result.pseudonymized_text == f"El presupuesto {result.applied[0].pseudonym} está firmado"
    assert analyzer.calls[1]["text"] == "presupuesto"  # the loser's rest was looked at again


def test_reanalysis_fails_closed_after_max_depth():
    """Requirement: Seudonimización (más de 4 niveles de re-análisis: se sustituye entero)."""
    text = "a:b:c:d:e:f:g:h"
    analyzer = ColonAnalyzer()
    result = pseudonymizer(analyzer).pseudonymize(text)
    assert pseudonymizer_module.MAX_REANALYSIS_DEPTH == 4
    assert len(analyzer.calls) == 5  # depths 0..4, then no more
    assert analyzer.calls[-1] == "e:f:g:h"
    last = result.applied[-1]
    assert (text[last.start : last.end], last.entity_type) == ("f:g:h", "PERSON")
    assert [text[m.start : m.end] for m in result.applied] == ["a", "b", "c", "d", "e", "f:g:h"]
    assert result.pseudonymized_text.count(":") == 5  # separators survive, "f:g:h" is gone
    for leaked in ("f:g:h", "g:h"):
        assert leaked not in result.pseudonymized_text


def test_max_depth_is_read_at_call_time(monkeypatch):
    """Requirement: Seudonimización (límite de re-análisis; relleno completo del resto)."""
    monkeypatch.setattr(pseudonymizer_module, "MAX_REANALYSIS_DEPTH", 0)
    line = "Diego Marín: Hola Laura"
    analyzer = RegionAnalyzer({line: [("PERSON", line)]})
    result = pseudonymizer(analyzer).pseudonymize(line)
    assert analyzer.texts == [line]  # no re-analysis
    assert [line[m.start : m.end] for m in result.applied] == ["Diego Marín", "Hola Laura"]
    assert "Laura" not in result.pseudonymized_text


def test_entity_never_crosses_a_line_break():
    """Requirement: Seudonimización (una entidad no cruza un salto de línea)."""
    text = "Ana Gil  \nPardo"
    result = pseudonymizer(FakeAnalyzer(("PERSON", "Ana Gil  \nPardo"))).pseudonymize(text)
    mapping = result.applied[0]
    assert text[mapping.start : mapping.end] == "Ana Gil"  # trailing spaces trimmed
    assert "\nPardo" in result.pseudonymized_text


def test_entity_that_starts_with_a_separator_is_dropped():
    """Requirement: Seudonimización (si queda vacía, se descarta)."""
    result = pseudonymizer(FakeAnalyzer(("PERSON", ": Hola"))).pseudonymize("x: Hola")
    assert result.applied == [] and result.pseudonymized_text == "x: Hola"


def test_entities_outside_the_default_list_are_kept_unless_requested():
    """Requirement: Seudonimización / Scenario: Entidades fuera de la lista por defecto."""
    text = "Necesito la addenda LOPDGDD hoy"
    analyzer = FakeAnalyzer(("ORGANIZATION", "LOPDGDD"))
    ps = pseudonymizer(analyzer)
    default = ps.pseudonymize(text)
    assert default.pseudonymized_text == text and default.applied == []
    assert analyzer.calls[-1]["entities"] == list(DEFAULT_ENTITIES)
    requested = ps.pseudonymize(text, entities=["ORGANIZATION"])
    assert "LOPDGDD" not in requested.pseudonymized_text
    assert re.search(r"REDACTED-\w{8}", requested.pseudonymized_text)


def test_default_entities_list():
    """Requirement: Seudonimización (`DEFAULT_ENTITIES`)."""
    assert DEFAULT_ENTITIES == (
        "PERSON", "EMAIL_ADDRESS", "LOCATION", "PHONE_NUMBER", "ES_NIF", "ES_NIE",
        "IBAN_CODE", "BUDGET_ID", "CLIENT_CODE",
    )  # fmt: skip


def test_empty_entities_list_means_nothing_to_replace():
    """Design D11: Presidio lee `[]` como "todas"; aquí nada que seudonimizar."""
    analyzer = FakeAnalyzer(("PERSON", "Ana"))
    result = pseudonymizer(analyzer).pseudonymize("Ana", entities=[])
    assert result.pseudonymized_text == "Ana" and analyzer.calls == []


@pytest.mark.parametrize(
    ("entity", "needle", "pattern"),
    [
        ("EMAIL_ADDRESS", "x@y.es", r".+@.+\..+"),
        ("BUDGET_ID", "BUDGET-2024-0001", r"BUDGET-20\d\d-\d{4}"),
        ("CLIENT_CODE", "CLI-0042", r"CLI-\d{4}"),
        ("IBAN_CODE", "ES9121000418450200051332", r"REDACTED-[0-9a-f]{8}"),
        ("PHONE_NUMBER", "600123123", r"REDACTED-[0-9a-f]{8}"),
    ],
)
def test_pseudonym_formats_per_entity_type(entity, needle, pattern):
    """Requirement: Seudonimización (tabla de generadores)."""
    result = pseudonymizer(FakeAnalyzer((entity, needle))).pseudonymize(f"dato {needle} fin")
    assert re.fullmatch(pattern, result.applied[0].pseudonym)


def test_reproducibility_with_empty_stores():
    """Requirement: Seudonimización (reproducibilidad con la misma entrada)."""
    text = "Ana Gil vive en Bilbao, CLI-0042 y x@y.es"
    spec = (("PERSON", "Ana Gil"), ("LOCATION", "Bilbao"), ("CLIENT_CODE", "CLI-0042"),
            ("EMAIL_ADDRESS", "x@y.es"))  # fmt: skip
    a = pseudonymizer(FakeAnalyzer(*spec)).pseudonymize(text)
    b = pseudonymizer(FakeAnalyzer(*spec)).pseudonymize(text)
    assert a.pseudonymized_text == b.pseudonymized_text
    assert [m.pseudonym for m in a.applied] == [m.pseudonym for m in b.applied]


def test_same_faker_seed_reproduces_pseudonyms_and_another_seed_changes_them():
    """Requirement: Seudonimización (Reproducibilidad con `faker_seed`)."""
    text = "Ana Gil vive en Bilbao con Luis Pardo y Eva Sanz"
    spec = (("PERSON", "Ana Gil"), ("LOCATION", "Bilbao"), ("PERSON", "Luis Pardo"),
            ("PERSON", "Eva Sanz"))  # fmt: skip

    def run(seed):
        ps = ConsistentPseudonymizer(
            analyzer=FakeAnalyzer(*spec),
            mapping_store=InMemoryMappingStore(),
            salt=SALT,
            faker_seed=seed,
        )
        return ps.pseudonymize(text).pseudonymized_text

    assert run(7) == run(7)
    assert run(7) != run(8)


def test_unseeded_faker_is_accepted():
    """Requirement: Seudonimización (`faker_seed=None` deja el RNG sin sembrar)."""
    ps = ConsistentPseudonymizer(
        analyzer=FakeAnalyzer(("PERSON", "Ana Gil")),
        mapping_store=InMemoryMappingStore(),
        salt=SALT,
        faker_seed=None,
    )
    result = ps.pseudonymize("Hola Ana Gil")
    assert "Ana Gil" not in result.pseudonymized_text and len(result.applied) == 1


def test_candidate_equal_to_a_known_original_is_discarded():
    """Requirement: Seudonimización / Scenario: Seudónimo que coincide con un original."""
    store = InMemoryMappingStore()
    ps = pseudonymizer(
        FakeAnalyzer(("CLIENT_CODE", "CLI-0078"), ("CLIENT_CODE", "CLI-0042")), store
    )
    ps._generators["CLIENT_CODE"] = ScriptedGenerator("CLI-0001")
    ps.pseudonymize("CLI-0078")
    generator = ScriptedGenerator("CLI-0078", "CLI-0099")
    ps._generators["CLIENT_CODE"] = generator
    result = ps.pseudonymize("CLI-0042")
    assert result.applied[0].pseudonym == "CLI-0099"
    assert result.pseudonymized_text == "CLI-0099" and generator.calls == 2


def test_candidate_equal_to_the_current_original_is_discarded():
    """Requirement: Seudonimización (el candidato no puede ser el propio original)."""
    ps = pseudonymizer(FakeAnalyzer(("CLIENT_CODE", "CLI-0042")))
    ps._generators["CLIENT_CODE"] = ScriptedGenerator("CLI-0042", "CLI-0050")
    assert ps.pseudonymize("CLI-0042").applied[0].pseudonym == "CLI-0050"


def test_pool_exhausted_when_the_generator_only_returns_assigned_pseudonyms():
    """Requirement: Seudonimización / Scenario: Pool agotado."""
    ps = pseudonymizer(FakeAnalyzer(("CLIENT_CODE", "CLI-0042"), ("CLIENT_CODE", "CLI-0043")))
    generator = ScriptedGenerator("CLI-0001")
    ps._generators["CLIENT_CODE"] = generator
    ps.pseudonymize("CLI-0042")
    with pytest.raises(PseudonymPoolExhaustedError) as info:
        ps.pseudonymize("CLI-0043")
    assert generator.calls == 1 + MAX_PSEUDONYM_ATTEMPTS
    assert "CLI-0043" not in str(info.value) and "CLIENT_CODE" in str(info.value)


def test_pool_exhausted_when_the_generator_only_returns_known_originals():
    """Requirement: Seudonimización (candidatos que son un original: máximo de 100 intentos)."""
    ps = pseudonymizer(FakeAnalyzer(("CLIENT_CODE", "CLI-0042"), ("CLIENT_CODE", "CLI-0043")))
    ps._generators["CLIENT_CODE"] = ScriptedGenerator("CLI-0001")
    ps.pseudonymize("CLI-0042")
    generator = ScriptedGenerator("CLI-0042")  # a stored original, always
    ps._generators["CLIENT_CODE"] = generator
    with pytest.raises(PseudonymPoolExhaustedError) as info:
        ps.pseudonymize("CLI-0043")
    assert generator.calls == MAX_PSEUDONYM_ATTEMPTS
    assert "CLI-0043" not in str(info.value) and "CLI-0042" not in str(info.value)


def test_no_entities_returns_the_same_text_and_no_mappings():
    """Requirement: Seudonimización (sin entidades)."""
    result = pseudonymizer(FakeAnalyzer()).pseudonymize("Nada que ocultar")
    assert result.pseudonymized_text == "Nada que ocultar" and result.applied == []


def test_store_and_result_never_hold_original_values():
    """Requirement: Seudonimización (sin valores originales, solo su hash)."""
    store = InMemoryMappingStore()
    text = "Laura Fernández y laura.fernandez@acme.es con CLI-0042"
    analyzer = FakeAnalyzer(
        ("PERSON", "Laura Fernández"),
        ("EMAIL_ADDRESS", "laura.fernandez@acme.es"),
        ("CLIENT_CODE", "CLI-0042"),
    )
    result = pseudonymizer(analyzer, store).pseudonymize(text)
    dump = repr(result.applied) + repr(vars(store))
    for original in ("Laura", "Fernández", "acme", "CLI-0042"):
        assert original not in dump


def test_applied_positions_refer_to_the_original_text():
    """Requirement: Seudonimización (posiciones referidas al texto original)."""
    text = "Hola Ana Gil, adiós Luis Pardo."
    result = pseudonymizer(
        FakeAnalyzer(("PERSON", "Ana Gil"), ("PERSON", "Luis Pardo"))
    ).pseudonymize(text)
    assert [text[m.start : m.end] for m in result.applied] == ["Ana Gil", "Luis Pardo"]


def test_forgetting_a_mapping_yields_a_new_pseudonym_for_the_same_value():
    """Requirement: Almacén / Scenario: Derecho al olvido (con el seudonimizador)."""
    store = InMemoryMappingStore()
    ps = pseudonymizer(FakeAnalyzer(("PERSON", "Laura Fernández")), store)
    first = ps.pseudonymize("Laura Fernández").applied[0]
    assert ps.pseudonymize("Laura Fernández").applied[0].pseudonym == first.pseudonym
    assert store.forget("PERSON", first.original_hash) is True
    second = ps.pseudonymize("Laura Fernández").applied[0]
    assert second.original_hash == first.original_hash
    assert second.pseudonym != first.pseudonym  # fixed Faker seed: factory called again


# --- build_analyzer ---


def test_missing_spacy_model_raises_without_downloading(monkeypatch):
    """Requirement: Analizador / Scenario: Modelo no instalado."""
    import spacy.cli

    def forbidden(*args, **kwargs):
        raise AssertionError("the model must never be downloaded")

    monkeypatch.setattr(spacy.cli, "download", forbidden)
    with pytest.raises(SpacyModelNotInstalledError) as info:
        build_analyzer("modelo_que_no_existe")
    message = str(info.value)
    assert "modelo_que_no_existe" in message and "uv sync" in message
    assert info.value.model == "modelo_que_no_existe"


def test_failed_build_is_not_cached():
    """Design D11: los fallos no se cachean (otra llamada vuelve a lanzar)."""
    for _ in range(2):
        with pytest.raises(SpacyModelNotInstalledError):
            build_analyzer("otro_modelo_inexistente")


# --- Real analyzer (spaCy es_core_news_md, loaded once per session) ---


@pytest.fixture(scope="session")
def real_analyzer():
    return build_analyzer()


def analyze(analyzer, text, entities):
    return [
        (r.entity_type, text[r.start : r.end])
        for r in analyzer.analyze(text=text, language="es", entities=entities)
    ]


def test_real_analyzer_is_built_once_and_registers_the_domain_recognizers(real_analyzer):
    """Requirement: Analizador (se construye una sola vez por modelo; idioma `es`)."""
    assert build_analyzer() is real_analyzer
    assert build_analyzer("es_core_news_md") is real_analyzer
    assert real_analyzer.supported_languages == ["es"]
    names = {r.name for r in real_analyzer.registry.recognizers}
    assert {"BudgetIdRecognizer", "ClientCodeRecognizer"} <= names
    assert real_analyzer.nlp_engine.is_loaded()


def test_real_analyzer_detects_a_hispanic_name_and_a_city(real_analyzer):
    """Requirement: Analizador / Scenario: Nombre hispano detectado."""
    found = analyze(real_analyzer, "Laura Fernández confirma la entrega en Bilbao",
                    ["PERSON", "LOCATION"])  # fmt: skip
    assert ("PERSON", "Laura Fernández") in found
    assert ("LOCATION", "Bilbao") in found


def test_real_analyzer_detects_a_full_email_in_spanish_text(real_analyzer):
    """Requirement: Analizador / Scenario: Email en texto español."""
    text = "Mándalo a laura.fernandez@acme.es, por favor"
    assert ("EMAIL_ADDRESS", "laura.fernandez@acme.es") in analyze(
        real_analyzer, text, ["EMAIL_ADDRESS"]
    )


def test_real_analyzer_detects_domain_identifiers(real_analyzer):
    """Requirement: Reconocedores / Scenario: Identificadores válidos (con el analizador real)."""
    text = "El presupuesto BUDGET-2024-0001 del cliente CLI-0042"
    found = analyze(real_analyzer, text, ["BUDGET_ID", "CLIENT_CODE"])
    assert ("BUDGET_ID", "BUDGET-2024-0001") in found and ("CLIENT_CODE", "CLI-0042") in found


def test_real_analyzer_ignores_malformed_identifiers(real_analyzer):
    """Requirement: Reconocedores / Scenario: Identificadores mal formados."""
    assert analyze(real_analyzer, "BUDGET-24-1 y CLI-12345", ["BUDGET_ID", "CLIENT_CODE"]) == []


def test_build_analyzer_forces_the_offline_tldextract_snapshot(real_analyzer):
    """Requirement: Ci-pipeline (tldextract usa su copia local, sin red)."""
    import tldextract.tldextract as tld

    extractor = tld.TLD_EXTRACTOR
    assert tuple(extractor.suffix_list_urls) == ()
    assert extractor.fallback_to_snapshot is True
    assert tld.extract("laura.fernandez@acme.es").suffix == "es"  # no network (guard active)


def real_pseudonymizer(analyzer, store=None):
    return pseudonymizer(analyzer, store)


def test_real_pseudonymization_replaces_repeated_names_consistently(real_analyzer):
    """Requirement: Seudonimización / Scenario: Mismo nombre, mismo seudónimo (real)."""
    text = (
        "Laura Fernández habló con Diego. Luego Laura Fernández escribió a j.romero@betanorte.com."
    )
    result = real_pseudonymizer(real_analyzer).pseudonymize(text)
    assert "Laura Fernández" not in result.pseudonymized_text
    assert "j.romero@betanorte.com" not in result.pseudonymized_text
    laura = [m.pseudonym for m in result.applied if text[m.start : m.end] == "Laura Fernández"]
    assert len(laura) == 2 and laura[0] == laura[1]


def test_real_email_with_domain_has_no_leftovers(real_analyzer):
    """Requirement: Seudonimización / Scenario: Email que contiene un dominio (real)."""
    text = "Mándalo a laura.fernandez@acme.es, por favor"
    result = real_pseudonymizer(real_analyzer).pseudonymize(text, entities=None)
    assert "laura.fernandez" not in result.pseudonymized_text
    assert "acme.es" not in result.pseudonymized_text


def test_betanorte_transcript_is_pseudonymized_keeping_the_line_format(real_analyzer):
    """Requirement: Seudonimización / Scenario: Transcripción del directo."""
    original = BETANORTE.read_text(encoding="utf-8-sig")
    result = real_pseudonymizer(real_analyzer).pseudonymize(original)
    out = result.pseudonymized_text
    for secret in ("Javier Romero", "j.romero@betanorte.com", "BUDGET-2024-0002", "CLI-0078"):
        assert secret not in out
    in_lines, out_lines = original.splitlines(), out.splitlines()
    assert len(in_lines) == len(out_lines)
    line_format = re.compile(r"^\[\d{2}:\d{2}:\d{2}\] [^:]+: .+")
    for before, after in zip(in_lines, out_lines, strict=True):
        if before.strip():
            assert line_format.match(after), after
    assert {m.entity_type for m in result.applied} >= {"PERSON", "EMAIL_ADDRESS", "BUDGET_ID",
                                                       "CLIENT_CODE"}  # fmt: skip
    # Same original, same pseudonym: Javier Romero speaks several times in the transcript.
    javier = {m.pseudonym for m in result.applied if original[m.start : m.end] == "Javier Romero"}
    assert len(javier) == 1


def test_real_pseudonymization_is_reproducible(real_analyzer):
    """Requirement: Seudonimización (reproducibilidad, analizador real)."""
    text = BETANORTE.read_text(encoding="utf-8-sig")
    a = real_pseudonymizer(real_analyzer).pseudonymize(text).pseudonymized_text
    b = real_pseudonymizer(real_analyzer).pseudonymize(text).pseudonymized_text
    assert a == b


# --- Demo ---


def test_pii_demo_runs_in_process_without_configuration(monkeypatch, capsys, real_analyzer):
    """Requirement: Demo de seudonimización / Scenario: Ejecución de la demo."""
    from tests.conftest import CONFIG_ENV_VARS

    for var in (*CONFIG_ENV_VARS, "PSEUDONYM_HASH_SALT"):
        monkeypatch.delenv(var, raising=False)
    demo = load_script("demo_pii_s06")
    assert demo.main() == 0
    out = capsys.readouterr().out
    assert "Javier Romero" not in out and "j.romero@betanorte.com" not in out
    assert "demo salt" in out and "Applied mappings" in out
    assert re.search(r"PERSON\s+->", out)
    assert "BUDGET-2024-0002" not in out
    first_preview = out.split("---")[2]
    assert len(first_preview.strip()) <= 400 + 1


def test_pii_demo_uses_the_salt_from_the_environment(monkeypatch, capsys, real_analyzer):
    """Requirement: Demo de seudonimización (sal de `PSEUDONYM_HASH_SALT`)."""
    monkeypatch.setenv("PSEUDONYM_HASH_SALT", "mi-sal-secreta")
    assert load_script("demo_pii_s06").main() == 0
    out = capsys.readouterr().out
    assert "$PSEUDONYM_HASH_SALT" in out and "mi-sal-secreta" not in out
