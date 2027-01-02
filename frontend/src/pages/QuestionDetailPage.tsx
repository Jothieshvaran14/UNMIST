/**
 * Question detail and the assessment journey.
 *
 * Endpoints, all real:
 *   - `GET  /v1/questions/{id}`                 prompt + provenance (+ key for authors)
 *   - `GET  /v1/questions/{id}/rubrics`         rubric criteria (checks redacted for learners)
 *   - `GET  /v1/assessments?question_id=…`      this learner's own prior attempts
 *   - `POST /v1/assessments`                    start an attempt
 *   - `POST /v1/assessments/{id}/submit`        deterministic, criterion-level grading
 *   - `GET  /v1/assessments/{id}`               read a persisted result back
 *
 * Honesty boundaries: the reference answer and grading checks are rendered
 * only when the server says they are visible; an attempt result is labelled
 * with its evaluator version; and no accuracy claim is made for the checks.
 */

import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ArrowLeft,
  BookOpen,
  CheckCircle2,
  ClipboardCheck,
  FileQuestion,
  ListChecks,
  Pencil,
  Plus,
  RefreshCw,
  Send,
  ShieldQuestion,
} from "lucide-react";
import { useAsyncData } from "@/hooks/useAsyncData";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorState,
  Field,
  LoadingRow,
  Stat,
  toUserMessage,
  useToast,
  type BadgeTone,
} from "@/components/ui";
import * as api from "@/services/api";
import type { Attempt, CriterionResult, RubricCriterion } from "@/types/api";

function formatPoints(value: number): string {
  if (!Number.isFinite(value)) return "—";
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

function formatDate(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function attemptTone(status: string): BadgeTone {
  if (status === "graded") return "success";
  if (status === "in_progress") return "info";
  return "neutral";
}

function reviewTone(status: string): BadgeTone {
  return status === "review" ? "warning" : "neutral";
}

function CriterionResultRow({
  result,
  description,
}: {
  result: CriterionResult;
  description: string | undefined;
}) {
  // The effective score is the human score when one exists, otherwise the
  // machine score. Both remain visible so a correction is never hidden.
  const effective = result.final_points ?? result.points;
  const passed = effective >= result.max_points;
  const reviewed = result.final_points !== null;
  return (
    <li className="region-ref">
      <span className="region-ref__page" aria-hidden="true">
        {passed ? <CheckCircle2 style={{ width: 16, height: 16 }} /> : <ShieldQuestion style={{ width: 16, height: 16 }} />}
      </span>
      <span className="grow">
        <div className="row gap-2 wrap">
          <strong>{description || result.criterion_description || result.criterion_id}</strong>
          <Badge tone={passed ? "success" : "warning"}>
            {formatPoints(effective)} / {formatPoints(result.max_points)}
          </Badge>
          <Badge tone={reviewTone(result.review_status)}>{result.review_status}</Badge>
          {reviewed && (
            <span className="text-xs text-muted">
              machine {formatPoints(result.points)}
            </span>
          )}
        </div>
        {result.explanation && <div className="text-sm">{result.explanation}</div>}
        {result.review_feedback && (
          <div className="text-sm">
            <strong>Reviewer feedback:</strong> {result.review_feedback}
          </div>
        )}
        {result.evidence_spans.length > 0 && (
          <div className="row gap-2 wrap" style={{ marginTop: 4 }}>
            <span className="text-xs text-muted">Cited from your answer:</span>
            {result.evidence_spans.map((span, index) => (
              <code key={`${span.start}-${span.end}-${index}`} className="mono text-xs">
                “{span.text}”
              </code>
            ))}
          </div>
        )}
        <div className="text-xs text-muted">
          criterion <span className="mono">{result.criterion_id}</span> · check confidence{" "}
          {result.confidence.toFixed(2)}
        </div>
      </span>
    </li>
  );
}

function CriterionRow({ criterion }: { criterion: RubricCriterion }) {
  return (
    <li className="region-ref">
      <span className="region-ref__page">{formatPoints(criterion.max_points)} pt</span>
      <span className="grow">
        <div className="row gap-2 wrap">
          <strong>{criterion.description}</strong>
          {criterion.partial_credit && <Badge tone="info">partial credit</Badge>}
        </div>
        <div className="text-xs text-muted">
          criterion <span className="mono">{criterion.id}</span>
        </div>
      </span>
    </li>
  );
}

function AttemptResult({
  attempt,
  criteria,
}: {
  attempt: Attempt;
  criteria: RubricCriterion[];
}) {
  const byId = new Map(criteria.map((criterion) => [criterion.id, criterion.description]));
  return (
    <div className="stack gap-4">
      <div className="row gap-4 wrap">
        <Stat
          label="Score"
          value={`${formatPoints(attempt.score)} / ${formatPoints(attempt.max_score)}`}
          note={`rubric v${attempt.rubric_version ?? "—"}`}
        />
        <Stat label="Status" value={<Badge tone={attemptTone(attempt.status)}>{attempt.status}</Badge>} />
        {attempt.machine_score != null && attempt.machine_score !== attempt.score && (
          <Stat
            label="Machine score"
            value={`${formatPoints(attempt.machine_score)} / ${formatPoints(attempt.max_score)}`}
            note="preserved before human review"
          />
        )}
        <Stat
          label="Review state"
          value={<Badge tone={attempt.review_state === "resolved" ? "success" : attempt.review_state === "pending" ? "warning" : "neutral"}>{attempt.review_state}</Badge>}
          note="human grading review"
        />
        <Stat
          label="Evaluator"
          value={<span className="mono text-sm">{attempt.evaluator_version}</span>}
          note="deterministic checks"
        />
      </div>
      <p className="text-xs text-muted">
        Submitted {formatDate(attempt.submitted_at)}. Result id <span className="mono">{attempt.id}</span>
      </p>
      <ul className="stack gap-2">
        {attempt.criterion_results.map((result) => (
          <CriterionResultRow
            key={result.criterion_id}
            result={result}
            description={byId.get(result.criterion_id)}
          />
        ))}
      </ul>
      <Alert tone="info" title="What this score means">
        Each criterion is evaluated by a deterministic check against the rubric. This is not a
        claim of general assessment accuracy, and a check marked <em>review</em> needs a human
        decision.
      </Alert>
    </div>
  );
}

export function QuestionDetailPage() {
  const { questionId = "" } = useParams();
  const toast = useToast();

  const question = useAsyncData((signal) => api.getQuestion(questionId, signal), [questionId]);
  const topic = useAsyncData(
    (signal) => api.getTopic(question.data!.topic_id, signal),
    [question.data?.topic_id],
    { enabled: question.data !== null },
  );
  const rubrics = useAsyncData((signal) => api.listRubrics(questionId, signal), [questionId]);
  const attempts = useAsyncData(
    (signal) => api.listAttempts({ question_id: questionId, limit: 20 }, signal),
    [questionId],
  );

  const [response, setResponse] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [result, setResult] = useState<Attempt | null>(null);
  const [openingId, setOpeningId] = useState<string | null>(null);
  const [resultError, setResultError] = useState<string | null>(null);

  const latestRubric = rubrics.data?.[0] ?? null;
  const canSubmit = latestRubric !== null && response.trim().length > 0 && !submitting;

  async function submit() {
    const answer = response.trim();
    if (!answer) {
      setSubmitError("Write an answer before submitting.");
      return;
    }
    if (!latestRubric) {
      setSubmitError("This question has no rubric yet, so it cannot be graded.");
      return;
    }
    setSubmitting(true);
    setSubmitError(null);
    setResultError(null);
    try {
      // The attempt is created first, then graded; both are real persisted
      // server operations. `org_id` is intentionally omitted — the question's
      // own authorization already decided who may attempt it.
      const attempt = await api.createAttempt({ question_id: questionId });
      const graded = await api.submitAttempt(attempt.id, answer);
      setResult(graded);
      setResponse("");
      attempts.reload();
      toast.success(
        "Answer graded",
        `${formatPoints(graded.score)} of ${formatPoints(graded.max_score)} points`,
      );
    } catch (err) {
      setSubmitError(toUserMessage(err));
    } finally {
      setSubmitting(false);
    }
  }

  async function openAttempt(attemptId: string) {
    setOpeningId(attemptId);
    setResultError(null);
    try {
      setResult(await api.getAttempt(attemptId));
    } catch (err) {
      setResultError(toUserMessage(err));
    } finally {
      setOpeningId(null);
    }
  }

  if (question.initialLoading) {
    return (
      <div className="card card--pad">
        <LoadingRow label="Loading question…" />
      </div>
    );
  }

  if (question.error) {
    return (
      <div className="card card--pad">
        <ErrorState error={question.error} onRetry={question.reload} />
        <div style={{ marginTop: "var(--space-4)" }}>
          <Link to="/questions">
            <Button variant="ghost" icon={<ArrowLeft />}>
              Question catalogue
            </Button>
          </Link>
        </div>
      </div>
    );
  }

  if (!question.data) {
    return (
      <div className="card card--pad">
        <EmptyState
          icon={<FileQuestion />}
          title="Question not found"
          description="This question either does not exist or is not visible to your account."
          action={
            <Link to="/questions">
              <Button variant="primary">Back to the catalogue</Button>
            </Link>
          }
        />
      </div>
    );
  }

  const q = question.data;
  const criteria = latestRubric?.criteria ?? [];

  return (
    <>
      <div className="page-head">
        <div className="page-head__title">
          <span className="page-head__eyebrow">Assessment · question</span>
          <h1>Answer and inspect the result</h1>
          <p className="page-head__desc">
            Read the prompt and rubric, submit an answer, and see deterministic criterion-level
            results. Prior attempts are private to your account.
          </p>
        </div>
        <div className="page-head__actions">
          {q.reference_visible && (
            <>
              <Link to={`/questions/${encodeURIComponent(q.id)}/edit`}>
                <Button variant="secondary" icon={<Pencil />}>
                  Edit question
                </Button>
              </Link>
              {latestRubric ? (
                <Link
                  to={`/questions/${encodeURIComponent(q.id)}/rubrics/${encodeURIComponent(
                    latestRubric.id,
                  )}/edit`}
                >
                  <Button variant="secondary" icon={<ListChecks />}>
                    Edit rubric
                  </Button>
                </Link>
              ) : (
                <Link to={`/questions/${encodeURIComponent(q.id)}/rubrics/new`}>
                  <Button variant="secondary" icon={<Plus />}>
                    Add rubric
                  </Button>
                </Link>
              )}
              <Link to="/assessments/review">
                <Button variant="ghost" icon={<ClipboardCheck />}>
                  Review queue
                </Button>
              </Link>
            </>
          )}
          <Link to="/questions">
            <Button variant="ghost" icon={<ArrowLeft />}>
              Catalogue
            </Button>
          </Link>
          <Button
            variant="ghost"
            icon={<RefreshCw />}
            onClick={() => {
              question.reload();
              rubrics.reload();
              attempts.reload();
            }}
            disabled={question.refreshing || rubrics.refreshing}
          >
            Refresh
          </Button>
        </div>
      </div>

      <div className="stack gap-5">
        <Card title="Prompt" icon={<FileQuestion />}>
          <div className="stack gap-4">
            <p style={{ fontSize: "1.05rem", margin: 0 }}>{q.prompt}</p>
            <dl className="dl">
              <dt>Type</dt>
              <dd className="mono">{q.question_type}</dd>
              <dt>Version</dt>
              <dd>v{q.version}</dd>
              <dt>Topic</dt>
              <dd>
                {topic.data ? (
                  <Link to={`/knowledge/${encodeURIComponent(topic.data.id)}`}>{topic.data.name}</Link>
                ) : (
                  <span className="mono">{q.topic_id}</span>
                )}
              </dd>
              <dt>Concept</dt>
              <dd>{q.concept_name ?? "Not linked. Attempts do not update mastery."}</dd>
              <dt>Created</dt>
              <dd>{formatDate(q.created_at)}</dd>
            </dl>

            {q.reference_visible ? (
              <Alert tone="info" title="Answer key (visible to topic authors)">
                {q.reference_answer ? (
                  <p style={{ margin: "0 0 var(--space-2)" }}>{q.reference_answer}</p>
                ) : (
                  <p style={{ margin: "0 0 var(--space-2)" }}>No reference answer was recorded.</p>
                )}
                {q.checks.length > 0 && (
                  <pre className="mono text-xs" style={{ margin: 0, whiteSpace: "pre-wrap" }}>
                    {JSON.stringify(q.checks, null, 2)}
                  </pre>
                )}
              </Alert>
            ) : (
              <Alert tone="warning" title="Grading key hidden">
                You are viewing this question as a learner. The reference answer and grading
                checks are withheld so they cannot be used to game the assessment.
              </Alert>
            )}
          </div>
        </Card>

        <Card
          title={latestRubric ? `Rubric v${latestRubric.version}` : "Rubric"}
          icon={<ListChecks />}
          action={
            latestRubric && (
              <Badge tone={latestRubric.checks_visible ? "success" : "neutral"}>
                {latestRubric.checks_visible ? "checks visible" : "checks redacted"}
              </Badge>
            )
          }
        >
          {rubrics.initialLoading ? (
            <LoadingRow label="Loading rubric…" />
          ) : rubrics.error ? (
            <ErrorState error={rubrics.error} onRetry={rubrics.reload} compact />
          ) : !latestRubric ? (
            <EmptyState
              icon={<ListChecks />}
              title="No rubric yet"
              description="This question has no rubric version, so it cannot be graded. An attempt is disabled until one exists."
            />
          ) : (
            <div className="stack gap-4">
              <ul className="stack gap-2">
                {criteria.map((criterion) => (
                  <CriterionRow key={criterion.id} criterion={criterion} />
                ))}
              </ul>
              <p className="text-xs text-muted">
                {latestRubric.checks_visible
                  ? "Checks and acceptable alternatives are shown because you author this topic."
                  : "How each criterion is checked is withheld; the descriptions and point values are what you are assessed on."}
              </p>
            </div>
          )}
        </Card>

        <Card title="Your answer" icon={<ClipboardCheck />}>
          <div className="stack gap-4">
            {rubrics.data && rubrics.data.length === 0 && (
              <Alert tone="warning" title="Attempt disabled">
                There is no rubric to grade against, so no attempt can be created.
              </Alert>
            )}
            {submitError && (
              <Alert tone="danger" title="Could not submit the attempt">
                {submitError}
              </Alert>
            )}
            <Field
              label="Response"
              htmlFor="attempt-response"
              hint="Your answer is graded against the rubric above. It is stored with your attempt."
              required
            >
              <textarea
                id="attempt-response"
                className="textarea"
                style={{ minHeight: 130 }}
                value={response}
                onChange={(event) => setResponse(event.target.value)}
                placeholder="Write your answer here…"
                disabled={submitting}
              />
            </Field>
            <div className="row gap-2">
              <Button
                variant="primary"
                icon={<Send />}
                loading={submitting}
                disabled={!canSubmit}
                onClick={submit}
              >
                Submit for grading
              </Button>
              <span className="text-xs text-muted">
                Creates a new attempt, then grades it. Grading is deterministic.
              </span>
            </div>
          </div>
        </Card>

        {resultError && (
          <Alert tone="danger" title="Could not load that attempt">
            {resultError}
          </Alert>
        )}

        {result && (
          <Card title="Criterion results" icon={<CheckCircle2 />}>
            <AttemptResult attempt={result} criteria={criteria} />
          </Card>
        )}

        <Card
          title={`Your attempts (${attempts.data?.total ?? 0})`}
          icon={<BookOpen />}
          action={
            <Button
              size="sm"
              variant="ghost"
              icon={<RefreshCw />}
              onClick={attempts.reload}
              disabled={attempts.refreshing}
            >
              Refresh
            </Button>
          }
        >
          {attempts.initialLoading ? (
            <LoadingRow label="Loading attempts…" />
          ) : attempts.error ? (
            <ErrorState error={attempts.error} onRetry={attempts.reload} compact />
          ) : (attempts.data?.items.length ?? 0) === 0 ? (
            <EmptyState
              icon={<ClipboardCheck />}
              title="No attempts yet"
              description="Submit an answer above; the persisted attempt and its criterion results will appear here, including after a refresh or a new login."
            />
          ) : (
            <ul className="stack gap-2">
              {attempts.data!.items.map((attempt) => (
                <li className="region-ref" key={attempt.id}>
                  <span className="region-ref__page mono">{attempt.id.slice(0, 8)}</span>
                  <span className="grow">
                    <div className="row gap-2 wrap">
                      <Badge tone={attemptTone(attempt.status)}>{attempt.status}</Badge>
                      <span className="text-sm">
                        {formatPoints(attempt.score)} / {formatPoints(attempt.max_score)} points
                      </span>
                      <span className="text-xs text-muted">
                        {formatDate(attempt.submitted_at || attempt.created_at)}
                      </span>
                    </div>
                    <div className="text-xs text-muted">
                      rubric v{attempt.rubric_version ?? "—"} · {attempt.evaluator_version}
                    </div>
                  </span>
                  <Button
                    size="sm"
                    variant="secondary"
                    loading={openingId === attempt.id}
                    onClick={() => openAttempt(attempt.id)}
                  >
                    View result
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  );
}
