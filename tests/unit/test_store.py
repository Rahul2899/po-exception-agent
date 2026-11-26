"""Store helpers that the endpoint tests do not reach directly."""

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from poagent.api.intake import Intake, Upload, content_hash, email_date
from poagent.store import Store, fts_query


@pytest.mark.parametrize(
    ("text", "query"),
    [
        ("Kellerbauer", '"Kellerbauer"*'),
        ("haseln 2.650", '"haseln"* "2"* "650"*'),
        ('" OR * NEAR(', '"OR"* "NEAR"*'),
        ("  ", None),
    ],
)
def test_user_text_becomes_a_safe_prefix_query(text: str, query: str | None) -> None:
    assert fts_query(text) == query


def test_a_store_from_before_the_agent_starts_again(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE documents (id TEXT PRIMARY KEY, status TEXT)")
        db.execute("INSERT INTO documents VALUES ('doc_1', 'accepted')")
    store = Store(path)
    assert store.count() == 0
    columns = {r[1] for r in store.db.execute("PRAGMA table_info(documents)")}
    assert {"confidence", "handled_by"} <= columns
    store.add_document("doc_2", "2027-01-01T00:00:00+00:00", None, "upload", tmp_path, None)
    assert Store(path).count() == 1  # opened again: nothing is dropped twice


def test_wrapped_or_rewrapped_mail_has_the_same_content_hash() -> None:
    first = Intake("text", Upload("a.pdf", b"%PDF-1"), [], [])
    assert content_hash(first) == content_hash(first._replace(files=[Upload("x.eml", b"x")]))
    assert content_hash(first) != content_hash(first._replace(email_text="other"))


@pytest.mark.parametrize(
    ("text", "day"),
    [
        ("From: a@b.example\nDate: Mon, 1 Mar 2027 14:36:00 +0100\n\nHi", date(2027, 3, 1)),
        ("Datum: 21 Mar 2027 13:15:00 +0100", date(2027, 3, 21)),
        ("Date: next Tuesday", None),
        ("no header", None),
    ],
)
def test_the_email_date_is_the_day_received(text: str, day: date | None) -> None:
    assert email_date(text) == day
