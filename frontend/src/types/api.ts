/**
 * Types mirroring the Unmist API response contracts.
 *
 * These are transcribed from `backend/app/schemas/*.py`. Field names and
 * value domains are taken from the source of truth; nothing here is invented.
 * If the backend changes, these types should change with it.
 */

/* ------------------------------------------------------------------ */
/* Envelopes                                                           */
/* ------------------------------------------------------------------ */

/** `backend/app/schemas/common.py` -> `Page[T]` */
export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

/** `backend/app/schemas/common.py` -> `HealthResponse` */
export interface HealthResponse {
  status: string;
  version: string;
  environment: string;
}

/** `backend/app/errors.py` -> `error_body()` */
export interface ApiErrorBody {
  error: {
    code?: string;
    message?: string;
    details?: unknown;
  };
}

/* ------------------------------------------------------------------ */
/* Auth (`backend/app/schemas/auth.py`)                                */
/* ------------------------------------------------------------------ */

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface OrgMembership {
  org_id: string;
  org_name: string;
  org_slug: string;
  role: string;
  joined_at: string;
}

export interface UserProfile {
  id: string;
  email: string;
  display_name: string | null;
  email_verified: boolean;
  is_active: boolean;
  created_at: string;
  organizations: OrgMembership[];
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface RegisterRequest {
  email: string;
  password: string;
  display_name?: string;
}

/* ------------------------------------------------------------------ */
/* Documents (`backend/app/schemas/documents.py`)                      */
/* ------------------------------------------------------------------ */

/**
 * `DocumentResponse`.
 *
 * NOTE: this payload does **not** carry segmentation state. Segmentation is a
 * separate axis exposed only by `GET /documents/{id}/segmentation`, so the
 * client must request it per document. See `segmentationAvailable` guards.
 */
export interface SourceDocument {
  id: string;
  owner_user_id: string | null;
  org_id: string | null;
  original_filename: string | null;
  media_type: string;
  content_hash: string;
  size_bytes: number;
  page_count: number;
  /** `DocumentProcessingState` value, or null for non-uploaded documents. */
  processing_state: string | null;
  error_category: string | null;
  error_detail: string | null;
  last_job_id: string | null;
  created_at: string;
  updated_at: string;
}

/** `DocumentProcessingStatus` — coarse lifecycle facts for polling. */
export interface DocumentProcessingStatus {
  id: string;
  processing_state: string | null;
  page_count: number;
  pages_processed: number;
  artifacts_ready: boolean;
  retry_available: boolean;
  error_category: string | null;
  error_detail: string | null;
  last_job_id: string | null;
}

/** `SegmentationStatusResponse` — the independent segmentation axis. */
export interface SegmentationStatus {
  id: string;
  segmentation_status: string;
  segmentation_version: string | null;
  segmentation_error_category: string | null;
  segmentation_error_detail: string | null;
  last_segment_job_id: string | null;
  segmentation_run: number;
  segment_available: boolean;
  total_segments: number;
  pending_review: number;
  reviewed: number;
}

/** `OcrRegionResponse` — line-level recognition result with provenance. */
export interface OcrRegion {
  id: string;
  page_id: string;
  region_type: string;
  reading_order: number | null;
  bbox_left: number;
  bbox_top: number;
  bbox_width: number;
  bbox_height: number;
  raw_text: string | null;
  text: string | null;
  confidence: number | null;
  provider: string;
  model_id: string;
  model_version: string | null;
  processing_version: string;
  review_status: string;
  created_at: string;
  updated_at: string;
}

/** `SegmentRegionRef` — page-local provenance for one contributing line. */
export interface SegmentRegionRef {
  region_id: string;
  page_number: number;
  position: number;
  bbox_left: number;
  bbox_top: number;
  bbox_width: number;
  bbox_height: number;
  text: string | null;
  review_status: string;
}

/** `SegmentResponse` — one question/answer candidate. */
export interface DocumentSegment {
  id: string;
  document_id: string;
  parent_id: string | null;
  segment_type: string;
  label: string | null;
  start_page: number;
  end_page: number;
  reading_order: number;
  bbox_left: number;
  bbox_top: number;
  bbox_width: number;
  bbox_height: number;
  text: string | null;
  effective_text: string | null;
  corrected_text: string | null;
  uncertainty: string;
  algorithm: string;
  algorithm_version: string;
  review_status: string;
  reviewed_by: string | null;
  reviewed_at: string | null;
  region_count: number;
  region_refs: SegmentRegionRef[];
  created_at: string;
  updated_at: string;
}

/** `SegmentReviewRequest` — action is exactly "confirm" | "correct". */
export interface SegmentReviewRequest {
  action: "confirm" | "correct";
  corrected_text?: string;
  reason?: string;
}

/** `SegmentReviewResponse` */
export interface SegmentReviewResponse {
  segment_id: string;
  revision: number;
  review_status: string;
  effective_text: string | null;
  reviewed_at: string;
}

/* ------------------------------------------------------------------ */
/* Knowledge (`backend/app/schemas/knowledge.py`)                      */
/* ------------------------------------------------------------------ */

export interface Topic {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  org_id: string | null;
  is_public: boolean;
  created_at: string;
  created_by: string | null;
}

/** `GraphVersionResponse` — immutable version metadata and counts. */
export interface GraphVersion {
  id: string;
  version: number;
  status: string;
  concept_count: number;
  relationship_count: number;
  validation_report: Record<string, unknown>;
  created_at: string;
}

/** `GraphNodeResponse` — one stored concept and the caller's own mastery. */
export interface GraphNode {
  id: string;
  topic_id: string;
  topic_name: string;
  stable_key: string;
  canonical_name: string;
  definition: string | null;
  explanation: string | null;
  aliases: string[];
  difficulty: number | null;
  verification_status: string;
  last_verified_at: string | null;
  mastery_probability: number | null;
  mastery_state: string | null;
  mastery_model_version: string | null;
  mastery_evidence_count: number | null;
  mastery_last_activity_at: string | null;
}

/** `GraphEdgeResponse` — a stored relationship plus recorded evidence. */
export interface GraphEdge {
  id: string;
  from_concept_id: string;
  to_concept_id: string;
  relationship_type: string;
  confidence: number;
  status: string;
  evidence: Array<Record<string, unknown>>;
  evidence_kinds: string[];
}

export interface GraphTopic {
  id: string;
  name: string;
  slug: string;
}

/** `GET /v1/graph` — bounded, authorized node/edge view. */
export interface KnowledgeGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  topics: GraphTopic[];
  relationship_types: string[];
  total_nodes: number;
  total_edges: number;
  returned_nodes: number;
  returned_edges: number;
  truncated: boolean;
  limit: number;
  generated_at: string;
  relationship_semantics: string;
}

/* ------------------------------------------------------------------ */
/* Overview (`backend/app/schemas/overview.py`)                        */
/* ------------------------------------------------------------------ */

export interface OverviewMetrics {
  documents_total: number;
  documents_processed: number;
  documents_processing: number;
  documents_needing_review: number;
  topics_total: number;
  questions_total: number;
  assessments_completed: number;
  retention_due: number;
  topics_needing_attention: number;
}

export interface MasteryDistributionBucket {
  state: string;
  count: number;
}

export interface TopicMasterySummary {
  topic_id: string;
  topic_name: string;
  assessed_concepts: number;
  mean_mastery_probability: number;
  min_mastery_probability: number;
  max_mastery_probability: number;
}

export interface OverviewMastery {
  model_version: string | null;
  assessed_concepts: number;
  total_evidence: number;
  distribution: MasteryDistributionBucket[];
  strong_topics: TopicMasterySummary[];
  attention_topics: TopicMasterySummary[];
  provisional: boolean;
  note: string;
}

export interface ActivityItem {
  kind: string;
  id: string;
  title: string;
  detail: string | null;
  occurred_at: string;
  href: string | null;
}

/** `GET /v1/overview` — real aggregates, no synthetic history. */
export interface Overview {
  metrics: OverviewMetrics;
  mastery: OverviewMastery;
  recent_activity: ActivityItem[];
  generated_at: string;
}

/** `SourceSummaryResponse` — recorded provenance only, never inferred. */
export interface SourceSummary {
  id: string;
  source_type: string;
  canonical_url: string | null;
  publisher: string | null;
  title: string | null;
  license_status: string;
  license_detail: string | null;
  verification_status: string;
  retrieved_at: string | null;
  document_count: number;
  passage_count: number;
}

/** `PassageResponse` — one stored evidence passage plus document provenance. */
export interface Passage {
  id: string;
  document_id: string;
  locator: string | null;
  text: string;
  document_title: string | null;
  source_id: string;
  source_title: string | null;
  publisher: string | null;
  canonical_url: string | null;
  license_status: string;
}

/* ------------------------------------------------------------------ */
/* Learning (`backend/app/schemas/learning.py`)                        */
/* ------------------------------------------------------------------ */

export interface Mastery {
  concept_id?: string;
  concept_name?: string;
  value?: number;
  [key: string]: unknown;
}

/**
 * `GET /v1/learners/me/mastery` (MasteryResponse).
 *
 * `mastery_probability` is a *provisional model estimate*, never an
 * established fact — the UI must label it with `model_version` and
 * `evidence_count` wherever it is shown.
 */
export interface MasteryEntry {
  concept_id: string;
  mastery_probability: number;
  evidence_count: number;
  state: string;
  model_version: string;
  last_activity_at: string | null;
}

/** One prerequisite hypothesis from `build_hypotheses` (machine-generated). */
export interface DiagnosisHypothesis {
  concept_id: string;
  stable_key: string;
  canonical_name: string;
  mastery_probability: number;
  evidence_count: number;
  likely_gap: boolean;
  information_gain: number;
}

/** `POST /v1/learners/me/diagnoses` (DiagnosisResponse). */
export interface Diagnosis {
  id: string;
  concept_id: string;
  status: string;
  hypotheses: DiagnosisHypothesis[];
  selected_question_id: string | null;
  conclusion: string | null;
  evidence_summary: string | null;
  created_at: string;
}

export interface ReviewItem {
  id?: string;
  schedule_id?: string;
  [key: string]: unknown;
}

/* ------------------------------------------------------------------ */
/* Questions, rubrics, attempts                                        */
/* ------------------------------------------------------------------ */

/**
 * `QuestionSummaryResponse` — a catalogue entry.
 *
 * Deliberately carries no `reference_answer` or `checks`: a listing is
 * readable by learners, so the backend never puts grading material in it.
 */
export interface QuestionSummary {
  id: string;
  topic_id: string;
  objective_id: string | null;
  version: number;
  prompt: string;
  question_type: string;
  created_at: string;
  /** Additive authoring metadata; neither field carries grading material. */
  rubric_count: number;
  latest_rubric_version: number | null;
}

/**
 * `QuestionResponse`.
 *
 * `reference_answer` and `checks` are populated only for topic authors.
 * `reference_visible` says which case this is, so the UI can state that the
 * grading key is withheld rather than imply the question has none.
 */
export interface Question extends QuestionSummary {
  /** The concept whose mastery attempts update; null when not linked. */
  concept_id: string | null;
  concept_name: string | null;
  reference_answer: string | null;
  checks: Array<Record<string, unknown>>;
  reference_visible: boolean;
}

/** `RubricCriterion` — `check` and `acceptable_alternatives` are empty for learners. */
export interface RubricCriterion {
  id: string;
  description: string;
  max_points: number;
  check: Record<string, unknown>;
  partial_credit: boolean;
  acceptable_alternatives: string[];
}

/** `RubricResponse` — `checks_visible` is false when grading material is redacted. */
export interface Rubric {
  id: string;
  question_id: string;
  version: number;
  criteria: RubricCriterion[];
  checks_visible: boolean;
  created_at: string;
}

/** A citation into the learner's own response (offsets + exact text). */
export interface EvidenceSpan {
  start: number;
  end: number;
  text: string;
}

/**
 * `CriterionResultResponse` — one graded rubric criterion.
 *
 * `points`/`explanation`/`evidence_spans`/`confidence` are always the machine
 * decision. When a human resolves the criterion, `final_points` holds the
 * human score and `review_status` is `accepted` or `corrected`. Display
 * `final_points ?? points` as the effective score.
 */
export interface CriterionResult {
  criterion_id: string;
  criterion_description: string | null;
  points: number;
  max_points: number;
  evidence_spans: EvidenceSpan[];
  explanation: string | null;
  confidence: number;
  review_status: string;
  final_points: number | null;
  review_decision: string | null;
  review_feedback: string | null;
  review_reason: string | null;
  review_revision: number;
  reviewed_at: string | null;
}

/** `AttemptResponse` — a persisted attempt with criterion-level results. */
export interface Attempt {
  id: string;
  question_id: string;
  status: string;
  score: number;
  max_score: number;
  rubric_version: number | null;
  evaluator_version: string;
  submitted_at: string | null;
  machine_score: number | null;
  review_state: string;
  criterion_results: CriterionResult[];
}

/** `AttemptSummaryResponse` — one row of the learner's own history. */
export interface AttemptSummary {
  id: string;
  question_id: string;
  status: string;
  score: number;
  max_score: number;
  rubric_version: number | null;
  evaluator_version: string;
  submitted_at: string | null;
  created_at: string;
  review_state: string;
}

/** `RubricSummaryResponse` — one current rubric in the authoring catalogue. */
export interface RubricSummary {
  id: string;
  question_id: string;
  question_prompt: string;
  topic_id: string;
  version: number;
  criterion_count: number;
  total_points: number;
  checks_visible: boolean;
  created_at: string;
  updated_at: string;
}

/** One entry in a criterion's append-only human review history. */
export interface ReviewHistoryEntry {
  reviewer_id: string | null;
  reviewer_display_name: string | null;
  decision: string;
  previous_points: number;
  points: number;
  feedback: string | null;
  reason: string | null;
  created_at: string;
}

/** `ReviewQueueItemResponse` — one criterion awaiting a human decision. */
export interface ReviewQueueItem {
  id: string;
  attempt_id: string;
  question_id: string;
  question_prompt: string;
  topic_id: string;
  org_id: string | null;
  learner_id: string;
  learner_display_name: string | null;
  criterion_id: string;
  criterion_description: string;
  criterion_max_points: number;
  machine_points: number;
  machine_explanation: string | null;
  confidence: number;
  review_status: string;
  submitted_at: string | null;
  created_at: string;
  review_revision: number;
  priority: string;
}

export interface ReviewEvidence {
  passage_id: string;
  document_id: string;
  document_title: string | null;
  locator: string | null;
  text: string;
  publisher: string | null;
  license_status: string | null;
}

export interface ReviewCriterion {
  id: string;
  description: string;
  max_points: number;
  check: Record<string, unknown>;
  partial_credit: boolean;
  acceptable_alternatives: string[];
}

export interface MachineResult {
  points: number;
  max_points: number;
  evidence_spans: EvidenceSpan[];
  explanation: string | null;
  confidence: number;
  review_status: string;
}

/** `ReviewDetailResponse` — machine result, human decision and history. */
export interface ReviewDetail {
  id: string;
  attempt_id: string;
  question_id: string;
  question_prompt: string;
  topic_id: string;
  org_id: string | null;
  learner_id: string;
  learner_display_name: string | null;
  response_text: string | null;
  criterion: ReviewCriterion;
  machine: MachineResult;
  review_status: string;
  review_revision: number;
  reviewed_at: string | null;
  review_history: ReviewHistoryEntry[];
  evidence: ReviewEvidence[];
  rubric_version: number | null;
  evaluator_version: string;
  submitted_at: string | null;
  attempt_score: number;
  attempt_machine_score: number | null;
  attempt_max_score: number;
  review_state: string;
}

/* ------------------------------------------------------------------ */
/* Profiles                                                            */
/* ------------------------------------------------------------------ */

/* ------------------------------------------------------------------ */
/* Profiles (`backend/app/schemas/profile.py` + `services/profiles`)   */
/* ------------------------------------------------------------------ */

/** One entry of `ProfileResponse.mastery` (see services/profiles/profile.py). */
export interface ProfileMasteryEntry {
  concept_id: string;
  canonical_name: string;
  topic_id: string | null;
  mastery_probability: number;
  evidence_count: number;
  state: string;
  model_version: string;
  last_activity_at: string | null;
}

/** One entry of `ProfileResponse.retention`. */
export interface ProfileRetentionEntry {
  concept_id: string;
  canonical_name: string;
  status: string;
  due_at: string | null;
  interval_days: number;
  lapses: number;
  timezone: string | null;
}

/** One entry of `ProfileResponse.assessment_history`. */
export interface ProfileAttemptEntry {
  attempt_id: string;
  question_id: string;
  status: string;
  score: number | null;
  max_score: number | null;
  rubric_version: string | null;
  evaluator_version: string | null;
  submitted_at: string | null;
}

/** One entry of `ProfileResponse.diagnoses`. */
export interface ProfileDiagnosisEntry {
  diagnosis_id: string;
  concept_id: string;
  status: string;
  conclusion: string | null;
  created_at: string;
}

/** `GET /v1/me/profile` (profiles router is mounted without a sub-prefix) */
export interface LearnerProfile {
  learner_id: string;
  org_id: string | null;
  mastery: ProfileMasteryEntry[];
  retention: ProfileRetentionEntry[];
  prerequisite_gaps: ProfileMasteryEntry[];
  assessment_history: ProfileAttemptEntry[];
  diagnoses: ProfileDiagnosisEntry[];
  topics: Array<{ topic_id: string; name: string; slug: string }>;
}

/* ------------------------------------------------------------------ */
/* Portfolio (`backend/app/schemas/profile.py`)                        */
/* ------------------------------------------------------------------ */

/** `GET|PATCH /v1/me/portfolio/settings` — publishing is explicit opt-in. */
export interface PortfolioSettings {
  public_id: string;
  is_public: boolean;
  headline: string | null;
  bio: string | null;
  show_assessed_only: boolean;
  published_at: string | null;
}

export interface PortfolioSettingsUpdate {
  is_public?: boolean;
  headline?: string;
  bio?: string;
  show_assessed_only?: boolean;
}

/** `GET|POST /v1/me/portfolio/items` */
export interface PortfolioItem {
  id: string;
  item_type: string;
  title: string;
  evidence_summary: string | null;
  is_self_reported: boolean;
  visibility: string;
  score: number | null;
  max_score: number | null;
}

export interface PortfolioItemCreate {
  item_type: "concept" | "skill" | "project" | "assessment" | "certificate";
  title: string;
  concept_id?: string;
  evidence_summary?: string;
  visibility?: "private" | "public";
  score?: number;
  max_score?: number;
}

/** One item as exposed publicly (never carries private source content). */
export interface PublicPortfolioItem {
  item_type: string;
  title: string;
  evidence_summary: string | null;
  is_self_reported: boolean;
  verification_note: string;
  score: number | null;
  max_score: number | null;
}

/** `GET /v1/portfolios/{public_id}` — authorized public read only. */
export interface PublicProfile {
  public_id: string;
  headline: string | null;
  bio: string | null;
  items: PublicPortfolioItem[];
  limitations: string;
}
