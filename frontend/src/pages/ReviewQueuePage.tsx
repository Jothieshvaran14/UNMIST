/**
 * Human grading review queue.
 *
 * `GET /v1/reviews` returns criteria the deterministic grader flagged for a
 * human decision, scoped to topics the caller may author. Automatically graded
 * criteria never appear here, and the queue is empty for learners by design.
 */

import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  ChevronLeft,
  ChevronRight,
  ClipboardCheck,
  RefreshCw,
  Search,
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
  LoadingRow,
  type BadgeTone,
} from "@/components/ui";
import * as api from "@/services/api";

const PAGE_SIZE = 20;

type StatusFilter = "pending" | "resolved" | "all";

const STATUS_FILTERS: Array<{ key: StatusFilter; label: string }> = [
  { key: "pending", label: "Pending" },
  { key: "resolved", label: "Resolved" },
  { key: "all", label: "All" },
];

function formatDate(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function priorityTone(priority: string): BadgeTone {
  if (priority === "overdue") return "danger";
  if (priority === "low_confidence") return "warning";
  return "neutral";
}

function statusTone(status: string): BadgeTone {
  if (status === "accepted") return "success";
  if (status === "corrected") return "info";
  if (status === "review") return "warning";
  return "neutral";
}

export function ReviewQueuePage() {
  const [status, setStatus] = useState<StatusFilter>("pending");
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);

  useEffect(() => {
    setOffset(0);
  }, [status, search]);

  const reviews = useAsyncData(
    (signal) =>
      api.listReviews(
        { status, search: search || undefined, limit: PAGE_SIZE, offset },
        signal,
      ),
    [status, search, offset],
  );

  const total = reviews.data?.total ?? 0;
  const shown = reviews.data?.items.length ?? 0;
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
          <span className="page-head__eyebrow">Learning · review</span>
          <h1>Human grading review</h1>
          <p className="page-head__desc">
            Criteria the deterministic grader flagged for human judgment. Accept the machine
            result or correct its score; the machine result is always preserved alongside your
            decision.
          </p>
        </div>
        <div className="page-head__actions">
          <Link to="/assessments">
            <Button variant="ghost" icon={<ClipboardCheck />}>
              Assessments
            </Button>
          </Link>
          <Button
            variant="ghost"
            icon={<RefreshCw />}
            onClick={reviews.reload}
            disabled={reviews.refreshing}
          >
            Refresh
          </Button>
        </div>
      </div>

      <div className="stack gap-5">
        <Alert tone="info" title="Reviewer scope">
          The queue contains only criteria from topics you may author. Learners have no authorable
          topic, so their queue is empty; review detail and resolution return 403 for an
          unauthorized reviewer.
        </Alert>

        <Card title="Filter the queue" icon={<Search />}>
          <div className="row gap-3 wrap">
            <span className="segmented" role="group" aria-label="Filter by review status">
              {STATUS_FILTERS.map((entry) => (
                <button
                  key={entry.key}
                  type="button"
                  className="segmented__btn"
                  aria-pressed={status === entry.key}
                  onClick={() => setStatus(entry.key)}
                >
                  {entry.label}
                </button>
              ))}
            </span>
            <form className="row gap-2 wrap" onSubmit={applySearch} role="search" style={{ flex: 1 }}>
              <div className="input-group" style={{ flex: 1, minWidth: 220 }}>
                <Search aria-hidden="true" />
                <input
                  className="input"
                  type="search"
                  value={searchInput}
                  onChange={(event) => setSearchInput(event.target.value)}
                  placeholder="Search prompt, criterion or learner."
                  aria-label="Search review queue"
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
          </div>
        </Card>

        {reviews.initialLoading ? (
          <div className="card card--pad">
            <LoadingRow label="Loading review queue…" />
          </div>
        ) : reviews.error ? (
          <div className="card card--pad">
            <ErrorState error={reviews.error} onRetry={reviews.reload} />
          </div>
        ) : shown === 0 ? (
          <div className="card card--pad">
            <EmptyState
              icon={<ShieldCheck />}
              title={
                status === "pending"
                  ? "Nothing is waiting for review"
                  : status === "resolved"
                    ? "No resolved reviews yet"
                    : "No reviews in scope"
              }
              description={
                status === "pending"
                  ? "Criteria that need human judgment appear here after a learner submits an attempt. Automatically graded criteria never do."
                  : "Once a reviewer accepts or corrects a machine result, the decision and its audit history appear here."
              }
            />
          </div>
        ) : (
          <Card
            title={`Review items (${total})`}
            icon={<ClipboardCheck />}
            pad={false}
            action={<Badge tone="neutral">page {Math.floor(offset / PAGE_SIZE) + 1}</Badge>}
          >
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Question</th>
                    <th scope="col">Criterion</th>
                    <th scope="col">Learner</th>
                    <th scope="col">Machine</th>
                    <th scope="col">Confidence</th>
                    <th scope="col">Status</th>
                    <th scope="col">Submitted</th>
                    <th scope="col">
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {reviews.data!.items.map((item) => (
                    <tr key={item.id}>
                      <td>
                        <Link
                          to={`/assessments/review/${encodeURIComponent(item.id)}`}
                          className="doc-row__title"
                        >
                          {item.question_prompt}
                        </Link>
                        <div className="row gap-1" style={{ marginTop: 4 }}>
                          <Badge tone={priorityTone(item.priority)}>{item.priority}</Badge>
                        </div>
                      </td>
                      <td>
                        <div>{item.criterion_description}</div>
                        <div className="text-xs text-muted mono">{item.criterion_id}</div>
                      </td>
                      <td>{item.learner_display_name ?? item.learner_id.slice(0, 8)}</td>
                      <td>
                        {item.machine_points} / {item.criterion_max_points}
                      </td>
                      <td>{item.confidence.toFixed(2)}</td>
                      <td>
                        <Badge tone={statusTone(item.review_status)}>{item.review_status}</Badge>
                      </td>
                      <td className="text-sm">{formatDate(item.submitted_at)}</td>
                      <td style={{ textAlign: "right" }}>
                        <Link to={`/assessments/review/${encodeURIComponent(item.id)}`}>
                          <Button size="sm" variant="secondary">
                            {item.review_status === "review" ? "Review" : "Open"}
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
                disabled={!hasPrevious || reviews.refreshing}
              >
                Previous
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => setOffset(offset + PAGE_SIZE)}
                disabled={!hasNext || reviews.refreshing}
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
