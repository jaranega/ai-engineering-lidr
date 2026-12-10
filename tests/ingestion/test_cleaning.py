"""data-cleaning: reparable cleaning, validation schema, policy and demo."""

import copy
import json

import pandas as pd
import pytest

from app.ingestion.cleaning import (
    DISCARD_CHECKS,
    BudgetRecord,
    clean_budget_records,
    content_hash,
    validate_with_policy,
)
from tests.ingestion.support import budget, seed_records

# --- clean_budget_records ---


def test_seed_cleaning_keeps_five_rows_with_the_latest_0005():
    """Requirement: Limpieza reparable / Scenario: Semilla del directo."""
    df = clean_budget_records(seed_records())
    assert len(df) == 5
    row = df[df["budget_id"] == "BUDGET-2024-0005"].iloc[0]
    assert row["signed_at"] == pd.Timestamp("2024-04-12")
    assert row["total_amount"] == 32000
    assert list(df.index) == [0, 1, 2, 3, 4]


def test_seed_0002_date_is_march_12_not_december_3():
    """Requirement: Limpieza reparable / Scenario: Fecha en formato español (semilla)."""
    df = clean_budget_records(seed_records())
    assert df[df["budget_id"] == "BUDGET-2024-0002"].iloc[0]["signed_at"] == pd.Timestamp(
        "2024-03-12"
    )


def test_disguised_nulls_and_currency():
    """Requirement: Limpieza reparable / Scenario: Nulos disfrazados y moneda."""
    df = clean_budget_records([budget(client_name="TBD", contact=" N/A ", currency="eur")])
    row = df.iloc[0]
    assert pd.isna(row["client_name"]) and pd.isna(row["contact"])
    assert row["currency"] == "EUR"


@pytest.mark.parametrize("placeholder", ["TBD", "N/A", "n/a", "tbd", "null", "None", "-", "", "  "])
@pytest.mark.parametrize("column", ["client_name", "contact", "contact_email", "notes"])
def test_every_placeholder_becomes_null_in_every_target_column(placeholder, column):
    """Requirement: Limpieza reparable (lista completa de nulos disfrazados)."""
    df = clean_budget_records([budget(**{column: placeholder})])
    assert pd.isna(df.iloc[0][column])


def test_placeholders_in_other_columns_are_left_alone():
    """Requirement: Limpieza reparable (solo cuatro columnas)."""
    df = clean_budget_records([budget(client_code="TBD")])
    assert df.iloc[0]["client_code"] == "TBD"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("12/03/2024", "2024-03-12"),
        ("2024-05-02", "2024-05-02"),
        ("31/12/2024", "2024-12-31"),
        (" 2024-05-02 ", "2024-05-02"),
    ],
)
def test_dates_accept_iso_and_spanish_formats(raw, expected):
    """Requirement: Limpieza reparable / Scenario: Fecha en formato español."""
    df = clean_budget_records([budget(signed_at=raw)])
    assert df.iloc[0]["signed_at"] == pd.Timestamp(expected)


def test_date_parsing_does_not_depend_on_row_order():
    """Design D10: explicit formats, never inferred from the first row."""
    rows = [
        budget(budget_id=f"BUDGET-2024-000{i}", signed_at=s)
        for i, s in enumerate(["2024-05-02", "12/03/2024", "01/02/2024"])
    ]
    forward = clean_budget_records(rows)["signed_at"].tolist()
    backward = clean_budget_records(rows[::-1])["signed_at"].tolist()[::-1]
    assert (
        forward
        == backward
        == [
            pd.Timestamp("2024-05-02"),
            pd.Timestamp("2024-03-12"),
            pd.Timestamp("2024-02-01"),
        ]
    )


def test_unparseable_values_become_null_and_the_row_is_kept():
    """Requirement: Limpieza reparable / Scenario: Valores no interpretables."""
    df = clean_budget_records([budget(signed_at="pronto", total_amount="mucho")])
    assert len(df) == 1
    assert pd.isna(df.iloc[0]["signed_at"]) and pd.isna(df.iloc[0]["total_amount"])


@pytest.mark.parametrize("raw", ["2024-13-45", "12-03-2024", 20240312, None, "2024-05-02T10:00:00"])
def test_other_date_shapes_become_nat(raw):
    """Requirement: Limpieza reparable (lo que no se puede interpretar queda como NaT)."""
    assert pd.isna(clean_budget_records([budget(signed_at=raw)]).iloc[0]["signed_at"])


def test_amounts_are_float64_and_numeric_strings_are_converted():
    """Requirement: Limpieza reparable (importes a número)."""
    df = clean_budget_records([budget(total_amount="1500.5")])
    assert df["total_amount"].dtype == "float64" and df.iloc[0]["total_amount"] == 1500.5


def test_rows_without_budget_id_are_all_kept():
    """Requirement: Limpieza reparable / Scenario: Filas sin identificador."""
    rows = [
        budget(budget_id=None, client_code="CLI-0001"),
        budget(budget_id=None, client_code="CLI-0002"),
    ]
    assert len(clean_budget_records(rows)) == 2
    rows = [
        {k: v for k, v in budget(client_code=f"CLI-000{i}").items() if k != "budget_id"}
        for i in (1, 2)
    ]
    assert len(clean_budget_records(rows)) == 2  # column absent entirely


def test_deduplication_keeps_the_latest_signed_at_with_undated_rows_last():
    """Requirement: Limpieza reparable (duplicados: `signed_at` más reciente)."""
    rows = [
        budget(total_amount=1, signed_at="2024-01-01"),
        budget(total_amount=2, signed_at="pronto"),
        budget(total_amount=3, signed_at="05/06/2024"),
    ]
    df = clean_budget_records(rows)
    assert len(df) == 1 and df.iloc[0]["total_amount"] == 3


def test_content_hash_is_deterministic_and_sensitive_to_content():
    """Requirement: Limpieza reparable / Scenario: Hash determinista."""
    first = clean_budget_records([budget()]).iloc[0]["content_hash"]
    second = clean_budget_records([budget()]).iloc[0]["content_hash"]
    third = clean_budget_records([budget(total_amount=2000)]).iloc[0]["content_hash"]
    assert first == second != third
    assert len(first) == 64 and int(first, 16) >= 0


def test_content_hash_does_not_depend_on_other_records_in_the_batch():
    """Design D10 (decisión): los nulos se omiten del JSON canónico; un presupuesto
    hashea igual solo que acompañado de registros con otras claves."""
    alone = clean_budget_records([budget()]).iloc[0]["content_hash"]
    extra = budget(budget_id="BUDGET-2024-0200", client_code="CLI-0200", otra_clave="x")
    together = clean_budget_records([budget(), extra])
    assert together[together["budget_id"] == "BUDGET-2024-0100"].iloc[0]["content_hash"] == alone


def test_placeholder_null_and_absent_client_name_hash_alike():
    """Design D10: `TBD`, `N/A` y ausente dan el mismo hash."""
    hashes = set()
    for client_name in ("TBD", "N/A", None, "-"):
        hashes.add(clean_budget_records([budget(client_name=client_name)]).iloc[0]["content_hash"])
    absent = {k: v for k, v in budget().items() if k != "client_name"}
    hashes.add(clean_budget_records([absent]).iloc[0]["content_hash"])
    assert len(hashes) == 1


def test_content_hash_ignores_key_order_and_an_existing_hash_key():
    """Requirement: `content_hash` canónico (claves ordenadas)."""
    a = {"x": 1, "y": [1, None], "z": "ñ"}
    b = {"z": "ñ", "y": [1, None], "x": 1, "content_hash": "abc"}
    assert content_hash(a) == content_hash(b)


def test_input_is_not_mutated():
    """Requirement: Limpieza reparable (sin modificar la entrada)."""
    records = [budget(client_name="TBD", currency="eur", signed_at="12/03/2024")]
    snapshot = copy.deepcopy(records)
    clean_budget_records(records)
    assert records == snapshot


def test_empty_input_returns_an_empty_dataframe():
    """Requirement: Limpieza reparable (entrada vacía devuelve un DataFrame vacío)."""
    df = clean_budget_records([])
    assert isinstance(df, pd.DataFrame) and df.empty


# --- BudgetRecord schema ---


def test_valid_clean_budget_has_no_failures():
    """Requirement: Esquema de validación / Scenario: Presupuesto correcto."""
    df = clean_budget_records([budget()])
    validated = BudgetRecord.validate(df, lazy=True)
    assert len(validated) == 1


def test_undeclared_columns_do_not_fail_validation():
    """Requirement: Esquema de validación (columnas no declaradas no fallan)."""
    df = clean_budget_records([budget()])
    assert {"phases", "contact", "notes", "content_hash"} <= set(df.columns)
    result = validate_with_policy(df)
    assert result.report["valid_rows"] == 1
    assert {"phases", "contact", "content_hash"} <= set(result.valid.columns)


# --- validate_with_policy ---


def policy(*records):
    return validate_with_policy(clean_budget_records(list(records)))


def ids(frame) -> list[str]:
    return frame["budget_id"].tolist()


def test_seed_policy_gives_4_0_1_and_discards_0004():
    """Requirement: Política / Scenario: Semilla del directo."""
    result = validate_with_policy(clean_budget_records(seed_records()))
    assert (
        result.report["input_rows"],
        result.report["valid_rows"],
        result.report["quarantined_rows"],
        result.report["discarded_rows"],
    ) == (5, 4, 0, 1)
    assert ids(result.discarded) == ["BUDGET-2024-0004"]
    assert len(result.valid) == 4 and result.quarantined.empty


def test_unreadable_date_goes_to_quarantine():
    """Requirement: Política / Scenario: Fecha ilegible a cuarentena."""
    result = policy(budget(signed_at="pronto"))
    assert len(result.quarantined) == 1 and result.valid.empty and result.discarded.empty


def test_null_amount_and_missing_client_code_go_to_quarantine():
    """Requirement: Política (un nulo en una columna no nullable va a cuarentena)."""
    result = policy(
        budget(budget_id="BUDGET-2024-0001", total_amount="mucho"),
        budget(budget_id="BUDGET-2024-0002", client_code=None),
    )
    assert sorted(ids(result.quarantined)) == ["BUDGET-2024-0001", "BUDGET-2024-0002"]


def test_unsupported_currency_is_discarded():
    """Requirement: Política / Scenario: Moneda no admitida."""
    result = policy(budget(currency="JPY"))
    assert len(result.discarded) == 1 and result.valid.empty


@pytest.mark.parametrize("currency", ["EUR", "USD", "GBP", "usd"])
def test_supported_currencies_are_valid(currency):
    """Requirement: Esquema (EUR, USD o GBP; la moneda se normaliza en la limpieza)."""
    assert len(policy(budget(currency=currency)).valid) == 1


def test_malformed_budget_id_is_discarded():
    """Requirement: Política / Scenario: Identificador mal formado."""
    result = policy(budget(budget_id="B-1"))
    assert len(result.discarded) == 1


def test_malformed_client_code_is_discarded():
    """Requirement: Esquema (patrón de `client_code`)."""
    assert len(policy(budget(client_code="CLI-12345")).discarded) == 1


@pytest.mark.parametrize(
    ("amount", "bucket"),
    [(-1, "discarded"), (10_000_001, "discarded"), (0, "valid"), (10_000_000, "valid")],
)
def test_amount_range_boundaries(amount, bucket):
    """Requirement: Esquema (`total_amount` entre 0 y 10 000 000)."""
    result = policy(budget(total_amount=amount))
    assert len(getattr(result, bucket)) == 1


def test_failures_of_both_kinds_go_only_to_discarded():
    """Requirement: Política / Scenario: Fallo de los dos tipos."""
    result = policy(budget(signed_at="pronto", total_amount=-5))
    assert len(result.discarded) == 1
    assert result.quarantined.empty and result.valid.empty


def test_partitions_are_disjoint_and_complete_and_keep_all_columns():
    """Requirement: Política (tres DataFrame disjuntos con todas las columnas limpias)."""
    df = clean_budget_records(
        [
            budget(budget_id="BUDGET-2024-0001"),
            budget(budget_id="BUDGET-2024-0002", signed_at="pronto"),
            budget(budget_id="BUDGET-2024-0003", currency="JPY"),
        ]
    )
    result = validate_with_policy(df)
    parts = [result.valid, result.quarantined, result.discarded]
    indexes = [set(p.index) for p in parts]
    assert set().union(*indexes) == set(df.index)
    assert sum(len(i) for i in indexes) == len(df)
    assert all(list(p.columns) == list(df.columns) for p in parts)


def test_rows_without_budget_id_are_quarantined():
    """Requirement: Limpieza (filas sin `budget_id` van a cuarentena en la validación)."""
    result = policy(
        budget(budget_id=None, client_code="CLI-0001"),
        budget(budget_id=None, client_code="CLI-0002"),
    )
    assert len(result.quarantined) == 2 and result.discarded.empty


def test_missing_declared_column_quarantines_every_row():
    """Design D10: una columna ausente es un fallo sin fila y manda todas las filas a cuarentena."""
    df = clean_budget_records(
        [budget(budget_id="BUDGET-2024-0001"), budget(budget_id="BUDGET-2024-0002")]
    )
    result = validate_with_policy(df.drop(columns=["currency"]))
    assert len(result.quarantined) == 2 and result.valid.empty and result.discarded.empty
    assert any("column_in_dataframe" in key for key in result.report["failures_by_check"])


def test_discard_wins_over_a_row_less_failure():
    """Design D10: el descarte gana sobre la cuarentena de fallos sin fila."""
    df = clean_budget_records(
        [
            budget(budget_id="BUDGET-2024-0001"),
            budget(budget_id="BUDGET-2024-0002", total_amount=-1),
        ]
    )
    result = validate_with_policy(df.drop(columns=["currency"]))
    assert ids(result.discarded) == ["BUDGET-2024-0002"]
    assert ids(result.quarantined) == ["BUDGET-2024-0001"]


def test_report_is_json_serializable_and_value_free():
    """Requirement: Política / Scenario: Informe serializable."""
    result = validate_with_policy(clean_budget_records(seed_records()))
    text = json.dumps(result.report)
    assert set(result.report) == {
        "input_rows",
        "valid_rows",
        "quarantined_rows",
        "discarded_rows",
        "failures_by_check",
    }
    assert "BUDGET-2024-0004" not in text and "-" not in "".join(
        k for k in result.report["failures_by_check"]
    )
    assert sum(result.report["failures_by_check"].values()) >= 1
    assert all(isinstance(v, int) for v in result.report["failures_by_check"].values())


def test_failures_by_check_uses_base_names_without_arguments():
    """Design D10: nombre base de la comprobación (sin los argumentos de pandera)."""
    result = policy(
        budget(budget_id="BUDGET-2024-0001", currency="JPY"),
        budget(budget_id="B-1"),
        budget(budget_id="BUDGET-2024-0003", total_amount=-1),
    )
    keys = set(result.report["failures_by_check"])
    assert keys == {
        "currency.isin",
        "budget_id.str_matches",
        "total_amount.greater_than_or_equal_to",
    }
    assert all("(" not in k for k in keys)
    assert {"str_matches", "isin", "greater_than_or_equal_to"} <= DISCARD_CHECKS


def test_empty_input_gives_three_empty_partitions_and_zero_report():
    """Requirement: Política (entrada vacía)."""
    result = validate_with_policy(clean_budget_records([]))
    assert result.valid.empty and result.quarantined.empty and result.discarded.empty
    assert result.report == {
        "input_rows": 0,
        "valid_rows": 0,
        "quarantined_rows": 0,
        "discarded_rows": 0,
        "failures_by_check": {},
    }
    json.dumps(result.report)


def test_non_unique_index_is_rejected():
    """Design D10: las particiones son cortes del DataFrame, el índice debe ser único."""
    df = pd.concat([clean_budget_records([budget()])] * 2)
    with pytest.raises(ValueError, match="unique index"):
        validate_with_policy(df)


# --- Demo ---


def test_cleaning_demo_runs_in_process_without_configuration(monkeypatch, capsys):
    """Requirement: Demo de limpieza / Scenario: Ejecución de la demo."""
    from tests.conftest import CONFIG_ENV_VARS
    from tests.ingestion.support import load_script

    for var in CONFIG_ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    demo = load_script("demo_cleaning_s06")
    assert demo.main() == 0
    out = capsys.readouterr().out
    assert "Budget files read: 6" in out
    assert "Rows after cleaning and deduplication: 5" in out
    assert "Discarded rows (1)" in out and "BUDGET-2024-0004" in out
    assert '"valid_rows": 4' in out and '"discarded_rows": 1' in out
