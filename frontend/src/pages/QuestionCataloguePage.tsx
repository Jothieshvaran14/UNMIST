/**
 * Question catalogue.
 *
 * `GET /v1/questions` returns only the questions the caller may browse, scoped
 * by the same visibility rule as a single-topic read. Each entry is a
 * `QuestionSummaryResponse`, which by contract never carries the answer key —
 * the UI states that rather than pretending the key does not exist.
 *
 * An optional `?topic_id=` filter narrows the list to one topic.
 */

import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  FileQuestion,
  RefreshCw,
} from "lucide-react";
import { useAsyncData } from "@/hooks/useAsyncData";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorState,
  LoadingRow,
} from "@/components/ui";
import * as api from "@/services/api";

const PAGE_SIZE = 20;

function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString();
}

export function QuestionCataloguePage() {
  const [searchParams] = useSearchParams();
  const topicId = searchParams.get("topic_id") ?? undefined;
  const [offset, setOffset] = useState(0);

  // A different topic filter is a different list; start from its first page.
  useEffect(() => {
    setOffset(0);
  }, [topicId]);

  const questions = useAsyncData(
    (signal) => api.listQuestions({ topic_id: topicId, limit: PAGE_SIZE, offset }, signal),
    [topicId, offset],
  );

  const total = questions.data?.total ?? 0;
  const shown = questions.data?.items.length ?? 0;
  const hasPrevious = offset > 0;
  const hasNext = offset + shown < total;

  return (
    <>
      <div className="page-head">
        <div className="page-head__title">
          <span className="page-head__eyebrow">Learning</span>
          <h1>Question catalogue</h1>
          <p className="page-head__desc">
            Questions you can open and answer. Each question states its rubric before you attempt
            it; grading is deterministic and criterion-level.
          </p>
        </div>
        <div className="page-head__actions">
          <Link to="/knowledge">
            <Button variant="ghost" icon={<ArrowLeft />}>
              Knowledge
            </Button>
          </Link>
          <Button
            variant="ghost"
            icon={<RefreshCw />}
            onClick={questions.reload}
            disabled={questions.refreshing}
          >
            Refresh
          </Button>
        </div>
      </div>

      <div className="stack gap-5">
        <Alert tone="info" title="What the catalogue does and does not show">
          Listings never include the reference answer or grading checks. Open a question to read
          its prompt, provenance and rubric; the answer key is shown only to the topic's authors.
        </Alert>

        {topicId && (
          <p className="text-sm text-muted">
            Filtered to topic <span className="mono">{topicId}</span>.{" "}
            <Link to="/questions">Clear filter</Link>
          </p>
        )}

        {questions.initialLoading ? (
          <div className="card card--pad">
            <LoadingRow label="Loading questions…" />
          </div>
        ) : questions.error ? (
          <div className="card card--pad">
            <ErrorState error={questions.error} onRetry={questions.reload} />
          </div>
        ) : shown === 0 ? (
          <div className="card card--pad">
            <EmptyState
              icon={<FileQuestion />}
              title="No questions available"
              description={
                topicId
                  ? "No question is visible for this topic. Questions are authored through the assessment API."
                  : "No question is visible to your account yet. Once one is authored in a topic you can read, it appears here."
              }
            />
          </div>
        ) : (
          <Card
            title={`Questions (${total})`}
            icon={<FileQuestion />}
            pad={false}
            action={<Badge tone="neutral">page {Math.floor(offset / PAGE_SIZE) + 1}</Badge>}
          >
            <ul>
              {questions.data!.items.map((question) => (
                <li key={question.id}>
                  <Link
                    className="doc-row"
                    to={`/questions/${encodeURIComponent(question.id)}`}
                    style={{ textDecoration: "none" }}
                  >
                    <span className="doc-row__icon" aria-hidden="true">
                      <FileQuestion />
                    </span>
                    <span className="doc-row__body">
                      <span className="doc-row__title">{question.prompt}</span>
                      <span className="doc-row__meta">
                        <span className="mono">{question.question_type}</span>
                        <span>v{question.version}</span>
                        <span>created {formatDate(question.created_at)}</span>
                      </span>
                    </span>
                    <ChevronRight
                      style={{ width: 16, height: 16, color: "var(--text-muted)" }}
                      aria-hidden="true"
                    />
                  </Link>
                </li>
              ))}
            </ul>
            <div className="row gap-2" style={{ padding: "var(--space-3) var(--space-4)" }}>
              <Button
                size="sm"
                variant="secondary"
                icon={<ChevronLeft />}
                onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                disabled={!hasPrevious || questions.refreshing}
              >
                Newer
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => setOffset(offset + PAGE_SIZE)}
                disabled={!hasNext || questions.refreshing}
              >
                Older <ChevronRight style={{ width: 14, height: 14 }} aria-hidden="true" />
              </Button>
              <span className="text-xs text-muted" style={{ marginLeft: "auto" }}>
                Showing {offset + 1}–{offset + shown} of {total}
              </span>
            </div>
          </Card>
        )}
      </div>
    </>
  );
}
