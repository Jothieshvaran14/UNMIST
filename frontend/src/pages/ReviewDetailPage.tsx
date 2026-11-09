/**
 * Human grading review detail.
 *
 * `GET  /v1/reviews/{id}`         response, criterion, machine result, evidence, history
 * `POST /v1/reviews/{id}/resolve` accept or correct exactly once
 *
 * The machine result is never overwritten. Accepting keeps its score; correcting
 * stores a separate human score. Both append an immutable history entry, and a
 * stale or duplicate attempt returns 409 so two reviewers cannot silently
 * overwrite each other.
 */

import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ClipboardCheck,
  FileText,
  History,
  RefreshCw,
  Scale,
  Send,
  ShieldCheck,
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
import { ApiClientError } from "@/services/http";
import type { ReviewDetail } from "@/types/api";

function formatPoints(value: number): string {
  if (!Number.isFinite(value)) return "—";
  return Number.isInteger(value) ? String(value) : value.toFixed(2);
}

function formatDate(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function statusTone(status: string): BadgeTone {
  if (status === "accepted") return "success";
  if (status === "corrected") return "info";
  if (status === "review") return "warning";
  return "neutral";
}

function decisionTone(decision: string): BadgeTone {
  return decision === "accept" ? "success" : "info";
}

export function ReviewDetailPage() {
  const { reviewId = "" } = useParams();
  const toast = useToast();
  const review = useAsyncData((signal) => api.getReview(reviewId, signal), [reviewId]);

  const [decision, setDecision] = useState<"accept" | "correct">("accept");
  const [score, setScore] = useState("");
  const [feedback, setFeedback] = useState("");
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [conflict, setConflict] = useState<string | null>(null);

  const detail: ReviewDetail | null = review.data;
  const pending = detail?.review_status === "review";

  async function resolve(event: FormEvent) {
    event.preventDefault();
    if (!detail || submitting) return;
    setFormError(null);
    setConflict(null);

    let correctedScore: number | undefined;
    if (decision === "correct") {
      const value = Number(score);
      if (!score.trim() || !Number.isFinite(value)) {
        setFormError("Enter the corrected score.");
        return;
      }
      if (value < 0 || value > detail.criterion.max_points) {
        setFormError(`Score must be between 0 and ${formatPoints(detail.criterion.max_points)}.`);
        return;
      }
      correctedScore = value;
    }

    setSubmitting(true);
    try {
      const updated = await api.resolveReview(reviewId, {
        decision,
        ...(correctedScore === undefined ? {} : { score: correctedScore }),
        feedback: feedback.trim() || undefined,
        reason: reason.trim() || undefined,
        expected_revision: detail.review_revision,
      });
      review.setData(updated);
      toast.success(
        decision === "accept" ? "Machine result accepted" : "Machine result corrected",
        "The human decision is recorded with an audit history entry.",
      );
    } catch (error) {
      if (error instanceof ApiClientError && error.status === 409) {
        setConflict(toUserMessage(error));
        review.reload();
      } else {
        setFormError(toUserMessage(error));
      }
    } finally {
      setSubmitting(false);
    }
  }

  if (review.initialLoading) {
    return (
      <div className="card card--pad">
        <LoadingRow label="Loading review item…" />
      </div>
    );
  }

  if (review.error) {
    return (
      <div className="card card--pad">
        <ErrorState error={review.error} onRetry={review.reload} />
        <div style={{ marginTop: "var(--space-4)" }}>
          <Link to="/assessments/review">
            <Button variant="ghost" icon={<ArrowLeft />}>
              Review queue
            </Button>
          </Link>
        </div>
      </div>
    );
  }

  if (!detail) {
    return (
      <div className="card card--pad">
        <EmptyState
          icon={<ShieldCheck />}
          title="Review item not found"
          description="This item either does not exist or is outside the topics you may review."
          action={
            <Link to="/assessments/review">
              <Button variant="primary">Back to the queue</Button>
            </Link>
          }
        />
      </div>
    );
  }

  const machine = detail.machine;

  return (
    <div className="stack gap-5">
      <div className="page-head">
        <div className="page-head__title">
          <span className="page-head__eyebrow">Learning · review</span>
          <h1>Review a criterion result</h1>
          <p className="page-head__desc">
            Inspect the learner&apos;s answer, the machine decision, and its evidence before
            accepting or correcting the result. The machine result is preserved either way.
          </p>
        </div>
        <div className="page-head__actions">
          <Link to="/assessments/review">
            <Button variant="ghost" icon={<ArrowLeft />}>
              Queue
            </Button>
          </Link>
          <Button
            variant="ghost"
            icon={<RefreshCw />}
            onClick={review.reload}
            disabled={review.refreshing}
          >
            Refresh
          </Button>
        </div>
      </div>

      {conflict && (
        <Alert tone="danger" title="This item changed while you were reviewing it">
          {conflict} The latest state has been reloaded; check it before deciding again.
        </Alert>
      )}

      <div className="grid grid--2">
        <Card title="Question and learner" icon={<ClipboardCheck />}>
          <dl className="dl">
            <dt>Question</dt>
            <dd>{detail.question_prompt}</dd>
            <dt>Learner</dt>
            <dd>{detail.learner_display_name ?? detail.learner_id}</dd>
            <dt>Submitted</dt>
            <dd>{formatDate(detail.submitted_at)}</dd>
            <dt>Rubric version</dt>
            <dd>v{detail.rubric_version ?? "—"}</dd>
            <dt>Evaluator</dt>
            <dd className="mono text-sm">{detail.evaluator_version}</dd>
            <dt>Attempt score</dt>
            <dd>
              {formatPoints(detail.attempt_score)} / {formatPoints(detail.attempt_max_score)}
              {detail.attempt_machine_score != null && (
                <span className="text-xs text-muted">
                  {" "}
                  (machine {formatPoints(detail.attempt_machine_score)})
                </span>
              )}
            </dd>
            <dt>Review state</dt>
            <dd>
              <Badge tone={statusTone(detail.review_status)}>{detail.review_status}</Badge>{" "}
              <span className="text-xs text-muted">
                attempt {detail.review_state} · revision {detail.review_revision}
              </span>
            </dd>
          </dl>
        </Card>

        <Card title="Criterion" icon={<Scale />}>
          <div className="stack gap-3">
            <div className="row gap-2 wrap">
              <strong>{detail.criterion.description}</strong>
              <Badge tone="neutral">
                {formatPoints(detail.criterion.max_points)} points
              </Badge>
              {detail.criterion.partial_credit && <Badge tone="info">partial credit</Badge>}
            </div>
            <div className="text-xs text-muted">
              criterion <span className="mono">{detail.criterion.id}</span>
            </div>
            {Object.keys(detail.criterion.check).length > 0 ? (
              <pre className="mono text-xs" style={{ margin: 0, whiteSpace: "pre-wrap" }}>
                {JSON.stringify(detail.criterion.check, null, 2)}
              </pre>
            ) : (
              <Alert tone="warning" title="No deterministic check">
                This criterion has no check, so it can only be decided by a human reviewer.
              </Alert>
            )}
            {detail.criterion.acceptable_alternatives.length > 0 && (
              <div className="text-sm">
                <strong>Acceptable alternatives:</strong>{" "}
                {detail.criterion.acceptable_alternatives.join(", ")}
              </div>
            )}
          </div>
        </Card>
      </div>

      <Card title="Learner response" icon={<FileText />}>
        {detail.response_text ? (
          <blockquote
            style={{
              margin: 0,
              padding: "var(--space-3) var(--space-4)",
              borderLeft: "3px solid var(--accent)",
              background: "var(--surface-2)",
              whiteSpace: "pre-wrap",
            }}
          >
            {detail.response_text}
          </blockquote>
        ) : (
          <EmptyState
            icon={<FileText />}
            title="No response text"
            description="This attempt has no stored response text."
          />
        )}
      </Card>

      <Card
        title="Machine result"
        icon={<CheckCircle2 />}
        action={<Badge tone={statusTone(machine.review_status)}>{machine.review_status}</Badge>}
      >
        <div className="stack gap-4">
          <div className="row gap-4 wrap">
            <Stat
              label="Machine score"
              value={`${formatPoints(machine.points)} / ${formatPoints(machine.max_points)}`}
              note="preserved after any human decision"
            />
            <Stat label="Confidence" value={machine.confidence.toFixed(2)} note="check confidence" />
          </div>
          {machine.explanation && <p style={{ margin: 0 }}>{machine.explanation}</p>}
          {machine.evidence_spans.length > 0 && (
            <div className="stack gap-2">
              <strong className="text-sm">Cited from the learner&apos;s answer</strong>
              <div className="row gap-2 wrap">
                {machine.evidence_spans.map((span, index) => (
                  <code key={`${span.start}-${span.end}-${index}`} className="mono text-xs">
                    “{span.text}”
                  </code>
                ))}
              </div>
            </div>
          )}
        </div>
      </Card>

      {pending ? (
        <Card title="Your decision" icon={<Scale />}>
          <form className="stack gap-4" onSubmit={resolve} noValidate>
            {formError && (
              <Alert tone="danger" title="Could not record the decision">
                {formError}
              </Alert>
            )}
            <fieldset className="stack gap-3" style={{ border: 0, padding: 0, margin: 0 }}>
              <legend className="field__label">Decision</legend>
              <label className="row gap-2">
                <input
                  type="radio"
                  name="decision"
                  value="accept"
                  checked={decision === "accept"}
                  disabled={submitting}
                  onChange={() => setDecision("accept")}
                />
                Accept the machine result ({formatPoints(machine.points)} /{" "}
                {formatPoints(machine.max_points)})
              </label>
              <label className="row gap-2">
                <input
                  type="radio"
                  name="decision"
                  value="correct"
                  checked={decision === "correct"}
                  disabled={submitting}
                  onChange={() => setDecision("correct")}
                />
                Correct the score
              </label>
            </fieldset>

            {decision === "correct" && (
              <Field
                label="Corrected score"
                htmlFor="review-score"
                required
                hint={`Between 0 and ${formatPoints(detail.criterion.max_points)}.`}
              >
                <input
                  id="review-score"
                  className="input"
                  inputMode="decimal"
                  value={score}
                  disabled={submitting}
                  onChange={(event) => setScore(event.target.value)}
                />
              </Field>
            )}

            <Field
              label="Feedback for the learner"
              htmlFor="review-feedback"
              hint="Optional. Stored on the result and shown with the attempt."
            >
              <textarea
                id="review-feedback"
                className="input"
                rows={3}
                value={feedback}
                disabled={submitting}
                onChange={(event) => setFeedback(event.target.value)}
              />
            </Field>

            <Field
              label="Reviewer reason"
              htmlFor="review-reason"
              hint="Optional. Internal rationale recorded in the review history."
            >
              <textarea
                id="review-reason"
                className="input"
                rows={3}
                value={reason}
                disabled={submitting}
                onChange={(event) => setReason(event.target.value)}
              />
            </Field>

            <div className="row gap-2 wrap">
              <Button
                type="submit"
                variant="primary"
                icon={<Send />}
                disabled={submitting}
                aria-busy={submitting}
              >
                {submitting
                  ? "Recording…"
                  : decision === "accept"
                    ? "Accept result"
                    : "Save correction"}
              </Button>
              <span className="text-xs text-muted">
                Single-shot: once recorded, the decision cannot be silently overwritten.
              </span>
            </div>
          </form>
        </Card>
      ) : (
        <Alert tone="success" title="This criterion has been reviewed">
          The machine result is preserved and the human decision is recorded below. A second
          decision returns a conflict rather than overwriting this one.
        </Alert>
      )}

      <Card title="Evidence" icon={<FileText />}>
        {detail.evidence.length === 0 ? (
          <EmptyState
            icon={<FileText />}
            title="No source evidence"
            description="No source passage is registered for this topic, so no evidence can be cited."
          />
        ) : (
          <ul className="stack gap-3">
            {detail.evidence.map((passage) => (
              <li key={passage.passage_id} className="region-ref">
                <span className="region-ref__page" aria-hidden="true">
                  <FileText style={{ width: 16, height: 16 }} />
                </span>
                <span className="grow">
                  <div className="row gap-2 wrap">
                    <strong>{passage.document_title ?? "Untitled source"}</strong>
                    {passage.locator && <Badge tone="neutral">{passage.locator}</Badge>}
                    {passage.license_status && (
                      <Badge tone="info">{passage.license_status}</Badge>
                    )}
                  </div>
                  <p style={{ margin: "var(--space-1) 0" }}>{passage.text}</p>
                  {passage.publisher && (
                    <div className="text-xs text-muted">{passage.publisher}</div>
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Review history" icon={<History />}>
        {detail.review_history.length === 0 ? (
          <EmptyState
            icon={<History />}
            title="No human decision yet"
            description="Accepting or correcting the machine result appends the first entry."
          />
        ) : (
          <ul className="stack gap-2">
            {detail.review_history.map((entry, index) => (
              <li className="region-ref" key={`${entry.created_at}-${index}`}>
                <span className="region-ref__page" aria-hidden="true">
                  {entry.decision === "accept" ? (
                    <CheckCircle2 style={{ width: 16, height: 16 }} />
                  ) : (
                    <AlertTriangle style={{ width: 16, height: 16 }} />
                  )}
                </span>
                <span className="grow">
                  <div className="row gap-2 wrap">
                    <Badge tone={decisionTone(entry.decision)}>{entry.decision}</Badge>
                    <span className="text-sm">
                      {formatPoints(entry.previous_points)} → {formatPoints(entry.points)} points
                    </span>
                    <span className="text-xs text-muted">{formatDate(entry.created_at)}</span>
                  </div>
                  <div className="text-xs text-muted">
                    Reviewer{" "}
                    {entry.reviewer_display_name ?? entry.reviewer_id?.slice(0, 8) ?? "unknown"}
                  </div>
                  {entry.feedback && (
                    <div className="text-sm">Feedback: {entry.feedback}</div>
                  )}
                  {entry.reason && <div className="text-sm">Reason: {entry.reason}</div>}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
