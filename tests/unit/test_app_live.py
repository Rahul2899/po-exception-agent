"""One upload read by the configured models (needs OPENROUTER_API_KEY; not run by default)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_app import CASES, config, upload

from poagent.api import main
from poagent.llm import key_available


@pytest.mark.llm
def test_an_upload_is_read_by_the_model_reader(tmp_path: Path) -> None:
    if not key_available():
        pytest.skip("no OPENROUTER_API_KEY")
    app = main.create_app(config(tmp_path), live=True, cases=[])
    with TestClient(app) as client:
        text = (CASES / "golden/g14_price_5pct_above/email.txt").read_bytes()
        doc = upload(client, [("mail.txt", text)])
    reader = doc["reader"]
    assert doc["status"] in ("needs_review", "auto_accepted", "ask_supplier"), doc
    assert "rule" not in reader or "could not be used" in " ".join(
        a["text"] for a in doc["activity"]
    )
