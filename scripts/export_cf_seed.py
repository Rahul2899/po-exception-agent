"""Export the real Python pipeline seed, PDFs, page PNGs, samples, and quality reports
into static assets + JSON seed for the Cloudflare Workers + D1 production demo.

Run via: `uv run python scripts/export_cf_seed.py`
Never reads `truth.json`; exports strictly what the local Plumbline API serves.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from poagent.api import main
from poagent.config import load_config

ROOT = Path(__file__).resolve().parents[1]
SEED_DIR = ROOT / "cloudflare" / "seed"
PUBLIC_SEED = ROOT / "web" / "public" / "seed"


def _wait_idle(client: TestClient, timeout_s: float = 120.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if client.get("/api/documents").json()["counts"]["processing"] == 0:
            return
        time.sleep(0.05)
    raise RuntimeError("Timed out waiting for demo seed to finish processing")


def main_export() -> None:
    SEED_DIR.mkdir(parents=True, exist_ok=True)
    if PUBLIC_SEED.exists():
        shutil.rmtree(PUBLIC_SEED)
    (PUBLIC_SEED / "docs").mkdir(parents=True, exist_ok=True)
    (PUBLIC_SEED / "samples").mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="plumbline-cf-export-") as tmp:
        tmp_path = Path(tmp)
        cfg = load_config(ROOT / "config.yaml")
        cfg.app.db_path = str(tmp_path / "app.db")
        cfg.app.uploads_dir = str(tmp_path / "uploads")
        cfg.autonomy.mailbox_dir = str(tmp_path / "mailbox")
        cfg.autonomy.outbox_dir = str(tmp_path / "outbox")
        cfg.data.root = str(ROOT / "data")

        app = main.create_app(cfg, live=False, feed=False)
        with TestClient(app) as client:
            _wait_idle(client)

            docs_resp = client.get("/api/documents?limit=200").json()
            summaries: list[dict[str, Any]] = docs_resp["items"]
            details: list[dict[str, Any]] = []

            for item in summaries:
                doc_id = item["id"]
                det: dict[str, Any] = client.get(f"/api/documents/{doc_id}").json()
                doc_dir = PUBLIC_SEED / "docs" / doc_id

                # Export attachment file if present
                if det.get("attachment_url"):
                    file_resp = client.get(det["attachment_url"])
                    if file_resp.status_code == 200:
                        doc_dir.mkdir(parents=True, exist_ok=True)
                        ext = Path(det.get("filename") or "attachment.bin").suffix or ".bin"
                        out_name = f"attachment{ext}"
                        (doc_dir / out_name).write_bytes(file_resp.content)
                        det["attachment_url"] = f"/seed/docs/{doc_id}/{out_name}"

                # Export rendered PDF/scan page PNGs
                for pg in det.get("pages", []):
                    pg_num = pg["page"]
                    img_resp = client.get(pg["image_url"])
                    if img_resp.status_code == 200:
                        doc_dir.mkdir(parents=True, exist_ok=True)
                        out_png = f"page-{pg_num}.png"
                        (doc_dir / out_png).write_bytes(img_resp.content)
                        pg["image_url"] = f"/seed/docs/{doc_id}/{out_png}"

                details.append(det)

            orders_resp = client.get("/api/orders").json()
            orders: list[dict[str, Any]] = []
            for o in orders_resp["items"]:
                po_num = o["po_number"]
                od = client.get(f"/api/orders/{po_num}").json()
                orders.append(od)

            samples_list: list[dict[str, Any]] = client.get("/api/samples").json()
            samples_payload: list[dict[str, Any]] = []
            for s in samples_list:
                sid = s["id"]
                f_resp = client.get(s["download_url"])
                fname = s["filename"]
                if f_resp.status_code == 200:
                    (PUBLIC_SEED / "samples" / f"{sid}-{fname}").write_bytes(f_resp.content)
                # Capture the submitted sample result so sample submits match 1:1 on edge.
                sub_resp = client.post(
                    f"/api/samples/{sid}/submit", headers={main.CLIENT_HEADER: "web"}
                )
                sample_doc_id = sub_resp.json()["id"]
                _wait_idle(client)
                sample_det: dict[str, Any] = client.get(f"/api/documents/{sample_doc_id}").json()
                s_dir = PUBLIC_SEED / "samples" / f"doc-{sid}"
                if sample_det.get("attachment_url"):
                    fr = client.get(sample_det["attachment_url"])
                    if fr.status_code == 200:
                        s_dir.mkdir(parents=True, exist_ok=True)
                        ext = Path(sample_det.get("filename") or "file.bin").suffix or ".bin"
                        (s_dir / f"attachment{ext}").write_bytes(fr.content)
                        sample_det["attachment_url"] = f"/seed/samples/doc-{sid}/attachment{ext}"
                for pg in sample_det.get("pages", []):
                    pg_num = pg["page"]
                    ir = client.get(pg["image_url"])
                    if ir.status_code == 200:
                        s_dir.mkdir(parents=True, exist_ok=True)
                        (s_dir / f"page-{pg_num}.png").write_bytes(ir.content)
                        pg["image_url"] = f"/seed/samples/doc-{sid}/page-{pg_num}.png"
                samples_payload.append(
                    {
                        "meta": {**s, "download_url": f"/seed/samples/{sid}-{fname}"},
                        "result": sample_det,
                    }
                )

            quality = client.get("/api/quality").json()
            eval_report = client.get("/api/quality/report").text
            unseen_report = client.get("/api/quality/unseen-report").text

    bundle = {
        "version": "0.1.0",
        "documents": details,
        "orders": orders,
        "samples": samples_payload,
        "quality": quality,
        "eval_report_md": eval_report,
        "unseen_report_md": unseen_report,
    }
    # Write seed JSON as a TypeScript/JSON module imported by the Worker (zero runtime file I/O)
    seed_file = SEED_DIR / "seed.json"
    seed_file.write_text(json.dumps(bundle, separators=(",", ":")), encoding="utf-8")
    size_kb = seed_file.stat().st_size / 1024
    sys.stdout.write(
        f"Exported {len(details)} docs, {len(orders)} orders, {len(samples_payload)} samples "
        f"-> {seed_file.relative_to(ROOT)} ({size_kb:.1f} KB)\n"
    )


if __name__ == "__main__":
    main_export()
