"""Shapes of the JSON files the web app reads (web/public/demo/). Written by export."""

from typing import Literal

from pydantic import BaseModel

from poagent.eval.truth import CaseTruth
from poagent.models import CaseRun, Route


class CaseMeta(BaseModel):
    id: str
    title: str
    description: str  # what this case is designed to show, in one or two sentences
    tags: list[str]
    source: Literal["golden", "demo"]
    supplier_name: str
    po_number: str | None
    language: Literal["de", "en", "mixed"]
    layout: str | None
    expected_route: Route
    attachment: Literal["pdf", "txt"] | None


class DemoCase(BaseModel):
    """web/public/demo/cases/<id>.json"""

    meta: CaseMeta
    run: CaseRun
    truth: CaseTruth
    verdict: Literal["correct", "route_differs"]  # pipeline route versus the ground truth
    attachment_url: str | None  # e.g. /demo/files/<id>/attachment.pdf


class DemoIndex(BaseModel):
    """web/public/demo/index.json"""

    generated_at: str
    extractor: str
    cases: list[CaseMeta]
