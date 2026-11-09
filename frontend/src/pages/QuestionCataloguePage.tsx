/**
 * Question catalogue.
 *
 * `GET /v1/questions` returns only the questions the caller may browse, scoped
 * by the same visibility rule as a single-topic read. Each entry is a
 * `QuestionSummaryResponse`, which by contract never carries the answer key —
 * the UI states that rather than pretending the key does not exist.
 *
 * Filters:
 *   - `?topic_id=` narrows the list to one topic;
 *   - `search` and `question_type` are server-side filters;
 *   - pagination uses the API's real `limit`/`offset`/`total`.
 */

import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  FileQuestion,
  Plus,
  RefreshCw,
  Search,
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

const QUESTION_TYPES = [
  "short_answer",
  "numeric",
  "code",
  "essay",
  "multiple_choice",
] as const;

function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString();
}

export function QuestionCataloguePage() {
  const [searchParams] = useSearchParams();
  const topicId = searchParams.get("topic_id") ?? undefined;

  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [questionType, setQuestionType] = useState("");
  const [offset, setOffset] = useState(0);

  // A different filter is a different list; start from its first page.
  useEffect(() => {
    setOffset(0);
  }, [topicId, search, questionType]);

  const questions = useAsyncData(
    (signal) =>
      api.listQuestions(
        {
          topic_id: topicId,
          search: search || undefined,
          question_type: questionType || undefined,
          limit: PAGE_SIZE,
          offset,
        },
        signal,
      ),
    [topicId, search, questionType, offset],
  );

  const total = questions.data?.total ?? 0;
  const shown = questions.data?.items.length ?? 0;
  const hasPrevious = offset > 0;
  const hasNext = offset + shown < total;
  const filtered = Boolean(topicId || search || questionType);

  function applySearch(event: FormEvent) {
    event.preventDefault();
    setSearch(searchInput.trim());
  }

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
          <Link to="/questions/new">
            <Button variant="primary" icon={<Plus />}>
              New question
            </Button>
          </Link>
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
          its prompt, provenance and rubric; the answer key is shown only to the topic&apos;s
          authors.
        </Alert>

        <Card title="Find a question" icon={<Search />}>
          <form className="row gap-2 wrap" onSubmit={applySearch} role="search">
            <div className="input-group" style={{ flex: 1, minWidth: 220 }}>
              <Search aria-hidden="true" />
              <input
                className="input"
                type="search"
                value={searchInput}
                onChange={(event) => setSearchInput(event.target.value)}
                placeholder="Search by prompt."
                aria-label="Search questions by prompt"
              />
            </div>
            <select
              className="input"
              value={questionType}
              onChange={(event) => setQuestionType(event.target.value)}
              aria-label="Filter by question type"
              style={{ maxWidth: 200 }}
            >
              <option value="">All types</option>
              {QUESTION_TYPES.map((type) => (
                <option key={type} value={type}>
                  {type.replace("_", " ")}
                </option>
              ))}
            </select>
            <Button type="submit" variant="secondary">
              Search
            </Button>
            {filtered && (
              <Button
                type="button"
                variant="ghost"
                onClick={() => {
                  setSearchInput("");
                  setSearch("");
                  setQuestionType("");
                }}
              >
                Clear filters
              </Button>
            )}
          </form>
          {topicId && (
            <p className="text-sm text-muted" style={{ marginBottom: 0 }}>
              Filtered to topic <span className="mono">{topicId}</span>.{" "}
              <Link to="/questions">Clear topic filter</Link>
            </p>
          )}
        </Card>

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
              title={filtered ? "No question matches those filters" : "No questions available"}
              description={
                filtered
                  ? "Clear the search and type filters to see the full catalogue."
                  : "No question is visible to your account yet. Create one in a topic you author, and it appears here."
              }
              action={
                filtered ? (
                  <Button
                    variant="secondary"
                    onClick={() => {
                      setSearchInput("");
                      setSearch("");
                      setQuestionType("");
                    }}
                  >
                    Clear filters
                  </Button>
                ) : (
                  <Link to="/questions/new">
                    <Button variant="primary" icon={<Plus />}>
                      New question
                    </Button>
                  </Link>
                )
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
                        <span>
                          {question.rubric_count > 0
                            ? `rubric v${question.latest_rubric_version}`
                            : "no rubric"}
                        </span>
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
