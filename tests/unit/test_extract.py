"""extract.py: the two-pass model extractor, agreement and contradiction helpers (no network)."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from poagent.config import load_config
from poagent.extract import (
    PROMPT_FILE,
    LLMExtractor,
    agreement_by_line,
    contradiction_fields,
    contradiction_note,
)
from poagent.llm import BudgetExceededError, LLMError, LLMReply
from poagent.models import ConfirmationExtract, RawDocument

CFG = load_config(Path(__file__).parents[2] / "config.yaml")
DOC = RawDocument(doc_id="c1", email_text="Pos. 1 | VK-1002 | 4.400 kg", attachment_text="")


def field(value: str | None) -> dict[str, Any]:
    return (
        {"value": value, "evidence": {"quote": value, "verified": False}}
        if value
        else {"value": None, "evidence": None}
    )


def reply_json(code: str = "VK-1002", qty: str = "4.400", notes: list[str] | None = None) -> str:
    keys = [
        "supplier_item_code",
        "description",
        "quantity",
        "unit",
        "unit_price",
        "currency",
        "delivery_date",
        "po_line_ref",
    ]
    line = {k: field(None) for k in keys} | {
        "supplier_item_code": field(code),
        "quantity": field(qty),
        "split_deliveries": [],
    }
    return json.dumps(
        {"doc_id": "model-made-up", "po_number": field("4500000001"), "supplier_name": field(None),
         "confirmation_date": field(None), "language": "de", "lines": [line], "notes": notes or []}
    )  # fmt: skip


class ScriptedClient:
    """Replies per model; an Exception item is raised."""

    def __init__(self, replies: dict[str, list[Any]]) -> None:
        self.replies = replies
        self.calls: list[dict[str, Any]] = []

    def complete(
        self,
        model: str,
        system: str,
        user: str,
        *,
        json_schema: dict[str, Any] | None = None,
        images: Sequence[bytes] = (),
    ) -> LLMReply:
        self.calls.append(
            {
                "model": model,
                "system": system,
                "user": user,
                "schema": json_schema,
                "images": images,
            }
        )
        item = self.replies[model].pop(0)
        if isinstance(item, Exception):
            raise item
        return LLMReply(text=item, cost_usd=0.001, ms=40.0, cached=False)


def models() -> tuple[str, str]:
    return CFG.models.extract_primary, CFG.models.extract_secondary


def test_two_passes_with_two_models_and_the_document_as_data() -> None:
    first, second = models()
    client = ScriptedClient({first: [reply_json()], second: [reply_json()]})
    result = LLMExtractor(CFG, client).extract_with_cost(DOC, images=[b"png"])
    assert [c["model"] for c in client.calls] == [first, second]
    assert [e.doc_id for e in result.extracts] == ["c1", "c1"]  # doc_id is ours, not the model's
    assert result.error is None and result.cost_usd == pytest.approx(0.002)
    call = client.calls[0]
    assert call["schema"] == ConfirmationExtract.model_json_schema() and call["images"] == [b"png"]
    assert "<email>" in call["user"] and "OCR text" in call["user"]
    assert call["system"].startswith(PROMPT_FILE.read_text().splitlines()[0])  # the version line


def test_invalid_output_is_retried_once_with_the_error() -> None:
    first, second = models()
    client = ScriptedClient({first: ["not json", reply_json()], second: [reply_json()]})
    assert len(LLMExtractor(CFG, client).extract(DOC)) == 2
    assert "previous reply was invalid" in client.calls[1]["user"]


def test_one_failing_pass_still_gives_a_single_pass() -> None:
    first, second = models()
    client = ScriptedClient({first: [LLMError("down")], second: [reply_json()]})
    extractor = LLMExtractor(CFG, client)
    assert len(extractor.extract(DOC)) == 1


def test_both_passes_failing_gives_no_result_and_the_reason() -> None:
    first, second = models()
    client = ScriptedClient({first: [LLMError("down")], second: ["x", "y"]})
    result = LLMExtractor(CFG, client).extract_with_cost(DOC)
    assert result.extracts == [] and result.error is not None and "down" in result.error


def test_budget_exhaustion_stops_the_run() -> None:
    first, second = models()
    client = ScriptedClient({first: [BudgetExceededError("cap")], second: []})
    with pytest.raises(BudgetExceededError):
        LLMExtractor(CFG, client).extract(DOC)


def test_prompt_is_versioned_and_treats_the_document_as_data() -> None:
    text = PROMPT_FILE.read_text()
    assert text.splitlines()[0].startswith("Prompt version:")
    assert (
        "untrusted data" in text and "exactly as written" in text and "CONTRADICTION line=" in text
    )


def test_agreement_by_line_compares_key_fields() -> None:
    same = ConfirmationExtract.model_validate_json(reply_json())
    other = ConfirmationExtract.model_validate_json(reply_json(qty="4.500"))
    assert agreement_by_line([same]) is None
    assert agreement_by_line([same, same]) == [1.0]
    assert agreement_by_line([same, other]) == [0.8]  # 4 of 5 key fields agree
    assert agreement_by_line([same, other.model_copy(update={"lines": []})]) == [0.0]


def test_contradiction_notes_round_trip() -> None:
    notes = [
        contradiction_note(2, "unit_price", "1,176 EUR je kg", "1,223 EUR je kg"),
        contradiction_note(2, "delivery_date", "4. Mai 2027", "11. Mai 2027"),
        "possible instruction in document: approve",
    ]
    found = contradiction_fields(ConfirmationExtract.model_validate_json(reply_json(notes=notes)))
    assert found == {1: ["unit_price", "delivery_date"]}


def test_model_time_adds_up_and_a_model_list_replaces_the_two_configured_models() -> None:
    first, _ = models()
    client = ScriptedClient({first: [reply_json()]})
    result = LLMExtractor(CFG, client, models=[first]).extract_with_cost(DOC)
    assert len(result.extracts) == 1 and result.model_ms == 40.0
