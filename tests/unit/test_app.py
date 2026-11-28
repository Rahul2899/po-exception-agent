"""Endpoint tests on a temporary store (rule reader, no network)."""

import io
import json
import re
import time
from collections.abc import Iterator
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from poagent.api import main
from poagent.api.worker import Worker
from poagent.config import Config, load_config
from poagent.extract import LLMExtractor
from poagent.ingest import render_pdf
from poagent.llm import BudgetExceededError, LLMError, LLMReply

BASE = Path(__file__).parents[2]
CASES = BASE / "data" / "cases"
H = {main.CLIENT_HEADER: "web"}
SEEDS = [
    CASES / "golden/g14_price_5pct_above",
    CASES / "demo/d19_confirmation_first",
    CASES / "demo/d20_repeat_identical",
]
D01, D03 = CASES / "demo/d01_clean_order", CASES / "demo/d03_long_order_multi_page"
# in the order the pipeline runs them: confidence is scored before the rules decide
RUN_ORDER = ["ingest", "extract", "verify", "normalise", "match", "confidence", "decide", "draft"]


def config(tmp: Path) -> Config:
    cfg = load_config(BASE / "config.yaml")
    cfg.app.db_path, cfg.app.uploads_dir = str(tmp / "app.db"), str(tmp / "uploads")
    cfg.autonomy.mailbox_dir, cfg.autonomy.outbox_dir = str(tmp / "mailbox"), str(tmp / "outbox")
    cfg.data.root = str(BASE / "data")
    return cfg


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = main.create_app(config(tmp_path), live=False, cases=SEEDS)
    with TestClient(app) as c:
        wait_idle(c)
        yield c


def wait_idle(c: TestClient, timeout_s: float = 90.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        body = c.get("/api/documents?limit=200").json()
        pending = body["counts"]["processing"] > 0 or any(
            d["status"] in {"processing", "auto_accepted", "ask_supplier"} for d in body["items"]
        )
        if not pending:
            return
        time.sleep(0.05)
    raise AssertionError("documents still processing")


def events(c: TestClient, doc_id: str) -> list[tuple[str, Any]]:
    found, kind = [], ""
    with c.stream("GET", f"/api/documents/{doc_id}/events") as stream:
        for line in stream.iter_lines():
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: "):
                found.append((kind, json.loads(line[6:])))
    return found


def upload(c: TestClient, files: list[tuple[str, bytes]], email_text: str = "") -> dict[str, Any]:
    r = c.post(
        "/api/documents",
        headers=H,
        data={"email_text": email_text},
        files=[("files[]", (name, content)) for name, content in files],
    )
    assert r.status_code == 202, r.text
    doc_id = r.json()["id"]
    assert events(c, doc_id)[-1][0] == "done"
    return c.get(f"/api/documents/{doc_id}").json()  # type: ignore[no-any-return]


def png_of(pdf: Path, fmt: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    render_pdf(pdf, 150)[0].convert("RGB").save(buffer, format=fmt)
    return buffer.getvalue()


# ---- inbox and seeding ----------------------------------------------------------------------


def test_the_seeded_inbox_is_decided_newest_first(client: TestClient) -> None:
    body = client.get("/api/documents").json()
    assert body["total"] == 3 and body["counts"]["processing"] == 0
    assert [d["source"] for d in body["items"]] == ["seed"] * 3
    assert body["items"][0]["filename"] == "AB-2027-35220.pdf"  # the number printed on it
    assert body["items"][0]["flags"] == []  # seed cases are decided on their own
    assert body["items"][2]["status"] == "needs_review"
    assert client.get("/api/documents", params={"status": "needs_review"}).json()["total"] == 1
    assert client.get("/api/documents", params={"q": "Kellerbauer zzz"}).json()["total"] == 0


def test_seed_without_a_recorded_reply_falls_back_and_says_so(client: TestClient) -> None:
    doc = client.get("/api/documents").json()["items"][0]
    activity = [a["text"] for a in client.get(f"/api/documents/{doc['id']}").json()["activity"]]
    assert doc["reader"] == "rule-based reader"
    assert any("no recorded AI answer" in t for t in activity)


def test_status(client: TestClient) -> None:
    assert client.get("/api/status").json() == {
        "reader": "rule-based reader",
        "model_ready": False,
        "documents": 3,
        "version": "0.1.0",
        "gate": 0.9,  # autonomy.book_min_confidence, for the confidence meter
    }


# ---- uploads, one per file type -------------------------------------------------------------


def test_upload_pdf_streams_stages_in_order_and_draws_boxes(client: TestClient) -> None:
    r = client.post(
        "/api/documents",
        headers=H,
        data={"email_text": (D03 / "email.txt").read_text()},
        files=[("files[]", ("AB-2027.pdf", (D03 / "attachment.pdf").read_bytes()))],
    )
    doc_id = r.json()["id"]
    seen = events(client, doc_id)
    assert [d["name"] for k, d in seen if k == "stage"] == RUN_ORDER
    assert seen[-1][0] == "done" and seen[-1][1]["status"] == "needs_review"
    assert events(client, doc_id) == seen  # a late subscriber gets the same events
    doc = client.get(f"/api/documents/{doc_id}").json()
    assert doc["filename"] == "AB-2027.pdf" and len(doc["pages"]) == 3
    assert {b["field"] for b in doc["pages"][0]["boxes"]} >= {"quantity", "unit_price", "item"}
    assert client.get(doc["pages"][0]["image_url"]).headers["content-type"] == "image/png"
    assert client.get(f"/api/documents/{doc_id}/pages/9.png").status_code == 404
    assert client.get(doc["attachment_url"]).content.startswith(b"%PDF")


@pytest.mark.parametrize(("name", "fmt"), [("scan.png", "PNG"), ("scan.jpg", "JPEG")])
def test_upload_image_is_read_by_ocr_with_boxes(client: TestClient, name: str, fmt: str) -> None:
    doc = upload(
        client, [(name, png_of(D01 / "attachment.pdf", fmt))], (D01 / "email.txt").read_text()
    )
    assert "scanned" in doc["flags"] and doc["po_number"] == "4500000014"
    assert doc["pages"] and doc["pages"][0]["boxes"]


def test_upload_plain_email_text(client: TestClient) -> None:
    text = (CASES / "golden/g13_short_confirmation/email.txt").read_bytes()
    doc = upload(client, [("mail.txt", text)])
    assert doc["status"] == "needs_review" and doc["title"] == "Less than ordered"
    assert doc["pages"] == [] and doc["changes"][0]["difference"] == "-660 pcs (-30.0%)"


def test_upload_eml_reads_body_and_first_pdf(client: TestClient) -> None:
    message = EmailMessage()
    message["From"], message["Subject"] = "orders@supplier.example", "Confirmation"
    message.set_content((D01 / "email.txt").read_text())
    pdf = (D01 / "attachment.pdf").read_bytes()
    message.add_attachment(pdf, maintype="application", subtype="pdf", filename="AB.pdf")
    message.add_attachment(pdf, maintype="application", subtype="pdf", filename="second.pdf")
    doc = upload(client, [("mail.eml", message.as_bytes())])
    assert doc["status"] == "posted" and doc["filename"] == "AB.pdf" and doc["pages"]
    assert doc["handled_by"] == "agent" and doc["erp"]["lines"] == 1
    assert doc["email_text"].startswith("From: orders@supplier.example")
    assert any("not read: second.pdf" in a["text"] for a in doc["activity"])


def test_an_upload_is_compared_with_earlier_confirmations(client: TestClient) -> None:
    case = CASES / "demo/d21_repeat_changed"
    doc = upload(
        client,
        [("AB.pdf", (case / "attachment.pdf").read_bytes())],
        (case / "email.txt").read_text(),
    )
    assert "follow_up" in doc["flags"] and doc["status"] == "waiting_supplier"
    assert doc["outbox"]["to"] == "vertrieb@sonnreuther-verpackungen.example"  # vendor master
    named = "The quantity is 2,200 now; it was 2,450 in the confirmation of 21 Mar 2027"
    assert doc["lines"][0]["reason"] == f"{named} (AB-2027-35220.pdf)"
    asked = "Asked the supplier about item 1's quantity and item 2's delivery date at "
    assert re.fullmatch(re.escape(asked) + r"\d\d:\d\d; waiting for the reply\.", doc["decision"])
    user_text = json.dumps([doc["decision"], doc["lines"], doc["activity"], doc["stages"]])
    assert "d20_" not in user_text and "upload-" not in user_text and "d21_" not in user_text


def test_an_unrelated_document_needs_review_with_a_plain_reason(client: TestClient) -> None:
    doc = upload(client, [("notes.txt", b"Team lunch on Friday, please bring salad.")])
    assert (doc["status"], doc["title"]) == ("needs_review", "No order number found")
    assert "po_not_found" in doc["flags"]


# ---- actions and links ----------------------------------------------------------------------


def first(client: TestClient, status: str) -> str:
    return client.get("/api/documents", params={"status": status}).json()["items"][0]["id"]  # type: ignore[no-any-return]


def act(client: TestClient, doc_id: str, **body: Any) -> Any:
    return client.post(f"/api/documents/{doc_id}/actions", headers=H, json=body)


def test_approve_books_and_moves_to_approved_then_409(client: TestClient) -> None:
    doc_id = first(client, "needs_review")
    done = act(client, doc_id, action="approve", note="ok by phone").json()
    assert (done["status"], done["handled_by"], done["erp"]["lines"]) == ("approved", "person", 2)
    assert done["activity"][-1]["text"].startswith("Approved; booked to ERP: 2 items.")
    assert "ok by phone" in done["activity"][-1]["text"] and done["activity"][-1]["who"] == "buyer"
    again = act(client, doc_id, action="approve")
    assert again.status_code == 409 and "approved cannot be approved" in again.json()["detail"]
    reopened = act(client, doc_id, action="reopen").json()
    assert (reopened["status"], reopened["erp"], reopened["handled_by"]) == (
        "needs_review",
        None,
        None,
    )
    assert act(client, doc_id, action="reject").json()["status"] == "rejected"


def test_ask_supplier_sends_the_edited_email_to_the_outbox(
    client: TestClient, tmp_path: Path
) -> None:
    doc_id = first(client, "needs_review")
    done = act(client, doc_id, action="ask_supplier", email={"subject": "S", "body": "B"}).json()
    assert done["status"] == "waiting_supplier" and done["draft_email"]["body"] == "B"
    assert done["outbox"]["subject"] == "S" and done["handled_by"] == "person"
    assert done["activity"][-1]["text"] == "Asked the supplier: S (sent to the outbox)."
    assert b"Subject: S" in (tmp_path / "outbox" / f"{doc_id}.eml").read_bytes()


@pytest.mark.parametrize(
    ("action", "status"),
    [("approve", "approved"), ("reject", "rejected"), ("reopen", "needs_review")],
)
def test_a_document_waiting_for_the_supplier_can_be_finished(
    client: TestClient, action: str, status: str
) -> None:
    doc_id = first(client, "needs_review")
    act(client, doc_id, action="ask_supplier", email={"subject": "S", "body": "B"})
    done = act(client, doc_id, action=action)
    assert done.status_code == 200 and done.json()["status"] == status
    assert done.json()["outbox"]["body"] == "B"  # what was sent stays sent


def test_a_booked_document_cannot_be_approved_again(client: TestClient) -> None:
    assert act(client, first(client, "posted"), action="approve").status_code == 409


def test_link_decides_again_against_another_order(client: TestClient) -> None:
    unknown = (CASES / "golden/g10_unknown_po_number/email.txt").read_bytes()
    doc = upload(client, [("mail.txt", unknown)])
    assert doc["title"] == "Order 4500001999 not found"
    url = f"/api/documents/{doc['id']}/link"
    assert client.post(url, headers=H, json={"po_number": "12"}).status_code == 400
    assert client.post(url, headers=H, json={"po_number": "4599999999"}).status_code == 404
    linked = client.post(url, headers=H, json={"po_number": "4500000006"}).json()
    assert linked["po_number"] == "4500000006" and linked["order"]["po_number"] == "4500000006"
    assert "po_not_found" not in linked["flags"]
    assert any(a["text"] == "Linked to order 4500000006." for a in linked["activity"])


# ---- orders, search, samples, quality ---------------------------------------------------------


def test_orders_list_and_detail(client: TestClient) -> None:
    body = client.get("/api/orders", params={"q": "4500000090"}).json()
    assert body["total"] == 1 and body["items"][0]["status"] == "confirmed"
    detail = client.get("/api/orders/4500000090").json()
    assert detail["lines"][0]["confirmed_quantity"] == detail["lines"][0]["quantity"]
    assert detail["documents"][0]["filename"] == "AB-2027-35220.pdf"
    assert client.get("/api/orders/123").status_code == 404
    assert client.get("/api/orders/..%2F..%2Fetc").status_code == 404


def test_search_prefix_groups_and_exact_po(client: TestClient) -> None:
    hits = client.get("/api/search", params={"q": "4500000090"}).json()["hits"]
    assert (hits[0]["kind"], hits[0]["id"]) == ("order", "4500000090")
    assert any(h["kind"] == "document" for h in hits)
    kinds = [h["kind"] for h in client.get("/api/search", params={"q": "Luftpolst"}).json()["hits"]]
    assert "document" in kinds and "item" in kinds and len(kinds) <= 20
    assert client.get("/api/search", params={"q": '  "* '}).json() == {"hits": []}


def test_samples_download_and_submit(client: TestClient) -> None:
    listed = client.get("/api/samples").json()
    assert {s["kind"] for s in listed} == {"pdf", "scan", "email"}
    pdf = next(s for s in listed if s["kind"] == "pdf")
    assert client.get(pdf["download_url"]).content.startswith(b"%PDF")
    r = client.post(f"/api/samples/{pdf['id']}/submit", headers=H)
    assert r.status_code == 202 and events(client, r.json()["id"])[-1][0] == "done"
    assert client.get(f"/api/documents/{r.json()['id']}").json()["source"] == "sample"
    assert client.get("/api/samples/..%2Fsecret/file").status_code == 404


def test_quality_summary(client: TestClient) -> None:
    body = client.get("/api/quality").json()
    assert set(body["targets"]) == {"met", "not_proven", "missed"}
    rate = body["summary"]["unsafe_auto_accept"]
    assert rate["k"] <= rate["n"] and rate["low"] <= rate["rate"] <= rate["high"]
    assert body["summary"]["stress_unsafe_without_gate"]["n"] > 0
    assert body["summary"]["stress_unsafe_naive"]["n"] > 0
    assert body["summary"]["unsafe_documents"]["n"] <= body["summary"]["documents"]
    assert client.get(body["report_url"]).status_code == 200


# ---- errors and guards ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "doc_id", ["doc_00000000000000000000000000", "../../etc/passwd", "x" * 300]
)
def test_unknown_or_malformed_ids_are_404(client: TestClient, doc_id: str) -> None:
    for path in ("", "/file", "/events", "/pages/1.png"):
        assert client.get(f"/api/documents/{doc_id}{path}").status_code == 404


@pytest.mark.parametrize(
    ("files", "status", "words"),
    [
        ([("tool.exe", b"MZ")], 415, "only PDF"),
        ([("fake.pdf", b"hello")], 415, "not a valid PDF"),
        ([], 400, "Upload a file"),
        ([("big.txt", b"x" * (2048 * 1024 + 1))], 413, "larger than"),
    ],
)
def test_bad_uploads(
    client: TestClient, files: list[tuple[str, bytes]], status: int, words: str
) -> None:
    r = client.post(
        "/api/documents",
        headers=H,
        files=[("files[]", f) for f in files] or None,
        data={"email_text": ""},
    )
    assert r.status_code == status and words in r.json()["detail"]


def test_an_uploaded_file_name_cannot_leave_its_folder(client: TestClient, tmp_path: Path) -> None:
    doc = upload(client, [("../../evil.txt", b"hello")])
    assert doc["filename"] == "evil.txt"
    assert not (tmp_path / "evil.txt").exists() and not (tmp_path.parent / "evil.txt").exists()


@pytest.mark.parametrize(
    "headers",
    [{}, {**H, "Origin": "https://evil.example"}],
)
def test_posts_need_our_client(client: TestClient, headers: dict[str, str]) -> None:
    doc_id = first(client, "needs_review")
    assert (
        client.post(
            f"/api/documents/{doc_id}/actions", headers=headers, json={"action": "accept"}
        ).status_code
        == 403
    )
    assert client.post("/api/samples/clean-order/submit", headers=headers).status_code == 403


def test_a_bad_action_is_a_plain_400(client: TestClient) -> None:
    r = act(client, first(client, "needs_review"), action="delete")
    assert r.status_code == 400 and isinstance(r.json()["detail"], str)


def test_cors_allows_localhost(client: TestClient) -> None:
    r = client.options(
        "/api/documents",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"},
    )
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_reset_is_local_only_and_reseeds(tmp_path: Path) -> None:
    app = main.create_app(config(tmp_path), live=False, cases=SEEDS[:1])
    with TestClient(app, client=("127.0.0.1", 5000)) as local:
        wait_idle(local)
        assert TestClient(app).post("/api/admin/reset", headers=H).status_code == 403  # remote
        upload(local, [("a.txt", b"hello")])
        assert local.post("/api/admin/reset", headers=H).json() == {"documents": 1}
        wait_idle(local)
        assert local.get("/api/documents").json()["total"] == 1


# ---- model failures and crashes ---------------------------------------------------------------


class FailingClient:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def complete(self, *args: Any, **kwargs: Any) -> LLMReply:
        raise self.error


@pytest.mark.parametrize(
    ("error", "why"),
    [
        (LLMError("key sk-secret rejected"), "did not give a usable answer"),
        (BudgetExceededError("cap reached"), "budget is used up"),
    ],
)
def test_a_failing_model_falls_back_to_the_rule_reader(
    client: TestClient, error: Exception, why: str
) -> None:
    worker: Worker = client.app.state.services.worker  # type: ignore[attr-defined]
    rule = worker.contexts["rule"]
    cfg = rule.cfg
    worker.contexts["live"] = rule.model_copy(
        update={"extractor": LLMExtractor(cfg, FailingClient(error)), "client": None}
    )
    doc = upload(
        client, [("mail.txt", (CASES / "golden/g13_short_confirmation/email.txt").read_bytes())]
    )
    texts = " ".join(a["text"] for a in doc["activity"])
    assert doc["reader"] == "rule-based reader" and doc["title"] == "Less than ordered"
    assert why in texts and "sk-secret" not in texts


class SlowExtractor:
    name = "slow model"

    def extract(self, doc: Any) -> list[Any]:
        time.sleep(3)
        return []


def test_a_slow_model_read_times_out_to_the_rule_reader(client: TestClient) -> None:
    worker: Worker = client.app.state.services.worker  # type: ignore[attr-defined]
    worker.cfg.autonomy.read_timeout_s = 0.2
    worker.contexts["live"] = worker.contexts["rule"].model_copy(
        update={"extractor": SlowExtractor()}
    )
    started = time.perf_counter()
    doc = upload(client, [("AB.pdf", (D01 / "attachment.pdf").read_bytes())])
    assert time.perf_counter() - started < 2.5  # not the 3 s the model would take
    assert (doc["status"], doc["reader"]) == ("posted", "rule-based reader")
    why = "The AI models could not be used (they took longer than 0.2 seconds), so the offline"
    assert any(a["text"].startswith(why) for a in doc["activity"])
    shown = [e["name"] for kind, e in events(client, doc["id"]) if kind == "stage"]
    assert "decide" in shown  # the rule reader's progress is shown, the late model's is not


def test_a_crash_becomes_a_failed_document(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("bug")

    monkeypatch.setattr("poagent.api.worker.build_view", boom)
    r = client.post("/api/documents", headers=H, data={"email_text": "hello"})
    doc_id = r.json()["id"]
    assert events(client, doc_id)[-1] == (
        "error",
        {"message": "The document could not be processed."},
    )
    doc = client.get(f"/api/documents/{doc_id}").json()
    assert doc["status"] == "failed" and doc["lines"] == []
    assert doc["activity"][-1]["text"] == (
        "Processing failed: an internal error (RuntimeError); the server log has the details."
    )
    assert act(client, doc_id, action="accept").status_code == 409


def test_an_image_that_is_not_one_is_refused(client: TestClient) -> None:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buffer, format="PNG")
    r = client.post("/api/documents", headers=H, files=[("files[]", ("x.jpg", buffer.getvalue()))])
    assert r.status_code == 415


def test_search_snippets_are_one_line(client: TestClient) -> None:
    hits = client.get("/api/search", params={"q": "Bestellung"}).json()["hits"]
    assert hits and all("\n" not in (h["snippet"] or "") for h in hits)


def test_stages_and_activity_speak_buyer_english(client: TestClient) -> None:
    doc = upload(client, [("AB.pdf", (D01 / "attachment.pdf").read_bytes())])
    summaries = [s["summary"] for s in doc["stages"]]
    assert summaries[1].startswith("Read by the offline reader: ")
    texts = summaries + [a["text"] for a in doc["activity"]]
    internal = [t for t in texts if "(s)" in t or "rule-based" in t or "upload-" in t]
    assert not internal and "ERP" not in " ".join(summaries)
    assert "Read by the offline reader." in texts
    assert [q["text"] for q in doc["quotes"] if q["where"] == "not found on the page"] == []
