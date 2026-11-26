"""The n8n intake workflow calls routes that exist and never mails the supplier."""

import json
from pathlib import Path
from typing import Any

from poagent.api import main
from poagent.shapes import STATUSES

WORKFLOW = Path(__file__).parents[2] / "integrations" / "n8n" / "workflow.json"


def nodes() -> dict[str, dict[str, Any]]:
    return {n["name"]: n for n in json.loads(WORKFLOW.read_text())["nodes"]}


def test_it_uploads_multipart_to_the_documents_route_with_the_client_header() -> None:
    post = nodes()["POST /api/documents"]["parameters"]
    assert post["method"] == "POST" and post["url"].endswith("/api/documents")
    assert post["contentType"] == "multipart-form-data"
    assert post["bodyParameters"]["parameters"][0]["name"] == "files[]"
    assert post["headerParameters"]["parameters"][0]["name"] == main.CLIENT_HEADER
    paths = {r.path for r in [*main.router.routes, *main.posting.routes]}  # type: ignore[attr-defined]
    assert {"/api/documents", "/api/documents/{doc_id}", "/api/documents/{doc_id}/events"} <= paths


def test_it_reads_the_result_after_the_events_and_branches_on_the_agent_statuses() -> None:
    found = nodes()
    assert found["Wait for the events to finish"]["parameters"]["url"].endswith("/events")
    assert "/api/documents/" in found["GET /api/documents/{id}"]["parameters"]["url"]
    rules = found["Route (status)"]["parameters"]["rules"]["values"]
    values = [r["conditions"]["conditions"][0]["rightValue"] for r in rules]
    assert values == ["posted", "waiting_supplier", "needs_review", "approved", "rejected"]
    assert set(values) <= set(STATUSES)
    outputs = json.loads(WORKFLOW.read_text())["connections"]["Route (status)"]["main"]
    targets = [found[o[0]["node"]]["type"] for o in outputs]
    assert len(outputs) == len(values) + 1  # plus the fallback (failed)
    assert targets[2] == targets[-1] == "n8n-nodes-base.emailSend"  # needs_review and failed


def test_a_daily_summary_reads_the_overview() -> None:
    url = nodes()["GET /api/overview"]["parameters"]["url"]
    assert url.endswith("/api/overview")
    assert "/api/overview" in {r.path for r in main.router.routes}  # type: ignore[attr-defined]


def test_mail_goes_to_the_buyer_never_to_the_supplier() -> None:
    mail = [n for n in nodes().values() if n["type"] == "n8n-nodes-base.emailSend"]
    assert [m["parameters"]["toEmail"] for m in mail] == ["={{ $env.BUYER_EMAIL }}"] * 2
    needs_you = nodes()["Tell the buyer: needs you"]["parameters"]["text"]
    assert "nothing has been sent to the supplier" in needs_you
