"""Stage 2: the extractor interface and the two-pass model extractor (the LLM only extracts)."""

import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple, Protocol

import structlog

from poagent.config import Config
from poagent.llm import BudgetExceededError, LLMClient, LLMError, complete_model
from poagent.models import ConfirmationExtract, ConfirmationLine, ExtractedField, RawDocument

log = structlog.get_logger()
PROMPT_FILE = Path(__file__).parents[2] / "prompts" / "extract.md"
_CONTRADICTION = re.compile(r"^CONTRADICTION line=(\d+) field=(\w+)")
PO_CONFLICT_NOTE = "CONFLICT po_number"  # an extractor writes this when the text names two POs
_COMPARED = ("supplier_item_code", "quantity", "unit", "unit_price", "delivery_date")


class Extractor(Protocol):
    name: str

    def extract(self, doc: RawDocument) -> list[ConfirmationExtract]:
        """One extract per pass; an empty list means the extraction failed."""
        ...


class LLMResult(NamedTuple):
    extracts: list[ConfirmationExtract]
    cost_usd: float
    error: str | None
    model_ms: float = 0.0  # time the model requests took (recorded for a replayed reply)


def reader_phrase(models: Sequence[str]) -> str:
    """How the screens name a reader: 'two AI models (Nemotron and Ernie)' or 'the offline
    reader'. The exact model ids stay in the technical details."""
    if not models:
        return "the offline reader"
    names = [m.split("/")[-1].split(":")[0].split("-")[0].capitalize() for m in models]
    count = {1: "an AI model", 2: "two AI models"}.get(len(names), f"{len(names)} AI models")
    return f"{count} ({' and '.join(names)})"


def contradiction_note(line_no: int, field: str, first: str, second: str) -> str:
    """The note an extractor writes when email and attachment disagree on one field."""
    return f'CONTRADICTION line={line_no} field={field} email="{first}" attachment="{second}"'


def contradiction_fields(extract: ConfirmationExtract) -> dict[int, list[str]]:
    """Field names with two values, by 0-based line index, read from the extract's notes."""
    found: dict[int, list[str]] = {}
    for note in extract.notes:
        if match := _CONTRADICTION.match(note):
            found.setdefault(int(match[1]) - 1, []).append(match[2])
    return found


def _value(field: ExtractedField) -> str:
    return re.sub(r"\s+", "", field.value or "").casefold()


def _line_agreement(first: ConfirmationLine, second: ConfirmationLine) -> float:
    same = [_value(getattr(first, n)) == _value(getattr(second, n)) for n in _COMPARED]
    return sum(same) / len(same)


def agreement_by_line(extracts: list[ConfirmationExtract]) -> list[float] | None:
    """Per line of the first pass: share of key fields the second pass reads the same."""
    if len(extracts) < 2:
        return None
    first, second = extracts[0], extracts[1]
    by_code = {_value(line.supplier_item_code): line for line in second.lines}
    shares = []
    for i, line in enumerate(first.lines):
        twin = by_code.get(_value(line.supplier_item_code)) or (
            second.lines[i] if i < len(second.lines) else None
        )
        shares.append(_line_agreement(line, twin) if twin else 0.0)
    return shares


class LLMExtractor:
    """Two passes with two different models, same prompt; invalid output is retried once.
    `models` replaces the two configured models (one model gives a single-pass extractor).
    """

    def __init__(self, cfg: Config, client: LLMClient, models: Sequence[str] = ()) -> None:
        self.cfg = cfg
        self.client = client
        self.models = list(models) or [cfg.models.extract_primary, cfg.models.extract_secondary]
        self.name = "+".join(self.models)

    def extract(self, doc: RawDocument) -> list[ConfirmationExtract]:
        """Both passes; an empty list when no pass produced a valid result."""
        return self.extract_with_cost(doc).extracts

    def extract_with_cost(self, doc: RawDocument, images: Sequence[bytes] = ()) -> LLMResult:
        """Run both passes (with page images for a poor scan) and report cost and any error."""
        schema = json.dumps(ConfirmationExtract.model_json_schema())
        system = f"{PROMPT_FILE.read_text(encoding='utf-8')}\n\nJSON schema of the reply:\n{schema}"
        user = _user_message(doc, bool(images))
        results: list[ConfirmationExtract] = []
        cost, model_ms, errors = 0.0, 0.0, []
        for model in self.models:
            try:
                value, spent, took = complete_model(
                    self.client, model, system, user, ConfirmationExtract, images=images
                )
            except BudgetExceededError:
                raise
            except LLMError as error:
                log.warning("extract_pass_failed", model=model, error=str(error)[:200])
                errors.append(f"{model}: {error}")
                continue
            cost += spent
            model_ms += took
            results.append(value.model_copy(update={"doc_id": doc.doc_id}))
        failure = "; ".join(errors) if not results else None
        return LLMResult(results, cost, failure, model_ms)


def _user_message(doc: RawDocument, with_images: bool) -> str:
    """The document as data: email and attachment in separate, labelled blocks."""
    note = "Page images of the attachment are attached; the OCR text below may contain errors.\n"
    return (
        f"doc_id: {doc.doc_id}\n{note if with_images else ''}"
        f"<email>\n{doc.email_text}\n</email>\n<attachment>\n{doc.attachment_text}\n</attachment>"
    )
