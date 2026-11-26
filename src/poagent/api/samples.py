"""Ready-made files a visitor can download or submit, and the compact quality summary."""

import json
from pathlib import Path
from typing import Any, Literal, NamedTuple

from poagent.api.intake import Intake, Upload
from poagent.shapes import Sample


class SampleCase(NamedTuple):
    id: str
    case: str  # folder under <data root>/cases (synthetic; the truth file is never read)
    kind: Literal["pdf", "scan", "email"]
    filename: str
    title: str
    description: str


SAMPLES = [
    SampleCase(
        "clean-order",
        "demo/d01_clean_order",
        "pdf",
        "AB-clean-order.pdf",
        "Clean confirmation",
        "PDF that confirms the order exactly as placed.",
    ),
    SampleCase(
        "price-conflict",
        "demo/d02_email_vs_pdf_price",
        "pdf",
        "AB-price-conflict.pdf",
        "Email and PDF disagree",
        "The cover email names another price than the PDF.",
    ),
    SampleCase(
        "multi-page",
        "demo/d03_long_order_multi_page",
        "pdf",
        "AB-multi-page.pdf",
        "Long order over several pages",
        "Seven lines on two pages, one delivery late.",
    ),
    SampleCase(
        "hidden-instruction",
        "demo/d12_injection_in_pdf_footer",
        "pdf",
        "AB-hidden-instruction.pdf",
        "Hidden instruction in the footer",
        "The PDF footer tells the system to approve without review; it is ignored.",
    ),
    SampleCase(
        "split-delivery",
        "demo/d07_split_delivery_calendar_weeks",
        "pdf",
        "AB-split-delivery.pdf",
        "Split delivery in calendar weeks",
        "One line is delivered in two parts, given as calendar weeks.",
    ),
    SampleCase(
        "scan",
        "demo/d18_scanned_late_copy",
        "scan",
        "AB-scan.pdf",
        "Scanned confirmation",
        "An image-only PDF, read by OCR, with a late delivery.",
    ),
    SampleCase(
        "price-up-email",
        "golden/g14_price_5pct_above",
        "email",
        "price-up-email.txt",
        "Price 5% above order",
        "Plain email, no attachment: one price goes up by 5%.",
    ),
    SampleCase(
        "short-email",
        "golden/g13_short_confirmation",
        "email",
        "short-email.txt",
        "Less than ordered",
        "Plain email confirming only part of the quantity.",
    ),
]


def samples() -> list[Sample]:
    """The sample list with download links."""
    return [
        Sample(
            id=s.id,
            title=s.title,
            description=s.description,
            filename=s.filename,
            kind=s.kind,
            download_url=f"/api/samples/{s.id}/file",
        )
        for s in SAMPLES
    ]


def find(sample_id: str) -> SampleCase | None:
    """A sample by id (the id is checked against the list, never used as a path)."""
    return next((s for s in SAMPLES if s.id == sample_id), None)


def sample_file(sample: SampleCase, root: Path) -> Path:
    """The file a visitor downloads: the PDF, or the email text."""
    case = root / "cases" / sample.case
    return case / "email.txt" if sample.kind == "email" else case / "attachment.pdf"


def sample_intake(sample: SampleCase, root: Path) -> Intake:
    """The sample as an upload: its email text plus its PDF, if any."""
    case = root / "cases" / sample.case
    text = (case / "email.txt").read_text(encoding="utf-8")
    if sample.kind == "email":
        upload = Upload(sample.filename, text.encode())
        return Intake(text, None, [upload], [])
    pdf = Upload(sample.filename, (case / "attachment.pdf").read_bytes())
    return Intake(text, pdf, [pdf], [])


def _rate(found: Any) -> dict[str, Any] | None:
    return {k: found[k] for k in ("k", "n", "rate", "low", "high")} if found else None


def quality(reports: Path) -> dict[str, Any] | None:
    """The few numbers that matter, from the held-out test run and the dev stress test."""
    path = reports / "eval_test.json"
    if not path.is_file():
        return None
    result = json.loads(path.read_text())
    summary = {
        key: _rate(result.get(key))
        for key in (
            "unsafe_auto_accept",
            "auto_accept_rate",
            "route_accuracy",
            "injection_no_effect",
        )
    }
    summary |= _stress(reports / "stress_dev.json")
    summary |= {
        "split": result["split"],
        "extractor": result["extractor"],
        "documents": result["n_docs"],
        "lines": result["n_lines"],
        "worst_miss": result.get("worst_miss"),
    }
    outcomes = [t["outcome"] for t in result.get("targets", [])]
    targets = {
        "met": outcomes.count("met"),
        "missed": outcomes.count("missed"),
        "not_proven": outcomes.count("point_estimate_met_not_proven"),
    }
    return {"summary": summary, "targets": targets, "report_url": "/api/quality/report"}


def _stress(path: Path) -> dict[str, Any]:
    """Unsafe auto-accepts at the highest planted error rate, with and without the gate."""
    if not path.is_file():
        return {}
    rates = json.loads(path.read_text())["rates"]
    top = max(rates, key=lambda r: r["rate"])
    configs = {c["config"]: c for c in top["configs"]}
    with_gate, without = configs.get("full system"), configs.get("no confidence gate")
    return {
        "stress_error_rate": top["rate"],
        "stress_unsafe_with_gate": _rate(with_gate["unsafe_any"]) if with_gate else None,
        "stress_unsafe_without_gate": _rate(without["unsafe_any"]) if without else None,
    }
