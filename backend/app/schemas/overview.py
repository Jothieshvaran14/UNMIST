"""Overview dashboard schemas.

Every field is an aggregate over rows the caller is allowed to see. There is no
forecast, trend line, or simulated activity: the activity list contains only
persisted events, and mastery values are explicitly labelled provisional.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class OverviewMetrics(BaseModel):
    documents_total: int
    documents_processed: int
    documents_processing: int
    documents_needing_review: int
    topics_total: int
    questions_total: int
    assessments_completed: int
    retention_due: int
    topics_needing_attention: int


class MasteryDistributionBucket(BaseModel):
    state: str
    count: int


class TopicMasterySummary(BaseModel):
    topic_id: str
    topic_name: str
    assessed_concepts: int
    mean_mastery_probability: float
    min_mastery_probability: float
    max_mastery_probability: float


class OverviewMastery(BaseModel):
    model_version: Optional[str]
    assessed_concepts: int
    total_evidence: int
    distribution: list[MasteryDistributionBucket]
    strong_topics: list[TopicMasterySummary]
    attention_topics: list[TopicMasterySummary]
    provisional: bool
    note: str


class ActivityItem(BaseModel):
    kind: str
    id: str
    title: str
    detail: Optional[str]
    occurred_at: datetime
    href: Optional[str]


class OverviewResponse(BaseModel):
    metrics: OverviewMetrics
    mastery: OverviewMastery
    recent_activity: list[ActivityItem]
    generated_at: datetime
