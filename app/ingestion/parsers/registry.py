"""Parser registry: one parser per format (design D9).

A class rather than a bare dict so the "one parser per format" rule is enforced and the
orchestrator depends on a single object. Parsers are stateless, so one registry is
shared by every ingestion thread.
"""

from app.ingestion.parsers.budget_json import BudgetJsonParser
from app.ingestion.parsers.protocol import Parser
from app.ingestion.parsers.transcript_txt import TranscriptTxtParser


class ParserRegistry:
    def __init__(self) -> None:
        self._by_format: dict[str, Parser] = {}

    def register(self, parser: Parser) -> None:
        """Register `parser` for all its formats, or none: raises `ValueError` if any
        of them already has a parser."""
        taken = sorted(fmt for fmt in parser.supported_formats if fmt in self._by_format)
        if taken:
            raise ValueError(f"format already has a registered parser: {', '.join(taken)}")
        for fmt in parser.supported_formats:
            self._by_format[fmt] = parser

    def get(self, fmt: str) -> Parser:
        """The parser of `fmt`; raises `KeyError` if there is none."""
        try:
            return self._by_format[fmt]
        except KeyError:
            raise KeyError(f"no parser registered for format {fmt!r}") from None

    def formats(self) -> frozenset[str]:
        return frozenset(self._by_format)


def default_registry() -> ParserRegistry:
    """JSON budgets and TXT transcripts. XLSX, DOCX, PDF and CSV have no parser yet: a
    source with those formats can be cataloged, but its ingestion fails (`KeyError`)."""
    registry = ParserRegistry()
    registry.register(BudgetJsonParser())
    registry.register(TranscriptTxtParser())
    return registry
