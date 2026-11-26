import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from _bundle_fixture import CONFIG, make_run, make_truth
from pydantic import ValidationError
from reportlab.pdfgen import canvas

from poagent.bundle import DemoCase, DemoIndex
from poagent.config import load_config
from poagent.eval.export import export_bundle, validate_bundle
from poagent.models import CaseRun, Route, Supplier
from poagent.synth.master import Master

CTX = SimpleNamespace(
    master=Master(
        materials=[],
        aliases=[],
        suppliers=[
            Supplier(
                supplier_id="S01",
                name="Veltmann Stahlhandel GmbH",
                country="DE",
                currency="EUR",
                language="de",
                email="verkauf@veltmann-stahl.example",
                sender_domains=["veltmann-stahl.example"],
            )
        ],
    )
)


def pdf_bytes(path: Path) -> None:
    c = canvas.Canvas(str(path))
    c.drawString(72, 700, "Pos. 1 | 4.550 kg")
    c.save()


@pytest.fixture
def data(tmp_path: Path) -> Path:
    for src, case_id, route in [
        ("golden", "g01", Route.AUTO_ACCEPT),
        ("demo", "d01_scan", Route.BUYER_REVIEW),
    ]:
        d = tmp_path / "cases" / src / case_id
        d.mkdir(parents=True)
        (d / "email.txt").write_text("hello")
        (d / "truth.json").write_text(make_truth(route).model_dump_json())
    pdf_bytes(tmp_path / "cases" / "demo" / "d01_scan" / "attachment.pdf")
    (tmp_path / "cases" / "golden" / "g01" / "attachment.txt").write_text("text layer")
    (tmp_path / "cases" / "golden" / "notacase").mkdir()  # no truth.json: skipped
    return tmp_path


def fake_run(case_dir: Path, ctx: Any) -> CaseRun:
    scan = case_dir.name.endswith("scan")
    return make_run(case_dir.name, Route.BUYER_REVIEW, "ocr" if scan else "none")


def export(data: Path, out: Path, reports: Path | None = None) -> None:
    export_bundle(
        out, CTX, load_config(CONFIG), data, run=fake_run, reports=reports or data / "no_reports"
    )


def test_writes_index_cases_files_and_how(data: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    export(data, out)
    index = DemoIndex.model_validate_json((out / "index.json").read_text())
    assert [c.id for c in index.cases] == ["g01", "d01_scan"]
    assert index.extractor == "mock"
    g01 = DemoCase.model_validate_json((out / "cases" / "g01.json").read_text())
    assert g01.meta.supplier_name == "Veltmann Stahlhandel GmbH"
    assert g01.meta.attachment == "txt"
    assert g01.attachment_url == "/demo/files/g01/attachment.txt"
    assert (out / "files" / "g01" / "attachment.txt").read_text() == "text layer"
    assert json.loads((out / "how.json").read_text())["stages"][0]["name"] == "ingest"


def test_verdict_compares_pipeline_route_with_the_ground_truth(data: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    export(data, out)
    verdicts = {
        i: DemoCase.model_validate_json((out / "cases" / f"{i}.json").read_text()).verdict
        for i in ("g01", "d01_scan")
    }
    assert verdicts == {"g01": "route_differs", "d01_scan": "correct"}


def test_scanned_pdf_gets_a_page_image(data: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    export(data, out)
    assert (out / "files" / "d01_scan" / "page-1.png").stat().st_size > 0


def test_unreadable_pdf_is_logged_not_fatal(data: Path, tmp_path: Path) -> None:
    (data / "cases" / "demo" / "d01_scan" / "attachment.pdf").write_bytes(b"not a pdf")
    out = tmp_path / "out"
    export(data, out)
    assert not (out / "files" / "d01_scan" / "page-1.png").exists()


def test_reports_are_validated_and_copied(data: Path, tmp_path: Path) -> None:
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "health_dev.json").write_text(
        '{"weeks": [], "alerts": [], "layout_change_detected_after_cases": 22}'
    )
    out = tmp_path / "out"
    export(data, out, reports)
    assert json.loads((out / "health.json").read_text())["layout_change_detected_after_cases"] == 22
    assert not (out / "eval.json").exists()  # no eval report: nothing invented


def test_a_report_that_does_not_match_the_model_fails(data: Path, tmp_path: Path) -> None:
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "eval_dev.json").write_text('{"split": "dev"}')
    with pytest.raises(ValidationError):
        export(data, tmp_path / "out", reports)


def test_validate_bundle_catches_a_broken_case(data: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    export(data, out)
    (out / "cases" / "g01.json").write_text('{"meta": {}}')
    with pytest.raises(ValidationError):
        validate_bundle(out)


def test_stress_report_is_copied_when_present_and_absent_otherwise(
    data: Path, tmp_path: Path
) -> None:
    reports = tmp_path / "reports"
    reports.mkdir()
    export(data, tmp_path / "without", reports)
    assert not (tmp_path / "without" / "stress.json").exists()  # not run: nothing invented
    stress = {"split": "dev", "extractor": "rule-baseline", "n_docs": 3, "seed": 1, "rates": []}
    (reports / "stress_dev.json").write_text(json.dumps(stress))
    export(data, tmp_path / "with", reports)
    assert json.loads((tmp_path / "with" / "stress.json").read_text())["n_docs"] == 3


def test_a_malformed_stress_report_fails_the_export(data: Path, tmp_path: Path) -> None:
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "stress_dev.json").write_text('{"split": "dev"}')
    with pytest.raises(ValidationError):
        export(data, tmp_path / "out", reports)
