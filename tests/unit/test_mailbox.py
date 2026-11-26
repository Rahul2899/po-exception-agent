"""The mailbox connector and the live feed, on a temporary store (rule reader, no network)."""

import email
import email.policy
import json
import os
import shutil
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_app import CASES, D01, SEEDS, config, wait_idle

from poagent.api import main
from poagent.api.details import Services
from poagent.api.feed import (
    Feed,
    dev_stream,
    interleave,
    message_bytes,
    pool_cases,
    seed_cases,
)
from poagent.api.intake import Upload, content_hash, read_upload

DATA = CASES.parent


@pytest.fixture
def app(tmp_path: Path) -> Iterator[tuple[TestClient, Services]]:
    cfg = config(tmp_path)
    cfg.autonomy.poll_s = 3600  # the test polls by hand; the watcher thread never fires
    with TestClient(main.create_app(cfg, live=False, cases=SEEDS[:1])) as client:
        wait_idle(client)
        yield client, client.app.state.services  # type: ignore[attr-defined]


def settled(path: Path) -> Path:
    """Pretend the item was written an hour ago (the mailbox waits for writes to settle)."""
    old = time.time() - 7200
    for p in [path, *path.iterdir()] if path.is_dir() else [path]:
        os.utime(p, (old, old))
    return path


def drop(services: Services, name: str, content: bytes) -> Path:
    path = services.mailbox.inbox / name
    path.write_bytes(content)
    return settled(path)


def mailbox_docs(client: TestClient) -> list[dict[str, object]]:
    items = client.get("/api/documents").json()["items"]
    return [d for d in items if d["source"] == "mailbox"]


# ---- the mailbox ----------------------------------------------------------------------------


def test_a_new_message_is_read_by_itself_and_moved(app: tuple[TestClient, Services]) -> None:
    client, services = app
    drop(services, "m1.eml", message_bytes(D01))
    assert services.mailbox.poll() == 1
    wait_idle(client)
    [doc] = mailbox_docs(client)
    assert doc["status"] == "posted" and doc["filename"] == "AB-2027-62329.pdf"
    assert list(services.mailbox.inbox.iterdir()) == []
    assert [p.name.endswith("-m1.eml") for p in services.mailbox.processed.iterdir()] == [True]


def test_a_message_folder_with_an_attachment_is_read(app: tuple[TestClient, Services]) -> None:
    client, services = app
    folder = services.mailbox.inbox / "msg-1"
    folder.mkdir()
    for name in ("email.txt", "attachment.pdf"):
        shutil.copy(D01 / name, folder / name)
    services.mailbox.poll()
    services.mailbox.poll()  # copying changed the folder: it waits until settled
    settled(folder)
    assert services.mailbox.poll() == 1
    wait_idle(client)
    assert [d["status"] for d in mailbox_docs(client)] == ["posted"]


def test_the_same_message_twice_is_one_document(app: tuple[TestClient, Services]) -> None:
    client, services = app
    drop(services, "first.eml", message_bytes(D01))
    services.mailbox.poll()
    drop(services, "again.eml", message_bytes(D01))  # same content, new MIME boundary
    services.mailbox.poll()
    wait_idle(client)
    [doc] = mailbox_docs(client)
    activity = client.get(f"/api/documents/{doc['id']}").json()["activity"]
    assert [a["text"] for a in activity].count("The same message arrived again; ignored.") == 1
    assert len(list(services.mailbox.processed.iterdir())) == 2


def test_messages_still_being_written_wait(app: tuple[TestClient, Services]) -> None:
    _, services = app
    drop(services, ".m.eml.part", message_bytes(D01))
    drop(services, "m.eml.part", message_bytes(D01))
    (services.mailbox.inbox / "fresh.eml").write_bytes(message_bytes(D01))  # just written
    assert services.mailbox.poll() == 0
    settled(services.mailbox.inbox / "fresh.eml")
    assert services.mailbox.poll() == 1


def _fake_pdf_message() -> bytes:
    message = EmailMessage()
    message["Subject"] = "AB"
    message.set_content("see attachment")
    message.add_attachment(b"not a pdf", maintype="application", subtype="pdf", filename="a.pdf")
    return message.as_bytes()


@pytest.mark.parametrize(
    ("name", "content", "reason"),
    [
        ("notes.docx", b"PK", "Only .eml files and message folders can be read."),
        ("empty.eml", b"", "The message is empty."),
        ("fake.eml", _fake_pdf_message(), "a.pdf is not a valid PDF file."),
        ("folder", None, "The message folder has no email.txt."),
    ],
)
def test_an_unreadable_message_fails_with_a_plain_reason(
    app: tuple[TestClient, Services], name: str, content: bytes | None, reason: str
) -> None:
    client, services = app
    if content is None:
        (services.mailbox.inbox / name).mkdir()
        (services.mailbox.inbox / name / "scan.pdf").write_bytes(b"%PDF-1.4")
        settled(services.mailbox.inbox / name)
    else:
        drop(services, name, content)
    assert services.mailbox.poll() == 1
    [failed] = [p for p in services.mailbox.failed.iterdir() if not p.name.endswith(".txt")]
    assert failed.name.endswith(name)
    assert (services.mailbox.failed / f"{failed.name}.reason.txt").read_text() == reason + "\n"
    assert mailbox_docs(client) == []


# ---- the feed -------------------------------------------------------------------------------


def _digest(content: bytes) -> str:
    return content_hash(read_upload([Upload("m.eml", content)], ""))


def case_of(delivered: Path, pool: list[Path]) -> str:
    """Which pool case a delivered message is (its content, not its name)."""
    digest = _digest(delivered.read_bytes())
    return next(c.name for c in pool if _digest(message_bytes(c)) == digest)


def test_the_pool_is_the_dev_stream_with_a_demo_case_every_sixth_never_test_or_golden() -> None:
    seeded = {"d01_clean_order", "001_s07"}
    pool = pool_cases(DATA, seeded, 6)
    assert {p.parent.name for p in pool} == {"demo", "dev"} and not seeded & {p.name for p in pool}
    assert len(pool) == 31 + 299
    demo_at = [i for i, p in enumerate(pool, 1) if p.parent.name == "demo"]
    assert demo_at == list(range(6, 6 * 31 + 1, 6))
    assert [p for p in pool if p.parent.name == "dev"] == dev_stream(DATA)[1:]


def test_the_dev_stream_is_in_received_order() -> None:
    days = [json.loads((c / "meta.json").read_text())["received_on"] for c in dev_stream(DATA)]
    assert len(days) == 300 and days == sorted(days)


def test_the_seed_is_the_dev_stream_with_the_chosen_demo_cases_spread_in() -> None:
    feed = config(Path("unused")).feed
    seeds = seed_cases(DATA, feed)
    assert len(seeds) == feed.seed_documents == 25
    assert [p.name for p in seeds if p.parent.name == "demo"] == feed.seed_demo
    assert [i for i, p in enumerate(seeds, 1) if p.parent.name == "demo"] == [5, 10, 15, 20, 25]
    assert [p for p in seeds if p.parent.name == "dev"] == dev_stream(DATA)[:20]


@pytest.mark.parametrize(
    ("stream", "extra", "every", "mixed"),
    [("abcde", "XY", 3, "abXcdYe"), ("ab", "XYZ", 3, "abXYZ"), ("abc", "", 2, "abc")],
)
def test_interleave_puts_one_extra_case_as_every_nth(
    stream: str, extra: str, every: int, mixed: str
) -> None:
    got = interleave([Path(c) for c in stream], [Path(c) for c in extra], every)
    assert "".join(p.name for p in got) == mixed


def test_a_feed_message_is_a_valid_email_with_the_attachment_and_no_truth() -> None:
    case = CASES / "dev/001_s07"
    content = message_bytes(case)
    parsed = email.message_from_bytes(content, policy=email.policy.default)
    assert parsed["Subject"].startswith("WG: Auftragsbestätigung") and parsed["Date"]
    intake = read_upload([Upload("m.eml", content)], "")
    assert intake.attachment is not None
    assert intake.attachment.content == (case / "attachment.pdf").read_bytes()
    assert "Weitergeleitete Nachricht" in intake.email_text
    assert b'"route"' not in content and b"truth" not in content


def test_the_feed_delivers_in_order_and_skips_what_the_mailbox_has_seen(
    app: tuple[TestClient, Services],
) -> None:
    client, services = app
    pool = [CASES / "demo/d01_clean_order", CASES / "demo/d02_email_vs_pdf_price"]
    feed = Feed(services.store, services.config, pool, running=True)
    first = feed.deliver_next()
    assert first is not None and case_of(first, pool) == "d01_clean_order"
    assert first.name.startswith("mail-")  # no case id: the file name is shown
    assert [p.name for p in services.mailbox.inbox.iterdir()] == [first.name]  # no .part left
    services.mailbox.ingest(first)
    wait_idle(client)
    feed.restart()  # e.g. a new server: d01 is in the mailbox already, so d02 comes next
    second = feed.deliver_next()
    assert second is not None and case_of(second, pool) == "d02_email_vs_pdf_price"
    assert feed.deliver_next() is None


def test_a_query_gets_its_reply_after_the_configured_number_of_messages(
    app: tuple[TestClient, Services],
) -> None:
    _, services = app
    dev = CASES / "dev"
    pool = [dev / "079_s12", dev / "080_s04", dev / "081_s12", dev / "082_s01", dev / "109_s04"]
    feed = Feed(services.store, services.config, pool, running=True)
    names = [feed.deliver_next() for _ in range(2)]  # 079, 080
    feed.supplier_asked("4600000080")  # the agent asked about 080's order; 109 replies
    names += [feed.deliver_next() for _ in range(4)]
    assert [case_of(n, pool) if n else None for n in names] == [
        "079_s12",
        "080_s04",
        "081_s12",
        "082_s01",
        "109_s04",
        None,
    ]


def test_the_feed_waits_while_paused_or_busy(app: tuple[TestClient, Services]) -> None:
    client, services = app
    feed = Feed(services.store, services.config, [D01], running=False)
    assert feed.tick() is None
    feed.running = True
    services.store.add_document("doc_x", "2027-01-01T00:00:00+00:00", None, "upload", D01, None)
    services.store.add_document("doc_y", "2027-01-01T00:00:00+00:00", None, "upload", D01, None)
    assert feed.tick() is None  # both readers busy
    services.store.fail("doc_x", "x")
    assert feed.tick() is not None
    r = client.post("/api/feed", headers={main.CLIENT_HEADER: "web"}, json={"running": False})
    assert r.json() == {"running": False, "interval_s": 20.0} and not services.feed.running
    assert client.post("/api/feed", json={"running": True}).status_code == 403


def test_a_new_message_is_named_by_its_sender_before_it_is_read(
    app: tuple[TestClient, Services],
) -> None:
    _, services = app
    services.worker.add("doc_new", datetime.now(UTC), None, "mailbox", D01, None, "Received.")
    row = services.store.row("doc_new")
    assert row is not None and row["status"] == "processing"
    assert row["supplier"] == "Veltmann Stahlhandel GmbH"  # orders@s01-supplier.example


def test_a_message_without_a_document_number_shows_no_file_name(
    app: tuple[TestClient, Services],
) -> None:
    client, services = app
    drop(
        services,
        "d06_german_english_mixed.eml",
        message_bytes(CASES / "demo/d06_german_english_mixed"),
    )
    services.mailbox.poll()
    wait_idle(client)
    [doc] = mailbox_docs(client)
    assert doc["filename"] is None and doc["supplier"] == "Van der Kolk Staalhandel B.V."
