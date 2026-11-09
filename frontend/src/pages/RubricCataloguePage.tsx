/**
 * Rubric catalogue.
 *
 * `GET /v1/rubrics` returns the current (latest-version) rubric for questions
 * in topics the caller may author. A learner sees an empty catalogue rather
 * than grading material — this page states that rather than implying no
 * rubrics exist anywhere.
 */

import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ChevronLeft,
  ChevronRight,
  FileQuestion,
  ListChecks,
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

function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString();
}

export function RubricCataloguePage() {
  const [searchParams] = useSearchParams();
  const questionId = searchParams.get("question_id") ?? undefined;

  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    setOffset(0);
  }, [search, questionId]);

  const rubrics = useAsyncData(
    (signal) =>
      api.listRubricCatalogue(
        { search: search || undefined, question_id: questionId, limit: PAGE_SIZE, offset },
        signal,
      ),
    [search, questionId, offset],
  );

  const total = rubrics.data?.total ?? 0;
  const shown = rubrics.data?.items.length ?? 0;
  const hasPrevious = offset > 0;
  const hasNext = offset + shown < total;

  function applySearch(event: FormEvent) {
    event.preventDefault();
    setSearch(searchInput.trim());
  }

  return (
    <>
      <div className="page-head">
        <div className="page-head__title">
          <span className="page-head__eyebrow">Learning · authoring</span>
          <h1>Rubric catalogue</h1>
          <p className="page-head__desc">
            Current rubric versions for questions you can author. Editing a rubric creates a new
            immutable version; historical attempts keep the version they were graded with.
          </p>
        </div>
        <div className="page-head__actions">
          <Link to="/questions">
            <Button variant="ghost" icon={<FileQuestion />}>
              Questions
            </Button>
          </Link>
          <Button
            variant="ghost"
            icon={<RefreshCw />}
            onClick={rubrics.reload}
            disabled={rubrics.refreshing}
          >
            Refresh
          </Button>
        </div>
      </div>

      <div className="stack gap-5">
        <Alert tone="info" title="Authoring scope">
          This catalogue is scoped to topics you may author: your own personal topics and
          organization topics where you hold the faculty role or higher. A learner sees an empty
          list by design.
        </Alert>

        <Card title="Find a rubric" icon={<Search />}>
          <form className="row gap-2 wrap" onSubmit={applySearch} role="search">
            <div className="input-group" style={{ flex: 1, minWidth: 220 }}>
              <Search aria-hidden="true" />
              <input
                className="input"
                type="search"
                value={searchInput}
                onChange={(event) => setSearchInput(event.target.value)}
                placeholder="Search by question prompt."
                aria-label="Search rubrics by question prompt"
              />
            </div>
            <Button type="submit" variant="secondary">
              Search
            </Button>
            {search && (
              <Button
                type="button"
                variant="ghost"
                onClick={() => {
                  setSearchInput("");
                  setSearch("");
                }}
              >
                Clear
              </Button>
            )}
          </form>
          {questionId && (
            <p className="text-sm text-muted" style={{ marginBottom: 0 }}>
              Filtered to question <span className="mono">{questionId}</span>.{" "}
              <Link to="/rubrics">Clear filter</Link>
            </p>
          )}
        </Card>

        {rubrics.initialLoading ? (
          <div className="card card--pad">
            <LoadingRow label="Loading rubrics…" />
          </div>
        ) : rubrics.error ? (
          <div className="card card--pad">
            <ErrorState error={rubrics.error} onRetry={rubrics.reload} />
          </div>
        ) : shown === 0 ? (
          <div className="card card--pad">
            <EmptyState
              icon={<ListChecks />}
              title={search ? "No rubric matches that search" : "No authorable rubrics"}
              description={
                search
                  ? "Clear the search to see the full authoring catalogue."
                  : "Open a question you author and create a rubric. A question without a rubric cannot be graded."
              }
              action={
                <Link to="/questions">
                  <Button variant="primary">Browse questions</Button>
                </Link>
              }
            />
          </div>
        ) : (
          <Card
            title={`Rubrics (${total})`}
            icon={<ListChecks />}
            pad={false}
            action={<Badge tone="neutral">page {Math.floor(offset / PAGE_SIZE) + 1}</Badge>}
          >
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Question</th>
                    <th scope="col">Version</th>
                    <th scope="col">Criteria</th>
                    <th scope="col">Points</th>
                    <th scope="col">Updated</th>
                    <th scope="col">
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {rubrics.data!.items.map((rubric) => (
                    <tr key={rubric.id}>
                      <td>
                        <Link
                          to={`/questions/${encodeURIComponent(rubric.question_id)}`}
                          className="doc-row__title"
                        >
                          {rubric.question_prompt}
                        </Link>
                        <div className="text-xs text-muted mono">{rubric.topic_id}</div>
                      </td>
                      <td>
                        <Badge tone="neutral">v{rubric.version}</Badge>
                      </td>
                      <td>{rubric.criterion_count}</td>
                      <td>{rubric.total_points}</td>
                      <td className="text-sm">{formatDate(rubric.updated_at)}</td>
                      <td style={{ textAlign: "right" }}>
                        <Link
                          to={`/questions/${encodeURIComponent(
                            rubric.question_id,
                          )}/rubrics/${encodeURIComponent(rubric.id)}/edit`}
                        >
                          <Button size="sm" variant="secondary">
                            Edit
                          </Button>
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="row gap-2" style={{ padding: "var(--space-3) var(--space-4)" }}>
              <Button
                size="sm"
                variant="secondary"
                icon={<ChevronLeft />}
                onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                disabled={!hasPrevious || rubrics.refreshing}
              >
                Previous
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => setOffset(offset + PAGE_SIZE)}
                disabled={!hasNext || rubrics.refreshing}
              >
                Next <ChevronRight style={{ width: 14, height: 14 }} aria-hidden="true" />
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
