/**
 * Overview — learning and knowledge intelligence.
 *
 * Every value on this page comes from `GET /v1/overview`, which aggregates rows
 * the caller may read. There is no simulated trend: the activity card lists
 * persisted events only. Mastery is labelled provisional and uncalibrated, and
 * an account with no evidence gets an explicit empty state instead of a
 * placeholder chart.
 */

import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  BrainCircuit,
  CalendarClock,
  CheckCircle2,
  FileStack,
  FileUp,
  Layers,
  PenLine,
  RefreshCw,
  ScanText,
  TriangleAlert,
  Upload,
} from "lucide-react";
import { useAuth } from "@/auth/AuthContext";
import { useAsyncData } from "@/hooks/useAsyncData";
import {
  Alert,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorState,
  SkeletonRows,
  Stat,
  type BadgeTone,
} from "@/components/ui";
import { humanizeState } from "@/components/graphPresentation";
import * as api from "@/services/api";
import type {
  ActivityItem,
  MasteryDistributionBucket,
  OverviewMetrics,
  TopicMasterySummary,
} from "@/types/api";

function formatDateTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function stateTone(state: string): BadgeTone {
  switch (state) {
    case "demonstrated":
    case "retained":
      return "success";
    case "learning":
      return "info";
    case "failing":
    case "at_risk":
      return "danger";
    case "requires_reassessment":
    case "insufficient_evidence":
      return "warning";
    default:
      return "neutral";
  }
}

function stateColor(state: string): string {
  switch (state) {
    case "demonstrated":
    case "retained":
      return "var(--success)";
    case "learning":
      return "var(--info)";
    case "failing":
    case "at_risk":
      return "var(--danger)";
    case "requires_reassessment":
    case "insufficient_evidence":
      return "var(--warning)";
    default:
      return "var(--text-muted)";
  }
}

function MasteryBars({ distribution }: { distribution: MasteryDistributionBucket[] }) {
  const total = distribution.reduce((sum, bucket) => sum + bucket.count, 0);
  return (
    <div
      className="bar-chart"
      role="list"
      aria-label="Provisional mastery distribution"
    >
      {distribution.map((bucket) => {
        const percent = total > 0 ? (bucket.count / total) * 100 : 0;
        return (
          <div className="bar-chart__row" role="listitem" key={bucket.state}>
            <span className="bar-chart__label">
              <Badge tone={stateTone(bucket.state)}>
                {humanizeState(bucket.state)}
              </Badge>
            </span>
            <span className="bar-chart__track">
              <span
                className="bar-chart__fill"
                style={{ width: `${percent}%`, background: stateColor(bucket.state) }}
                role="img"
                aria-label={`${bucket.count} of ${total} estimates are ${humanizeState(
                  bucket.state,
                )}`}
                title={`${bucket.count} of ${total} estimates`}
              />
            </span>
            <span className="bar-chart__value">
              {bucket.count}
              <span className="text-xs text-muted"> ({Math.round(percent)}%)</span>
            </span>
          </div>
        );
      })}
    </div>
  );
}

function TopicBars({
  topics,
  tone,
}: {
  topics: TopicMasterySummary[];
  tone: "success" | "danger";
}) {
  return (
    <ul className="topic-bars">
      {topics.map((topic) => {
        const percent = Math.round(topic.mean_mastery_probability * 100);
        return (
          <li key={topic.topic_id}>
            <div className="topic-bars__head">
              <Link to={`/knowledge/${encodeURIComponent(topic.topic_id)}`}>
                {topic.topic_name}
              </Link>
              <span className="text-xs text-muted">
                {percent}% mean · {topic.assessed_concepts} assessed concept
                {topic.assessed_concepts === 1 ? "" : "s"}
              </span>
            </div>
            <span className="bar-chart__track">
              <span
                className="bar-chart__fill"
                style={{
                  width: `${percent}%`,
                  background: tone === "success" ? "var(--success)" : "var(--danger)",
                }}
                role="img"
                aria-label={`${topic.topic_name}: ${percent}% mean provisional mastery`}
                title={`Range ${Math.round(topic.min_mastery_probability * 100)}–${Math.round(
                  topic.max_mastery_probability * 100,
                )}%`}
              />
            </span>
          </li>
        );
      })}
    </ul>
  );
}

const ACTIVITY_ICON: Record<string, ReactNode> = {
  assessment: <BrainCircuit />,
  review: <CalendarClock />,
  document: <FileStack />,
};

function ActivityRow({ item }: { item: ActivityItem }) {
  const body = (
    <>
      <span className="activity-row__icon" aria-hidden="true">
        {ACTIVITY_ICON[item.kind] ?? <FileStack />}
      </span>
      <span className="grow">
        <span className="activity-row__title">{item.title}</span>
        <span className="activity-row__meta">
          {item.detail ? `${item.detail} · ` : ""}
          {formatDateTime(item.occurred_at)}
        </span>
      </span>
    </>
  );
  return (
    <li className="activity-row">
      {item.href ? (
        <Link to={item.href} className="activity-row__link">
          {body}
        </Link>
      ) : (
        <span className="activity-row__link">{body}</span>
      )}
    </li>
  );
}

export function OverviewPage() {
  const { user } = useAuth();
  const overview = useAsyncData((signal) => api.getOverview(signal), []);

  const metrics: OverviewMetrics | null = overview.data?.metrics ?? null;
  const mastery = overview.data?.mastery ?? null;
  const activity = overview.data?.recent_activity ?? [];

  const actions = (() => {
    if (!metrics) return [];
    const list: Array<{
      key: string;
      icon: ReactNode;
      title: string;
      detail: string;
      to: string;
      cta: string;
      tone?: "primary" | "secondary";
    }> = [];

    if (metrics.documents_total === 0) {
      list.push({
        key: "upload",
        icon: <Upload />,
        title: "Upload your first document",
        detail:
          "Files are stored privately. Recognition and segmentation produce observed structure, not verified truth.",
        to: "/documents?upload=1",
        cta: "Upload",
        tone: "primary",
      });
    }
    if (metrics.documents_needing_review > 0) {
      list.push({
        key: "review",
        icon: <PenLine />,
        title: `${metrics.documents_needing_review} document${
          metrics.documents_needing_review === 1 ? "" : "s"
        } waiting for human review`,
        detail: "Recognition finished but flagged output a person should confirm or correct.",
        to: "/documents?filter=review",
        cta: "Open the queue",
        tone: "primary",
      });
    }
    if (metrics.documents_processing > 0) {
      list.push({
        key: "processing",
        icon: <RefreshCw />,
        title: `${metrics.documents_processing} document${
          metrics.documents_processing === 1 ? " is" : "s are"
        } processing`,
        detail: "Queued and active stages update themselves on the document page.",
        to: "/documents?filter=active",
        cta: "Watch progress",
      });
    }
    if (metrics.retention_due > 0) {
      list.push({
        key: "reviews",
        icon: <CalendarClock />,
        title: `${metrics.retention_due} retention review${
          metrics.retention_due === 1 ? "" : "s"
        } due`,
        detail: "Scheduled by the spaced-repetition service from your recorded study history.",
        to: "/retention",
        cta: "Open retention",
        tone: "primary",
      });
    }
    if (metrics.topics_needing_attention > 0) {
      list.push({
        key: "attention",
        icon: <TriangleAlert />,
        title: `${metrics.topics_needing_attention} topic${
          metrics.topics_needing_attention === 1 ? "" : "s"
        } with provisional mastery below 60%`,
        detail:
          "These are BKT study signals, not grades. Open the graph to inspect the concepts and their evidence.",
        to: "/knowledge",
        cta: "Explore graph",
      });
    }
    if (metrics.documents_total > 0 && metrics.documents_processed === 0) {
      list.push({
        key: "process",
        icon: <ScanText />,
        title: "No document has finished processing yet",
        detail: "Open the library to start or retry recognition and segmentation.",
        to: "/documents",
        cta: "Open documents",
      });
    }
    if (metrics.questions_total > 0 && metrics.assessments_completed === 0) {
      list.push({
        key: "assess",
        icon: <BrainCircuit />,
        title: "Questions are available but no assessment is completed",
        detail: "Browse the question catalogue and submit an attempt to build evidence.",
        to: "/questions",
        cta: "Browse questions",
      });
    }
    return list;
  })();

  return (
    <>
      <div className="page-head">
        <div className="page-head__title">
          <span className="page-head__eyebrow">Workspace</span>
          <h1>
            {user?.display_name
              ? `Welcome back, ${user.display_name.split(" ")[0]}`
              : "Welcome to Unmist"}
          </h1>
          <p className="page-head__desc">
            A real-data view of your documents, knowledge, assessment evidence and
            retention work. Mastery is shown as a provisional estimate, never as a
            validated competence score.
          </p>
        </div>
        <div className="page-head__actions">
          <Link to="/documents?upload=1">
            <Button variant="primary" size="lg" icon={<Upload />}>
              Upload document
            </Button>
          </Link>
          <Link to="/knowledge">
            <Button variant="secondary" size="lg" icon={<BrainCircuit />}>
              Explore knowledge
            </Button>
          </Link>
        </div>
      </div>

      {overview.initialLoading ? (
        <div className="card card--pad">
          <SkeletonRows rows={6} />
        </div>
      ) : overview.error ? (
        <div className="card card--pad">
          <ErrorState error={overview.error} onRetry={overview.reload} />
        </div>
      ) : metrics ? (
        <>
          <div className="grid grid--3" style={{ marginBottom: "var(--space-6)" }}>
            <Stat
              label="Documents"
              icon={<FileStack />}
              value={metrics.documents_total}
              note="Owned by you in this scope"
            />
            <Stat
              label="Processed"
              icon={<CheckCircle2 />}
              value={metrics.documents_processed}
              note="Reached the completed state"
            />
            <Stat
              label="In processing"
              icon={<RefreshCw />}
              value={metrics.documents_processing}
              note="Queued, preprocessing or recognizing"
            />
            <Stat
              label="Awaiting review"
              icon={<PenLine />}
              value={metrics.documents_needing_review}
              note="Flagged for human confirmation"
            />
            <Stat
              label="Knowledge topics"
              icon={<Layers />}
              value={metrics.topics_total}
              note="Topics you may read"
            />
            <Stat
              label="Questions"
              icon={<BrainCircuit />}
              value={metrics.questions_total}
              note="Catalogue entries in visible topics"
            />
            <Stat
              label="Assessments completed"
              icon={<CheckCircle2 />}
              value={metrics.assessments_completed}
              note="Graded attempts in your history"
            />
            <Stat
              label="Retention due"
              icon={<CalendarClock />}
              value={metrics.retention_due}
              note="Scheduled reviews due now"
            />
            <Stat
              label="Topics needing attention"
              icon={<TriangleAlert />}
              value={metrics.topics_needing_attention}
              note="Mean provisional mastery below 60%"
            />
          </div>

          <div className="grid grid--2" style={{ gridTemplateColumns: "1.4fr 1fr" }}>
            <div className="stack gap-5">
              <Card
                title="Mastery distribution"
                icon={<BrainCircuit />}
                action={
                  mastery && mastery.assessed_concepts > 0 ? (
                    <Badge tone="warning">Provisional · uncalibrated</Badge>
                  ) : undefined
                }
              >
                {!mastery || mastery.distribution.length === 0 ? (
                  <EmptyState
                    icon={<BrainCircuit />}
                    title="No mastery estimates yet"
                    description="Estimates appear after graded assessment evidence is recorded. Nothing is inferred from an empty account."
                    action={
                      <Link to="/questions">
                        <Button variant="secondary" icon={<BrainCircuit />}>
                          Browse questions
                        </Button>
                      </Link>
                    }
                  />
                ) : (
                  <div className="stack gap-4">
                    <MasteryBars distribution={mastery.distribution} />
                    <p className="text-xs text-muted" style={{ margin: 0 }}>
                      {mastery.assessed_concepts} assessed concept
                      {mastery.assessed_concepts === 1 ? "" : "s"} ·{" "}
                      {mastery.total_evidence} evidence point
                      {mastery.total_evidence === 1 ? "" : "s"}
                      {mastery.model_version
                        ? ` · model ${mastery.model_version}`
                        : ""}
                    </p>
                    <Alert tone="warning" title="What this chart is not">
                      {mastery.note}
                    </Alert>
                  </div>
                )}
              </Card>

              <Card title="Recent activity" icon={<CalendarClock />}>
                {activity.length === 0 ? (
                  <EmptyState
                    icon={<CalendarClock />}
                    title="No recorded activity yet"
                    description="Assessments, retention reviews and document uploads appear here once the server has persisted them. No trend is simulated."
                  />
                ) : (
                  <ul className="activity-list">
                    {activity.map((item) => (
                      <ActivityRow item={item} key={`${item.kind}-${item.id}`} />
                    ))}
                  </ul>
                )}
              </Card>
            </div>

            <div className="stack gap-5">
              <Card
                title="Next actions"
                icon={<CheckCircle2 />}
                footer={
                  <span className="text-xs text-muted">
                    Derived only from the metrics above. No prediction or
                    recommendation beyond recorded state.
                  </span>
                }
              >
                {actions.length === 0 ? (
                  <div className="stack gap-3 text-sm">
                    <p>
                      <strong>Nothing is waiting on you.</strong> No document,
                      assessment or retention item needs action in this scope.
                    </p>
                    <Link to="/knowledge">
                      <Button variant="secondary" size="sm" icon={<BrainCircuit />}>
                        Explore the knowledge graph
                      </Button>
                    </Link>
                  </div>
                ) : (
                  <ol className="stack gap-4">
                    {actions.map((action, index) => (
                      <li
                        key={action.key}
                        className="row gap-3"
                        style={{ alignItems: "flex-start" }}
                      >
                        <span className="flow__num" style={{ marginBottom: 0, flex: "none" }}>
                          {index + 1}
                        </span>
                        <div style={{ minWidth: 0, flexGrow: 1 }}>
                          <div className="flow__title">{action.title}</div>
                          <div className="flow__desc">{action.detail}</div>
                        </div>
                        <Link to={action.to} style={{ flex: "none" }}>
                          <Button
                            size="sm"
                            variant={action.tone === "primary" ? "primary" : "secondary"}
                          >
                            {action.cta}
                          </Button>
                        </Link>
                      </li>
                    ))}
                  </ol>
                )}
              </Card>

              <Card title="Strong topics" icon={<CheckCircle2 />}>
                {!mastery || mastery.strong_topics.length === 0 ? (
                  <p className="text-sm text-muted" style={{ margin: 0 }}>
                    No topic has a mean provisional mastery at or above 85% yet.
                  </p>
                ) : (
                  <TopicBars topics={mastery.strong_topics} tone="success" />
                )}
              </Card>

              <Card title="Topics needing attention" icon={<TriangleAlert />}>
                {!mastery || mastery.attention_topics.length === 0 ? (
                  <p className="text-sm text-muted" style={{ margin: 0 }}>
                    No assessed topic has a mean provisional mastery below 60%.
                  </p>
                ) : (
                  <TopicBars topics={mastery.attention_topics} tone="danger" />
                )}
              </Card>
            </div>
          </div>
        </>
      ) : (
        <div className="card card--pad">
          <EmptyState
            icon={<FileUp />}
            title="No overview data"
            description="The server returned no aggregate data for this account."
            action={
              <Link to="/documents?upload=1">
                <Button variant="primary" icon={<Upload />}>
                  Upload a document
                </Button>
              </Link>
            }
          />
        </div>
      )}
    </>
  );
}
