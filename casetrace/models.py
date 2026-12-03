"""Pydantic schemas shared by the API, the workflows and the benchmark.

Two families of objects live here:

* ``Report`` / ``Finding`` / ``Citation`` — what every workflow returns.
* ``DossierFacts`` / ``DocumentFacts`` / ``Fact`` — the structured facts the
  hybrid workflow extracts before running deterministic checks.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Issue categories. "supported" marks a point that was checked and found consistent;
# it is never scored as an anomaly.
ISSUE_KINDS = ('contradiction', 'arithmetic', 'duplicate', 'missing_information', 'timeline')
Kind = Literal['contradiction', 'arithmetic', 'duplicate', 'missing_information', 'timeline', 'supported']

MODES = ('hybrid', 'agents', 'baseline', 'hybrid_no_rules', 'hybrid_no_llm_review', 'offline')
Mode = Literal['hybrid', 'agents', 'baseline', 'hybrid_no_rules', 'hybrid_no_llm_review', 'offline']

DocType = Literal['declaration', 'expert_report', 'estimate', 'invoice', 'police_report', 'other']


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


# --------------------------------------------------------------------------- report

class Citation(StrictModel):
    document_id: str
    page: int = Field(ge=1)
    quote: str = Field(min_length=6, max_length=1200)


class Finding(StrictModel):
    title: str = Field(min_length=3, max_length=180)
    kind: Kind
    severity: Literal['info', 'medium', 'high']
    explanation: str = Field(min_length=10, max_length=2500)
    citations: list[Citation] = Field(default_factory=list, max_length=6)
    next_step: str = Field(max_length=800)


class Report(StrictModel):
    summary: str = Field(min_length=10, max_length=2500)
    findings: list[Finding] = Field(default_factory=list, max_length=12)
    unanswered_questions: list[str] = Field(default_factory=list, max_length=10)


class ReviewItem(StrictModel):
    index: int = Field(ge=0)
    verdict: Literal['supported', 'revise', 'unsupported']
    reason: str = Field(min_length=5, max_length=1400)


class Review(StrictModel):
    assessments: list[ReviewItem] = Field(max_length=12)
    summary: str = Field(min_length=5, max_length=1500)


# --------------------------------------------------------------------------- facts

class Fact(StrictModel):
    """One value read from a document, with the exact passage it was read from."""
    value: str = Field(max_length=300)
    quote: str = Field(max_length=600)
    page: int = Field(default=1, ge=1)


class LineItem(StrictModel):
    label: str = Field(max_length=300)
    amount: str = Field(max_length=40)


class DocumentFacts(StrictModel):
    document_id: str
    doc_type: DocType = 'other'
    is_copy: bool = False
    policy_number: Fact | None = None
    incident_date: Fact | None = None
    document_date: Fact | None = None
    inspection_date: Fact | None = None
    invoice_number: Fact | None = None
    claimed_amount: Fact | None = None
    incident_location: Fact | None = None
    line_items: list[LineItem] = Field(default_factory=list, max_length=40)
    subtotal: Fact | None = None
    vat_rate: Fact | None = None
    vat_amount: Fact | None = None
    total: Fact | None = None
    required_documents: list[Fact] = Field(default_factory=list, max_length=10)


class DossierFacts(StrictModel):
    documents: list[DocumentFacts] = Field(max_length=20)


class Decision(StrictModel):
    index: int = Field(ge=0)
    verdict: Literal['confirm', 'dismiss']
    reason: str = Field(min_length=5, max_length=1000)


class Adjudication(StrictModel):
    """Second LLM step of the hybrid workflow: judge rule candidates, add what rules cannot see."""
    decisions: list[Decision] = Field(default_factory=list, max_length=20)
    additional_findings: list[Finding] = Field(default_factory=list, max_length=6)
    summary: str = Field(min_length=10, max_length=2000)


# --------------------------------------------------------------------------- API

class InvestigationRequest(StrictModel):
    objective: str = Field(min_length=10, max_length=2000)
    mode: Mode = 'hybrid'
    allow_external: bool = False


class HumanReview(StrictModel):
    status: Literal['unreviewed', 'accepted', 'needs_followup', 'rejected']
    note: str = Field(default='', max_length=2000)
