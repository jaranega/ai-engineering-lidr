"""document-ingestion: Document, FileSystemLoader, parsers and registry."""

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.ingestion.catalog.loader import load_catalog
from app.ingestion.documents import Document, DocumentMetadata
from app.ingestion.loaders import FileSystemLoader
from app.ingestion.parsers import (
    BudgetJsonParser,
    ParseContext,
    Parser,
    ParserRegistry,
    TranscriptTxtParser,
    default_registry,
)
from app.ingestion.parsers.transcript_txt import is_tagged
from tests.ingestion.support import (
    ACME,
    BETANORTE,
    BUDGETS_DIR,
    CATALOG_FILE,
    LEGACY,
    SECRET,
    SEED_ROOT,
)

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(CATALOG_FILE)


def context_for(catalog, name: str) -> ParseContext:
    return ParseContext(source=catalog.find(name), source_version=catalog.version, ingested_at=NOW)


def parse_budget(catalog, path):
    blob = next(FileSystemLoader(SEED_ROOT).iter_blobs(f"budgets/{path.name}", {"json"}))
    return list(BudgetJsonParser().parse(blob, context_for(catalog, "presupuestos_json")))


def parse_transcript(catalog, content: bytes, relative_path="t/x.txt"):
    from app.ingestion.loaders import LoadedBlob

    blob = LoadedBlob(relative_path, content)
    return list(TranscriptTxtParser().parse(blob, context_for(catalog, "transcripciones_txt")))


# --- Document contract ---


def test_budget_document_inherits_catalog_fields(catalog):
    """Requirement: Contrato Document / Scenario: Campos heredados del catálogo."""
    (doc,) = parse_budget(catalog, BUDGETS_DIR / "BUDGET-2024-0001.json")
    meta = doc.metadata
    source = catalog.find("presupuestos_json")
    assert meta.source_name == "presupuestos_json"
    assert meta.source_version == catalog.version == "1.0.0"
    assert meta.lineage == source.lineage and meta.lineage
    assert meta.sensitivity_pii_flags == ["PERSON", "EMAIL", "BUDGET_ID", "CLIENT_CODE"]
    assert meta.sensitivity_access_level == "confidential"
    assert meta.location == "budgets/BUDGET-2024-0001.json"
    assert meta.ingested_at == NOW


def test_document_rejects_unknown_fields():
    """Requirement: Contrato Document / Scenario: Campo desconocido."""
    meta = DocumentMetadata(source_name="s", source_version="1", ingested_at=NOW)
    with pytest.raises(ValidationError):
        Document(id="x", text="t", metadata=meta, extra_field=1)
    with pytest.raises(ValidationError):
        DocumentMetadata(source_name="s", source_version="1", ingested_at=NOW, bogus=1)


# --- Loader ---


def test_loader_mixed_formats_case_insensitive_sorted(tmp_path):
    """Requirement: Loader de ficheros / Scenario: Carpeta con formatos mezclados."""
    (tmp_path / "d").mkdir()
    for name in ("b.JSON", "a.json", "c.txt"):
        (tmp_path / "d" / name).write_text("{}")
    blobs = list(FileSystemLoader(tmp_path).iter_blobs("d", {"json"}))
    assert [b.relative_path for b in blobs] == ["d/a.json", "d/b.JSON"]
    assert blobs[0].bytes_ == b"{}"


def test_loader_skips_hidden_files_and_folders(tmp_path):
    """Requirement: Loader de ficheros / Scenario: Fichero oculto."""
    (tmp_path / "d" / ".oculta").mkdir(parents=True)
    (tmp_path / "d" / "a.json").write_text("{}")
    (tmp_path / "d" / ".DS_Store").write_text("x")
    (tmp_path / "d" / ".hidden.json").write_text("{}")
    (tmp_path / "d" / ".oculta" / "z.json").write_text("{}")
    blobs = FileSystemLoader(tmp_path).iter_blobs("d", {"json"})
    assert [b.relative_path for b in blobs] == ["d/a.json"]


def test_loader_is_recursive_with_posix_paths(tmp_path):
    """Requirement: Loader de ficheros (recursivo, orden alfabético, rutas POSIX)."""
    (tmp_path / "d" / "sub").mkdir(parents=True)
    (tmp_path / "d" / "sub" / "b.json").write_text("{}")
    (tmp_path / "d" / "z.json").write_text("{}")
    (tmp_path / "d" / "a.json").write_text("{}")
    paths = [b.relative_path for b in FileSystemLoader(tmp_path).iter_blobs("d", {"json"})]
    assert paths == ["d/a.json", "d/sub/b.json", "d/z.json"]
    assert all("\\" not in p for p in paths)


def test_loader_single_file_location(tmp_path):
    """Requirement: Loader de ficheros (si `location` es un fichero, ese fichero)."""
    (tmp_path / "solo.xlsx").write_bytes(b"x")
    (tmp_path / "otro.xlsx").write_bytes(b"y")
    blobs = list(FileSystemLoader(tmp_path).iter_blobs("solo.xlsx", {"xlsx"}))
    assert [b.relative_path for b in blobs] == ["solo.xlsx"]
    assert list(FileSystemLoader(tmp_path).iter_blobs("solo.xlsx", {"json"})) == []


def test_loader_missing_location_raises_with_the_location(tmp_path):
    """Requirement: Loader de ficheros / Scenario: Ubicación inexistente."""
    with pytest.raises(FileNotFoundError, match="no_existe"):
        list(FileSystemLoader(tmp_path).iter_blobs("no_existe", {"json"}))


def test_list_files_lists_before_reading(tmp_path, monkeypatch):
    """Requirement: Loader de ficheros / Scenario: Listado antes de leer."""
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "a.json").write_text("{}")
    (tmp_path / "d" / "b.json").write_text("{}")
    (tmp_path / "d" / "c.txt").write_text("x")
    original_read_bytes = Path.read_bytes

    def read_bytes(self):
        if self.name == "a.json":
            raise PermissionError("unreadable")
        return original_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    loader = FileSystemLoader(tmp_path)
    assert loader.list_files("d", {"json"}) == ["d/a.json", "d/b.json"]  # reads nothing
    with pytest.raises(PermissionError):
        loader.read("d/a.json")
    assert loader.read("d/b.json").bytes_ == b"{}"


def test_list_files_missing_location_raises_with_the_location(tmp_path):
    """Requirement: Loader de ficheros / Scenario: Ubicación inexistente (en `list_files`)."""
    with pytest.raises(FileNotFoundError, match="no_existe"):
        FileSystemLoader(tmp_path).list_files("no_existe", {"json"})


def test_list_files_raises_the_error_of_an_unlistable_folder(tmp_path):
    """Requirement: Loader de ficheros (una carpeta que no se puede listar lanza su error)."""
    if sys.platform == "win32" or os.geteuid() == 0:
        pytest.skip("file permissions are not enforced (Windows or root)")
    folder = tmp_path / "d"
    folder.mkdir()
    (folder / "a.json").write_text("{}")
    folder.chmod(0o000)
    try:
        with pytest.raises(PermissionError):
            FileSystemLoader(tmp_path).list_files("d", {"json"})
    finally:
        folder.chmod(0o755)


def test_iter_blobs_yields_what_list_files_lists_in_the_same_order(tmp_path):
    """Requirement: Loader de ficheros (`iter_blobs` lista y después lee, en el mismo orden)."""
    (tmp_path / "d" / "sub").mkdir(parents=True)
    for name in ("z.json", "a.json", "sub/b.json"):
        (tmp_path / "d" / name).write_text("{}")
    loader = FileSystemLoader(tmp_path)
    assert [b.relative_path for b in loader.iter_blobs("d", {"json"})] == loader.list_files(
        "d", {"json"}
    )


def test_loader_on_the_seed_budgets():
    """Requirement: Datos semilla (6 presupuestos, también en minúsculas del formato)."""
    blobs = list(FileSystemLoader(SEED_ROOT).iter_blobs("budgets", {"json"}))
    assert len(blobs) == 6
    assert blobs[0].relative_path == "budgets/BUDGET-2024-0001.json"


# --- Registry ---


class _OtherJsonParser:
    supported_formats = {"json"}

    def parse(self, blob, context):
        return []


def test_registry_rejects_a_second_parser_for_a_format():
    """Requirement: Registro de parsers / Scenario: Formato duplicado."""
    registry = default_registry()
    with pytest.raises(ValueError, match="json"):
        registry.register(_OtherJsonParser())


def test_registry_registers_all_or_none_of_the_formats():
    """Requirement: Registro de parsers (un único parser por formato)."""

    class Multi:
        supported_formats = {"csv", "json"}

        def parse(self, blob, context):
            return []

    registry = default_registry()
    with pytest.raises(ValueError):
        registry.register(Multi())
    with pytest.raises(KeyError):
        registry.get("csv")


def test_registry_unknown_format_raises_key_error():
    """Requirement: Registro de parsers / Scenario: Formato sin parser."""
    with pytest.raises(KeyError):
        default_registry().get("xlsx")
    with pytest.raises(KeyError):
        ParserRegistry().get("json")


def test_default_registry_has_json_and_txt_parsers():
    """Requirement: Registro de parsers (`default_registry` registra JSON y TXT)."""
    registry = default_registry()
    assert registry.formats() == {"json", "txt"}
    assert isinstance(registry.get("json"), BudgetJsonParser)
    assert isinstance(registry.get("txt"), TranscriptTxtParser)
    assert isinstance(registry.get("json"), Parser)


# --- Budget parser ---


def test_budget_parser_full_budget(catalog):
    """Requirement: Parser de presupuestos / Scenario: Presupuesto completo."""
    (doc,) = parse_budget(catalog, BUDGETS_DIR / "BUDGET-2024-0001.json")
    assert doc.text.startswith("# Presupuesto BUDGET-2024-0001")
    for section in ("## Cliente", "## Total", "## Fases", "## Notas"):
        assert section in doc.text
    fases = doc.text.split("## Fases")[1].split("## Notas")[0]
    assert fases.count("semanas") == 4
    assert doc.metadata.extra["total_amount"] == 45000
    assert doc.metadata.extra["budget_id"] == "BUDGET-2024-0001"
    assert doc.metadata.extra["client_code"] == "CLI-0042"
    assert doc.metadata.extra["currency"] == "EUR"
    assert doc.metadata.extra["signed_at"] == "2024-02-14"
    assert doc.id == "presupuestos_json:BUDGET-2024-0001:budgets/BUDGET-2024-0001.json"
    assert not doc.text.lstrip().startswith("{")  # markdown, not serialized JSON
    assert "- Email: laura.fernandez@acme.es" in doc.text


def test_budget_parser_budget_without_phases(catalog):
    """Requirement: Parser de presupuestos / Scenario: Presupuesto sin fases."""
    payload = {"budget_id": "BUDGET-2024-0900", "phases": [], "currency": "EUR"}
    from app.ingestion.loaders import LoadedBlob

    blob = LoadedBlob("budgets/x.json", json.dumps(payload).encode())
    (doc,) = BudgetJsonParser().parse(blob, context_for(catalog, "presupuestos_json"))
    assert "(sin fases declaradas)" in doc.text
    assert "## Notas" not in doc.text  # only when there are notes


def test_budget_parser_two_versions_get_distinct_ids(catalog):
    """Requirement: Parser de presupuestos / Scenario: Mismo id en dos versiones."""
    v1 = parse_budget(catalog, BUDGETS_DIR / "BUDGET-2024-0005-v1.json")[0]
    v2 = parse_budget(catalog, BUDGETS_DIR / "BUDGET-2024-0005-v2.json")[0]
    assert v1.metadata.extra["budget_id"] == v2.metadata.extra["budget_id"]
    assert v1.id != v2.id


def test_budget_parser_all_seed_files_give_one_document_each(catalog):
    """Requirement: Parser de presupuestos (un documento por fichero)."""
    registry = default_registry()
    parser = registry.get("json")
    context = context_for(catalog, "presupuestos_json")
    blobs = list(FileSystemLoader(SEED_ROOT).iter_blobs("budgets", {"json"}))
    docs = [d for blob in blobs for d in parser.parse(blob, context)]
    assert len(docs) == 6 and len({d.id for d in docs}) == 6


def test_budget_parser_malformed_json_raises(catalog):
    """Requirement: Parser de presupuestos (JSON mal formado lanza excepción)."""
    from app.ingestion.loaders import LoadedBlob

    with pytest.raises(json.JSONDecodeError):
        list(
            BudgetJsonParser().parse(
                LoadedBlob("b/x.json", b'{"budget_id": "X", '),
                context_for(catalog, "presupuestos_json"),
            )
        )


@pytest.mark.parametrize("payload", [[], {"budget_id": 7}, {"client_code": "x"}, "texto"])
def test_budget_parser_without_a_string_budget_id_raises_value_error(catalog, payload):
    """Requirement: Parser de presupuestos (ValueError si no hay `budget_id` str)."""
    from app.ingestion.loaders import LoadedBlob

    blob = LoadedBlob("b/x.json", json.dumps(payload).encode())
    with pytest.raises(ValueError) as info:
        list(BudgetJsonParser().parse(blob, context_for(catalog, "presupuestos_json")))
    assert SECRET not in str(info.value)


# --- Transcript parser ---


def test_tagged_transcript_gives_one_document_per_turn(catalog):
    """Requirement: Parser de transcripciones / Scenario: Transcripción marcada."""
    docs = parse_transcript(catalog, ACME.read_bytes())
    assert len(docs) == 7
    first = docs[0]
    assert first.metadata.extra["speaker"] == "Laura Fernández"
    assert first.metadata.extra["timestamp"] == "10:00:12"
    assert first.metadata.extra["format_mode"] == "tagged"
    assert first.id == "transcripciones_txt:t/x.txt:turn-0000"
    assert first.text.startswith("Buenos días, gracias")
    assert docs[1].id.endswith("turn-0001")


def test_tagged_transcript_with_bom_gives_the_same_seven_turns(catalog):
    """Design D9 / verificación 9: BOM y sin BOM dan 7 turnos."""
    with_bom = parse_transcript(catalog, b"\xef\xbb\xbf" + ACME.read_bytes())
    assert len(with_bom) == 7
    assert with_bom[0].metadata.extra["timestamp"] == "10:00:12"


def test_betanorte_transcript_is_tagged(catalog):
    """Requirement: Parser de transcripciones (la semilla BetaNorte es marcada)."""
    docs = parse_transcript(catalog, BETANORTE.read_bytes())
    assert docs and all(d.metadata.extra["format_mode"] == "tagged" for d in docs)


def test_legacy_transcript_gives_one_document_per_paragraph_without_speaker(catalog):
    """Requirement: Parser de transcripciones / Scenario: Transcripción heredada."""
    text = LEGACY.read_text(encoding="utf-8-sig")
    blocks = [b for b in text.replace("\r\n", "\n").split("\n\n") if b.strip()]
    docs = parse_transcript(catalog, LEGACY.read_bytes())
    assert len(docs) == len(blocks) > 0
    for index, doc in enumerate(docs):
        assert doc.metadata.extra == {"format_mode": "legacy", "block_index": index}
        assert "speaker" not in doc.metadata.extra
        assert doc.id.endswith(f"block-{index:04d}")


def test_two_tagged_lines_are_treated_as_legacy(catalog):
    """Requirement: Parser de transcripciones / Scenario: Pocas marcas."""
    text = "[10:00] Ana: hola\n[10:01] Luis: adiós\n\nOtro párrafo sin marca."
    assert not is_tagged(text)
    docs = parse_transcript(catalog, text.encode())
    assert [d.metadata.extra["format_mode"] for d in docs] == ["legacy", "legacy"]


def test_three_tagged_lines_switch_to_tagged_and_untagged_lines_are_ignored(catalog):
    """Requirement: Parser de transcripciones (umbral de 3 marcas; líneas sin patrón se ignoran)."""
    text = "[10:00] Ana: uno\nlínea suelta\n[10:01] Luis: dos\n[10:02:03] Ana: tres\n[10:03] Ana:\n"
    docs = parse_transcript(catalog, text.encode())
    assert [d.text for d in docs] == ["uno", "dos", "tres"]  # empty turn dropped
    assert docs[2].metadata.extra["timestamp"] == "10:02:03"


def test_invalid_utf8_bytes_are_replaced_not_fatal(catalog):
    """Requirement: Parser de transcripciones (UTF-8 sustituyendo los caracteres inválidos)."""
    docs = parse_transcript(catalog, b"Parrafo \xff\xfe roto\n\nOtro")
    assert len(docs) == 2 and "�" in docs[0].text


def test_documents_of_one_ingestion_share_ingested_at_and_version(catalog):
    """Requirement: Contrato Document (misma `ingested_at` y `source_version`)."""
    docs = parse_transcript(catalog, ACME.read_bytes())
    assert {d.metadata.ingested_at for d in docs} == {NOW}
    assert {d.metadata.source_version for d in docs} == {"1.0.0"}
