"""Learning and assessment schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

QUESTION_TYPE_PATTERN = "^(short_answer|code|numeric|essay|multiple_choice)$"


def _validate_single_link(payload) -> None:
    """An objective already names its concept, so only one may be given."""
    if payload.objective_id and payload.concept_id:
        raise ValueError("Send either objective_id or concept_id, not both")


class QuestionCreateRequest(BaseModel):
    org_id: Optional[str] = None
    topic_id: str
    objective_id: Optional[str] = None
    # The concept this question is evidence for. Without one (and without an
    # objective that names one) attempts cannot update mastery.
    concept_id: Optional[str] = None
    prompt: str = Field(min_length=1)
    question_type: str = Field(
        default="short_answer",
        pattern=QUESTION_TYPE_PATTERN,
    )
    reference_answer: Optional[str] = None
    checks: list[dict] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_link(self) -> "QuestionCreateRequest":
        _validate_single_link(self)
        return self


class QuestionUpdateRequest(BaseModel):
    """Partial question update with optimistic concurrency.

    ``expected_version`` is the question version the editor loaded. A stale
    value is rejected with 409 instead of silently overwriting a concurrent
    author's change. Omitted nullable fields keep their current value; sending
    ``null`` explicitly clears ``objective_id``, ``concept_id`` or
    ``reference_answer``.
    """

    org_id: Optional[str] = None
    expected_version: int = Field(ge=1)
    topic_id: Optional[str] = None
    objective_id: Optional[str] = None
    concept_id: Optional[str] = None
    prompt: Optional[str] = Field(default=None, min_length=1)
    question_type: Optional[str] = Field(default=None, pattern=QUESTION_TYPE_PATTERN)
    reference_answer: Optional[str] = None
    checks: Optional[list[dict]] = None

    @model_validator(mode="after")
    def _one_link(self) -> "QuestionUpdateRequest":
        _validate_single_link(self)
        return self


class QuestionSummaryResponse(BaseModel):
    """Catalogue entry: never carries the answer key.

    ``reference_answer`` and ``checks`` are deliberately absent — a listing is
    readable by learners, so it must not disclose grading material.
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    topic_id: str
    objective_id: Optional[str]
    version: int
    prompt: str
    question_type: str
    created_at: datetime
    # Additive authoring metadata. Neither field is answer-bearing.
    rubric_count: int = 0
    latest_rubric_version: Optional[int] = None


class QuestionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    topic_id: str
    objective_id: Optional[str]
    # The concept whose mastery this question updates, through its objective.
    concept_id: Optional[str]
    concept_name: Optional[str]
    version: int
    prompt: str
    question_type: str
    # ``reference_answer`` and ``checks`` are only populated for topic authors;
    # ``reference_visible`` tells the client which case it received so the UI
    # can say "grading key hidden" instead of implying the question has none.
    reference_answer: Optional[str]
    checks: list[dict]
    reference_visible: bool
    created_at: datetime


class RubricCriterion(BaseModel):
    id: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1)
    max_points: float = Field(gt=0, le=1000)
    check: dict = Field(default_factory=dict)
    partial_credit: bool = False
    acceptable_alternatives: list[str] = Field(default_factory=list)


def _validate_criterion_ids(criteria: list[RubricCriterion]) -> None:
    ids = [criterion.id for criterion in criteria]
    if len(ids) != len(set(ids)):
        raise ValueError("Criterion ids must be unique within a rubric")


class RubricCreateRequest(BaseModel):
    org_id: Optional[str] = None
    criteria: list[RubricCriterion] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_criteria(self) -> "RubricCreateRequest":
        _validate_criterion_ids(self.criteria)
        return self


class RubricUpdateRequest(BaseModel):
    """Replace a rubric's criteria by creating a new immutable version.

    ``expected_version`` prevents a stale editor from forking from an old
    version. Historical attempts keep pointing at the version they were graded
    with, so editing never rewrites historical grading context.
    """

    org_id: Optional[str] = None
    expected_version: int = Field(ge=1)
    criteria: list[RubricCriterion] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_criteria(self) -> "RubricUpdateRequest":
        _validate_criterion_ids(self.criteria)
        return self


class RubricResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    question_id: str
    version: int
    criteria: list[dict]
    # False when the caller may read the rubric but not the grading material:
    # each criterion's ``check`` and ``acceptable_alternatives`` are then empty.
    checks_visible: bool = True
    created_at: datetime


class RubricSummaryResponse(BaseModel):
    """One current rubric in the authoring catalogue (latest version only)."""

    id: str
    question_id: str
    question_prompt: str
    topic_id: str
    version: int
    criterion_count: int
    total_points: float
    checks_visible: bool = True
    created_at: datetime
    updated_at: datetime


class AttemptCreateRequest(BaseModel):
    question_id: str
    org_id: Optional[str] = None
    idempotency_key: Optional[str] = Field(default=None, max_length=120)


class AttemptSubmitRequest(BaseModel):
    response_text: str = Field(min_length=1)


class CriterionResultResponse(BaseModel):
    """A criterion result with machine and human results kept distinct.

    ``points``/``explanation``/``evidence_spans``/``confidence`` are always the
    machine-generated decision. When a human has resolved the criterion,
    ``final_points`` carries the human score and ``review_status`` is
    ``accepted`` or ``corrected``. Consumers must display
    ``final_points ?? points`` as the effective score.
    """

    model_config = ConfigDict(from_attributes=True)

    criterion_id: str
    criterion_description: Optional[str] = None
    points: float
    max_points: float
    evidence_spans: list[dict]
    explanation: Optional[str]
    confidence: float
    review_status: str
    final_points: Optional[float] = None
    review_decision: Optional[str] = None
    review_feedback: Optional[str] = None
    review_reason: Optional[str] = None
    review_revision: int = 0
    reviewed_at: Optional[datetime] = None


class AttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    question_id: str
    status: str
    score: float
    max_score: float
    rubric_version: Optional[int]
    evaluator_version: str
    submitted_at: Optional[datetime]
    machine_score: Optional[float] = None
    review_state: str = "none"
    criterion_results: list[CriterionResultResponse] = Field(default_factory=list)


class AttemptSummaryResponse(BaseModel):
    """One attempt in the learner's own history (no criterion rows)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    question_id: str
    status: str
    score: float
    max_score: float
    rubric_version: Optional[int]
    evaluator_version: str
    submitted_at: Optional[datetime]
    created_at: datetime
    review_state: str = "none"


class MasteryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    concept_id: str
    mastery_probability: float
    evidence_count: int
    state: str
    model_version: str
    last_activity_at: Optional[datetime]


class DiagnosisCreateRequest(BaseModel):
    concept_id: str
    org_id: Optional[str] = None


class DiagnosisResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    concept_id: str
    status: str
    hypotheses: list[dict]
    selected_question_id: Optional[str]
    conclusion: Optional[str]
    evidence_summary: Optional[str]
    created_at: datetime


class MachineResultResponse(BaseModel):
    """The untouched deterministic grading decision for one criterion."""

    points: float
    max_points: float
    evidence_spans: list[dict]
    explanation: Optional[str]
    confidence: float
    review_status: str


class ReviewQueueItemResponse(BaseModel):
    """One criterion awaiting (or carrying) a human review decision."""

    id: str
    attempt_id: str
    question_id: str
    question_prompt: str
    topic_id: str
    org_id: Optional[str]
    learner_id: str
    learner_display_name: Optional[str]
    criterion_id: str
    criterion_description: str
    criterion_max_points: float
    machine_points: float
    machine_explanation: Optional[str]
    confidence: float
    review_status: str
    submitted_at: Optional[datetime]
    created_at: datetime
    review_revision: int
    priority: str


class ReviewHistoryEntry(BaseModel):
    reviewer_id: Optional[str]
    reviewer_display_name: Optional[str]
    decision: str
    previous_points: float
    points: float
    feedback: Optional[str]
    reason: Optional[str]
    created_at: datetime


class ReviewEvidenceResponse(BaseModel):
    passage_id: str
    document_id: str
    document_title: Optional[str]
    locator: Optional[str]
    text: str
    publisher: Optional[str]
    license_status: Optional[str]


class ReviewCriterionResponse(BaseModel):
    id: str
    description: str
    max_points: float
    check: dict
    partial_credit: bool
    acceptable_alternatives: list[str]


class ReviewDetailResponse(BaseModel):
    id: str
    attempt_id: str
    question_id: str
    question_prompt: str
    topic_id: str
    org_id: Optional[str]
    learner_id: str
    learner_display_name: Optional[str]
    response_text: Optional[str]
    criterion: ReviewCriterionResponse
    machine: MachineResultResponse
    review_status: str
    review_revision: int
    reviewed_at: Optional[datetime]
    review_history: list[ReviewHistoryEntry]
    evidence: list[ReviewEvidenceResponse]
    rubric_version: Optional[int]
    evaluator_version: str
    submitted_at: Optional[datetime]
    attempt_score: float
    attempt_machine_score: Optional[float]
    attempt_max_score: float
    review_state: str


class ReviewResolveRequest(BaseModel):
    decision: Literal["accept", "correct"]
    score: Optional[float] = Field(default=None, ge=0)
    feedback: Optional[str] = Field(default=None, max_length=4000)
    reason: Optional[str] = Field(default=None, max_length=2000)
    expected_revision: int = Field(ge=0)


class ReviewSubmitRequest(BaseModel):
    recalled: bool
    quality: int = Field(ge=0, le=5)
    duration_ms: Optional[int] = None


class ReviewResponse(BaseModel):
    schedule_id: str
    status: str
    due_at: datetime
    interval_days: int
    repetitions: int
    lapses: int
