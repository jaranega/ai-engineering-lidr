"""Fixtures of the ingestion, cleaning and PII suites (design D14)."""

import socket

import pytest


@pytest.fixture(autouse=True)
def _ingestion_network_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any implicit network access (e.g. tldextract's suffix list, a spaCy download) fails.

    Scoped to `tests/ingestion/`: `socket.connect` and `getaddrinfo` raise, so a library of
    the `data` group cannot silently reach the network (spec `ci-pipeline` / "Suite de la
    ingesta sin red").
    """

    def blocked(*args, **kwargs):
        raise AssertionError("Implicit network access attempted in an ingestion test")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
