"""The autonomous agent in the app: policy outcomes, undo, overview, seeding and live events."""

import asyncio
import json
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email import message_from_bytes, policy
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_app import CASES, SEEDS, H, act, config, first, upload, wait_idle

from poagent.api import main
from poagent.api.details import Services
from poagent.api.events import Broadcast
from poagent.shapes import Activity
from poagent.store import ACTIONS

D21 = CASES / "demo/d21_repeat_changed"
NOW = datetime(
    2025, 11, 25, 0, 5, tzinfo=UTC
)  # just after midnight UTC: a calendar-day count restarts here


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    cfg = config(tmp_path)
    cfg.feed.seed_hours = 0.1  # the seeds arrive in the six minutes before NOW
    with TestClient(main.create_app(cfg, live=False, cases=SEEDS, clock=lambda: NOW)) as c:
        wait_idle(c)
        yield c


def services(client: TestClient) -> Services:
    return client.app.state.services  # type: ignore[attr-defined, no-any-return]


def texts(doc: dict[str, Any]) -> list[str]:
    return [a["text"] for a in doc["activity"]]


# ---- policy outcomes per route ----------------------------------------------------------------


def test_each_route_ends_where_the_policy_says(client: TestClient) -> None:
    items = {d["title"]: d for d in client.get("/api/documents").json()["items"]}
    review = items["Price 5% above order on 1 of 2 items"]
    assert (review["status"], review["handled_by"], review["erp"]) == ("needs_review", None, None)
    booked = [d for d in items.values() if d["status"] == "posted"]
    assert booked and all(d["handled_by"] == "agent" and d["erp"]["lines"] for d in booked)
    detail = client.get(f"/api/documents/{booked[0]['id']}").json()
    assert texts(detail)[-1].startswith("Booked to ERP: ")
    assert "confidence 1.00; rule: every item within tolerance" in texts(detail)[-1]
    waiting = client.get(f"/api/documents/{review['id']}").json()
    assert texts(waiting)[-1] == (
        "Waiting for you: Price 5% above order on 1 of 2 items"
        " (confidence 1.00; rule: the checks need a person)."
    )


def test_a_query_goes_to_the_outbox_and_names_every_issue(
    client: TestClient, tmp_path: Path
) -> None:
    doc = upload(
        client, [("AB.pdf", (D21 / "attachment.pdf").read_bytes())], (D21 / "email.txt").read_text()
    )
    assert (doc["status"], doc["handled_by"]) == ("waiting_supplier", "agent")
    assert texts(doc)[-1].startswith(f"Asked the supplier: {doc['outbox']['subject']} (confidence")
    sent = message_from_bytes(
        (tmp_path / "outbox" / f"{doc['id']}.eml").read_bytes(), policy=policy.default
    )
    assert (
        sent["To"] == "vertrieb@sonnreuther-verpackungen.example"  # the vendor master's address
        and sent["From"] == "purchasing@buyer.example"
    )
    body = sent.get_body().get_content()  # type: ignore[union-attr]
    asked = [line["line"] for line in doc["lines"] if line["route"] == "ask_supplier"]
    assert asked == [1, 2]
    for n, word in zip(asked, ("Menge", "Liefertermin"), strict=True):
        assert any(f"Position {n}" in row and word in row for row in body.splitlines())
    assert body.strip() == doc["outbox"]["body"].strip()


def test_reopen_undoes_a_booking_with_an_audit_entry(client: TestClient) -> None:
    doc_id = first(client, "posted")
    reopened = act(client, doc_id, action="reopen", note="wrong price list").json()
    assert (reopened["status"], reopened["erp"], reopened["handled_by"]) == (
        "needs_review",
        None,
        None,
    )
    assert texts(reopened)[-1] == "Reopened. The ERP booking was undone. Note: wrong price list"
    audit = [(e.action, e.actor) for e in services(client).store.erp.audit_log()]
    assert ("book", "agent") in audit and ("unbook", "buyer") in audit
    again = act(client, doc_id, action="approve").json()
    assert again["status"] == "approved" and again["erp"]["lines"] >= 1  # booked once again


def test_rejecting_a_booked_document_undoes_the_booking(client: TestClient) -> None:
    doc_id = first(client, "posted")
    done = act(client, doc_id, action="reject").json()
    assert (done["status"], done["erp"], done["handled_by"]) == ("rejected", None, "person")
    assert texts(done)[-1] == "Rejected the confirmation. The ERP booking was undone."


def test_the_order_price_and_quantity_never_change(client: TestClient) -> None:
    before = client.get("/api/orders/4500000090").json()["lines"]
    act(client, first(client, "needs_review"), action="approve")
    act(client, first(client, "posted"), action="reopen")
    after = client.get("/api/orders/4500000090").json()["lines"]
    keep = [(line["quantity"], line["unit_price"]) for line in before]
    assert keep == [(line["quantity"], line["unit_price"]) for line in after]


# ---- seeding and overview ---------------------------------------------------------------------


def test_the_seed_is_this_morning_so_far(client: TestClient) -> None:
    items = client.get("/api/documents").json()["items"]
    times = [datetime.fromisoformat(d["received_at"]) for d in items]
    assert all(NOW - timedelta(hours=0.1) <= t <= NOW for t in times) and times == sorted(
        times, reverse=True
    )
    doc = client.get(f"/api/documents/{items[-1]['id']}").json()
    handled = times[-1] + timedelta(minutes=1)
    assert {a["at"] for a in doc["activity"]} == {handled.isoformat()}


def test_the_overview_counts_the_last_24_hours(client: TestClient) -> None:
    body = client.get("/api/overview").json()
    assert body["last_24h"] == {
        "received": 3,
        "handled_automatically": 2,
        "booked": 2,
        "asked_supplier": 0,
        "needs_review": 1,
    }
    assert body["automation_rate"] == 0.667
    assert [(c["kind"], c["status"]) for c in body["connectors"]] == [
        ("mailbox", "connected"),
        ("erp", "connected"),
        ("outbox", "connected"),
    ]
    assert body["connectors"][1]["last_event_at"] and body["connectors"][2]["last_event_at"] is None
    assert body["feed"] == {"running": False, "interval_s": 20.0}
    assert 0 < len(body["recent"]) <= 30 and all(a["document_id"] for a in body["recent"])
    assert body["recent"] == sorted(body["recent"], key=lambda a: a["at"], reverse=True)
    act(client, first(client, "needs_review"), action="approve")
    counts = client.get("/api/overview").json()["last_24h"]
    assert (counts["booked"], counts["needs_review"], counts["handled_automatically"]) == (3, 0, 2)


@pytest.mark.parametrize(
    ("later", "received"),
    [(timedelta(hours=23, minutes=50), 3), (timedelta(hours=24, minutes=10), 0)],
)
def test_the_overview_window_rolls_with_the_clock(
    client: TestClient, later: timedelta, received: int
) -> None:
    services(client).clock = lambda: NOW + later
    assert client.get("/api/overview").json()["last_24h"]["received"] == received


def test_the_overview_shows_only_actions_named_by_supplier_and_order(client: TestClient) -> None:
    act(client, first(client, "posted"), action="reopen")
    recent = client.get("/api/overview").json()["recent"]
    assert recent and all(a["text"].startswith(ACTIONS) for a in recent)
    assert all(a["supplier"] and a["po_number"] and a["document_id"] for a in recent)
    assert recent == sorted(recent, key=lambda a: a["at"], reverse=True)
    assert recent[0]["text"].startswith("Reopened.") and recent[0]["who"] == "buyer"
    doc = client.get(f"/api/documents/{recent[0]['document_id']}").json()
    assert any(t.startswith(("Read by", "Decision: ")) for t in texts(doc))  # kept in its own log


def test_the_overview_keeps_the_latest_thirty_actions(client: TestClient) -> None:
    store = services(client).store
    doc_id = first(client, "posted")
    for minute in range(40):
        store.log(doc_id, "system", "Decision: internal.", f"2099-01-01T00:{minute:02d}:00+00:00")
        store.log(doc_id, "buyer", f"Reopened. {minute}", f"2099-01-01T00:{minute:02d}:30+00:00")
    recent = client.get("/api/overview").json()["recent"]
    assert [a["text"] for a in recent] == [f"Reopened. {m}" for m in range(39, 9, -1)]


def test_a_message_for_an_order_the_agent_asked_about_is_the_reply(client: TestClient) -> None:
    files = [("AB.pdf", (D21 / "attachment.pdf").read_bytes())]
    asked = upload(client, files, (D21 / "email.txt").read_text())
    assert asked["status"] == "waiting_supplier"
    reply = upload(client, files, (D21 / "email.txt").read_text())
    assert f"The supplier replied to our query about order {asked['po_number']}." in texts(reply)
    again = client.get(f"/api/documents/{asked['id']}").json()
    assert texts(again)[-1] == f"The supplier's reply arrived: document {reply['id']}."


def test_the_default_seed_is_a_realistic_mix(tmp_path: Path) -> None:
    cfg = config(tmp_path)
    cfg.feed.seed_hours = 0.1
    with TestClient(main.create_app(cfg, live=False)) as c:
        wait_idle(c)
        items = c.get("/api/documents").json()["items"]  # all, whatever the time of day
    assert len(items) == 25
    agent = sum(d["handled_by"] == "agent" for d in items)
    status = [d["status"] for d in items]
    assert 0.5 <= agent / 25 <= 0.9
    assert (
        status.count("posted") > status.count("needs_review") > 0 < status.count("waiting_supplier")
    )


# ---- live events -------------------------------------------------------------------------------


def test_app_events_arrive_in_order_and_a_closed_stream_is_removed(client: TestClient) -> None:
    hub = services(client).broadcast
    doc_id = first(client, "posted")
    seen: list[tuple[str, Any]] = []
    with client.stream("GET", "/api/events") as stream:
        lines = stream.iter_lines()
        assert next(lines) == ": connected"
        acting = threading.Thread(target=act, args=(client, doc_id), kwargs={"action": "reopen"})
        acting.start()
        kind = ""
        for line in lines:
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: "):
                seen.append((kind, json.loads(line[6:])))
            if len(seen) == 2:
                break
    acting.join()
    assert [k for k, _ in seen] == ["document", "activity"]
    assert seen[0][1]["status"] == "needs_review" and seen[1][1]["document_id"] == doc_id
    assert seen[1][1]["supplier"] and seen[1][1]["po_number"]  # a live line names its document
    for _ in range(100):
        if hub.subscribers == 0:
            break
        time.sleep(0.05)
    assert hub.subscribers == 0


def test_a_quiet_stream_sends_heartbeats_and_a_stuck_one_is_dropped() -> None:
    async def scenario() -> list[str]:
        hub = Broadcast()
        stream = hub.stream(heartbeat_s=0.01)
        got = [await anext(stream), await anext(stream)]
        entry = Activity(at="2027-01-01T00:00:00+00:00", who="system", text="hi", document_id="d")
        hub.publish("activity", entry)
        got.append(await anext(stream))
        await stream.aclose()
        assert hub.subscribers == 0
        stuck = hub.stream()
        await anext(stuck)
        for _ in range(1001):  # nobody reads: the queue fills up
            hub.publish("activity", entry)
        await asyncio.sleep(0)
        assert hub.subscribers == 0
        await stuck.aclose()
        return got

    got = asyncio.run(scenario())
    assert got[:2] == [": connected\n\n", ": heartbeat\n\n"]
    assert got[2].startswith("event: activity\ndata: {") and '"text":"hi"' in got[2]


def test_feed_and_actions_need_our_client(client: TestClient) -> None:
    assert client.post("/api/feed", json={"running": True}).status_code == 403
    evil = {**H, "Origin": "https://evil.example"}
    assert client.post("/api/feed", headers=evil, json={"running": True}).status_code == 403
    assert act(client, first(client, "posted"), action="approve").status_code == 409
