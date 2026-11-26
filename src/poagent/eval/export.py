"""Precompute everything the web app shows into one folder of JSON files (the demo bundle).

Case runs come from the pipeline; eval, replay and health come from the reports written by
`poagent eval/replay/health`, so exporting never re-runs (and never burns) the guarded test split.
"""

import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from importlib import import_module
from pathlib import Path
from typing import Any, Literal

import pdfplumber
import structlog
from pdfplumber.utils.exceptions import PdfminerException
from pydantic import BaseModel, TypeAdapter

from poagent.bundle import CaseMeta, DemoCase, DemoIndex
from poagent.config import Config
from poagent.eval.stress_schema import StressResult
from poagent.eval.truth import CaseTruth, load_truth
from poagent.models import CaseRun
from poagent.results import EvalResult, HealthResult, ReplayResult

log = structlog.get_logger()
RunFn = Callable[[Path, Any], CaseRun]  # (case dir, RunContext) -> CaseRun
SPLITS = ("dev", "test")
SOURCES: tuple[Literal["golden", "demo"], ...] = ("golden", "demo")
HOW_FILE = Path(__file__).parents[1] / "api" / "how.json"


class HowStage(BaseModel):
    name: str
    actor: Literal["model", "code"]
    title: str
    plain: str


class HowBundle(BaseModel):
    stages: list[HowStage]
    principles: list[str]


def _default_run(case_dir: Path, ctx: Any) -> CaseRun:
    run: CaseRun = import_module("poagent.pipeline").run_case_dir(case_dir, ctx)
    return run


def _as_the_case_states(ctx: Any, truth: CaseTruth, history: list[Any], root: Path) -> Any:
    """The context a case is designed for: the supplier mode its ground truth assumes, and, for a
    follow-up, the confirmation it follows. Demo cases are stand-alone showcases that sometimes
    reuse a PO, so only a declared follow-up sees earlier confirmations."""
    profiles = dict(ctx.profiles)
    supplier = truth.supplier_id or _po_supplier(root, truth.po_number)
    if truth.supplier_mode == "review" and supplier in profiles:
        profiles[supplier] = profiles[supplier].model_copy(update={"mode": {}})
    earlier = [r for r in history if r.doc_id == truth.follow_up_of] if truth.follow_up_of else []
    return ctx.model_copy(update={"profiles": profiles, "history": earlier})


def _po_supplier(root: Path, po_number: str | None) -> str | None:
    path = root / "pos" / f"{po_number}.json"
    return str(json.loads(path.read_text())["supplier_id"]) if path.is_file() else None


def _received(case_dir: Path) -> str:
    """Arrival date from meta.json ('' if none), so follow-ups come after the first confirmation."""
    meta = case_dir / "meta.json"
    return str(json.loads(meta.read_text()).get("received_on", "")) if meta.is_file() else ""


def _write(path: Path, data: BaseModel | bytes | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, BaseModel):
        data = data.model_dump_json(indent=1)
    path.write_bytes(data.encode() if isinstance(data, str) else data)


def _attachment(case_dir: Path) -> tuple[Literal["pdf", "txt"] | None, Path | None]:
    for ext in ("pdf", "txt"):
        p = case_dir / f"attachment.{ext}"
        if p.is_file():
            return ("pdf" if ext == "pdf" else "txt"), p
    return None, None


def _meta(
    case_id: str,
    source: Literal["golden", "demo"],
    truth: CaseTruth,
    run: CaseRun,
    supplier: str,
    kind: Literal["pdf", "txt"] | None,
) -> CaseMeta:
    return CaseMeta(
        id=case_id,
        title=truth.title or case_id.replace("_", " "),
        description=truth.note,
        tags=truth.tags,
        source=source,
        supplier_name=supplier,
        po_number=truth.po_number,
        language=run.extract.language if run.extract else "de",
        layout=truth.layout,
        expected_route=truth.route,
        attachment=kind,
    )


def _render_pages(pdf: Path, out_dir: Path, dpi: int) -> None:
    """Write page-N.png for a scanned PDF so the UI can show the page next to its OCR text."""
    try:
        with pdfplumber.open(pdf) as doc:
            for n, page in enumerate(doc.pages, start=1):
                page.to_image(resolution=dpi).save(out_dir / f"page-{n}.png")
    except (OSError, ValueError, PdfminerException) as e:
        log.warning("page_render_failed", pdf=str(pdf), error=str(e))


def _export_case(
    case_dir: Path,
    source: Literal["golden", "demo"],
    out_dir: Path,
    ctx: Any,
    cfg: Config,
    run_fn: RunFn,
    root: Path,
    history: list[Any] | None = None,
    erp: Any = None,
) -> CaseMeta:
    case_id = case_dir.name
    truth = load_truth(case_dir)
    staged = _as_the_case_states(ctx, truth, history, root) if history is not None else ctx
    run = run_fn(case_dir, staged)
    if history is not None and truth.scan_of is None and run.document.received_on is not None:
        history.extend(erp.record_run(run))
    kind, att = _attachment(case_dir)
    url = None
    if att is not None:
        dest = out_dir / "files" / case_id / att.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(att, dest)
        url = f"/demo/files/{case_id}/{att.name}"
        if run.document.attachment_source in ("ocr", "unreadable") and kind == "pdf":
            _render_pages(att, dest.parent, cfg.ocr.scan_dpi)
    names = {s.supplier_id: s.name for s in ctx.master.suppliers}
    supplier = names.get(
        truth.supplier_id or (run.po.supplier_id if run.po else ""), "unknown supplier"
    )
    meta = _meta(case_id, source, truth, run, supplier, kind)
    verdict: Literal["correct", "route_differs"] = (
        "correct" if run.decision.route == truth.route else "route_differs"
    )
    _write(
        out_dir / "cases" / f"{case_id}.json",
        DemoCase(meta=meta, run=run, truth=truth, verdict=verdict, attachment_url=url),
    )
    return meta


def _copy_report(
    reports: Path,
    out_dir: Path,
    name: str,
    candidates: list[str],
    parse: Callable[[bytes], BaseModel | dict[str, EvalResult]],
) -> bool:
    for c in candidates:
        src = reports / c
        if src.is_file():
            parsed = parse(src.read_bytes())  # validates before anything is written
            _write(
                out_dir / name,
                parsed.model_dump_json(indent=1)
                if isinstance(parsed, BaseModel)
                else TypeAdapter(dict[str, EvalResult]).dump_json(parsed, indent=1),
            )
            return True
    log.warning("report_missing", wanted=candidates, note="run the matching poagent command first")
    return False


def export_bundle(
    out_dir: Path,
    ctx: Any,
    cfg: Config,
    root: Path = Path("data"),
    *,
    run: RunFn | None = None,
    reports: Path = Path("reports"),
) -> None:
    """Write index, cases, files, eval, replay, health and how into out_dir, then validate them."""
    run_fn = run or _default_run
    for stale in ("cases", "files"):  # cases from an earlier export (or the mock) must not linger
        shutil.rmtree(out_dir / stale, ignore_errors=True)
    real = hasattr(ctx, "model_copy") and hasattr(ctx, "profiles")
    erp = import_module("poagent.erp_mock").ErpMock() if real else None
    metas = []
    for src in SOURCES:
        history: list[Any] | None = [] if real else None  # each source is its own small stream
        cases = [d for d in (root / "cases" / src).glob("*") if (d / "truth.json").is_file()]
        for d in sorted(cases, key=lambda c: (_received(c), c.name)):
            metas.append(_export_case(d, src, out_dir, ctx, cfg, run_fn, root, history, erp))
    extractor = _extractor_name(out_dir, metas)
    _write(
        out_dir / "index.json",
        DemoIndex(
            generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
            extractor=extractor,
            cases=metas,
        ),
    )
    evals = TypeAdapter(dict[str, EvalResult])
    found = {
        s: reports / f"eval_{s}.json" for s in SPLITS if (reports / f"eval_{s}.json").is_file()
    }
    if found:
        _write(
            out_dir / "eval.json",
            evals.dump_json(
                {s: EvalResult.model_validate_json(p.read_bytes()) for s, p in found.items()},
                indent=1,
            ),
        )
    else:
        log.warning("report_missing", wanted=[f"eval_{s}.json" for s in SPLITS])
    _copy_report(
        reports,
        out_dir,
        "replay.json",
        [f"replay_{s}.json" for s in SPLITS],
        ReplayResult.model_validate_json,
    )
    _copy_report(
        reports,
        out_dir,
        "health.json",
        [f"health_{s}.json" for s in SPLITS],
        HealthResult.model_validate_json,
    )
    stress = reports / "stress_dev.json"  # optional: written by `poagent stress --split dev`
    if stress.is_file():
        _write(
            out_dir / "stress.json",
            StressResult.model_validate_json(stress.read_bytes()).model_dump_json(indent=1),
        )
    _write(out_dir / "how.json", HowBundle.model_validate_json(HOW_FILE.read_text()))
    validate_bundle(out_dir)


def _extractor_name(out_dir: Path, metas: list[CaseMeta]) -> str:
    """The extractor named in the first exported run (all runs share one context)."""
    if not metas:
        return "none"
    first = DemoCase.model_validate_json((out_dir / "cases" / f"{metas[0].id}.json").read_text())
    return first.run.extractor


def validate_bundle(out_dir: Path) -> None:
    """Re-read every written file with its model. A mismatch raises ValidationError."""
    index = DemoIndex.model_validate_json((out_dir / "index.json").read_text())
    for meta in index.cases:
        DemoCase.model_validate_json((out_dir / "cases" / f"{meta.id}.json").read_text())
    parsers: dict[str, Callable[[str], object]] = {
        "eval.json": TypeAdapter(dict[str, EvalResult]).validate_json,
        "replay.json": ReplayResult.model_validate_json,
        "health.json": HealthResult.model_validate_json,
        "how.json": HowBundle.model_validate_json,
        "stress.json": StressResult.model_validate_json,
    }
    for name, parse in parsers.items():
        if (out_dir / name).is_file():
            parse((out_dir / name).read_text())
