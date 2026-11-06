/**
 * Topic detail: sources, evidence passages, and the topic's question set.
 *
 * Everything shown here is returned by a real endpoint:
 *   - `GET /v1/topics/{id}`             topic metadata
 *   - `GET /v1/topics/{id}/sources`     recorded source provenance
 *   - `GET /v1/topics/{id}/passages`    stored evidence passages
 *   - `GET /v1/questions?topic_id=…`    the visible question catalogue
 *
 * Provenance is displayed exactly as recorded at ingestion. Nothing is
 * inferred, enriched, or generated client-side, and an empty catalogue is
 * reported as empty rather than filled with placeholder evidence.
 */

import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ArrowLeft,
  BookOpen,
  FileQuestion,
  FileText,
  Quote,
  RefreshCw,
  Share2,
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
import type { Passage, SourceSummary } from "@/types/api";

const PAGE_SIZE = 20;

function licenseTone(status: string): BadgeTone {
  switch (status) {
    case "permitted":
      return "success";
    case "permitted_with_conditions":
      return "info";
    case "unknown":
      return "warning";
    default:
      return "danger";
  }
}

function verificationTone(status: string): BadgeTone {
  return status === "verified" ? "success" : status === "failed" ? "danger" : "neutral";
}

function formatDate(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function SourceRow({ source }: { source: SourceSummary }) {
  return (
    <li className="region-ref">
      <span className="region-ref__page" aria-hidden="true">
        <ShieldCheck style={{ width: 16, height: 16 }} />
      </span>
      <span className="grow">
        <div className="row gap-2 wrap">
          <strong>{source.title || source.canonical_url || "Untitled source"}</strong>
          <Badge tone={licenseTone(source.license_status)}>{source.license_status}</Badge>
          <Badge tone={verificationTone(source.verification_status)}>
            {source.verification_status}
          </Badge>
        </div>
        <div className="text-xs text-muted">
          {source.publisher || "Publisher not recorded"} · {source.source_type} ·{" "}
          {source.document_count} document{source.document_count === 1 ? "" : "s"} ·{" "}
          {source.passage_count} passage{source.passage_count === 1 ? "" : "s"}
        </div>
        {source.license_detail && (
          <div className="text-xs text-muted">Licence: {source.license_detail}</div>
        )}
        <div className="text-xs text-muted">Retrieved: {formatDate(source.retrieved_at)}</div>
        {source.canonical_url && (
          <a
            className="text-xs"
            href={source.canonical_url}
            target="_blank"
            rel="noreferrer noopener"
          >
            {source.canonical_url}
          </a>
        )}
      </span>
    </li>
  );
}

function PassageRow({ passage }: { passage: Passage }) {
  return (
    <li className="region-ref">
      <span className="region-ref__page mono">{passage.locator || "—"}</span>
      <span className="grow">
        <blockquote className="region-ref__text" style={{ margin: 0 }}>
          {passage.text}
        </blockquote>
        <div className="text-xs text-muted">
          {passage.document_title || "Untitled document"}
          {passage.publisher ? ` · ${passage.publisher}` : ""} · {passage.license_status}
        </div>
      </span>
    </li>
  );
}

export function TopicDetailPage() {
  const { topicId = "" } = useParams();
  const [passageLimit, setPassageLimit] = useState(PAGE_SIZE);

  const topic = useAsyncData((signal) => api.getTopic(topicId, signal), [topicId]);
  const sources = useAsyncData((signal) => api.listTopicSources(topicId, signal), [topicId]);
  const passages = useAsyncData(
    (signal) => api.listTopicPassages(topicId, { limit: passageLimit }, signal),
    [topicId, passageLimit],
  );
  const questions = useAsyncData(
    (signal) => api.listQuestions({ topic_id: topicId, limit: 50 }, signal),
    [topicId],
  );

  const backLink = (
    <Link to="/knowledge">
      <Button variant="ghost" icon={<ArrowLeft />}>
        Knowledge
      </Button>
    </Link>
  );

  if (topic.initialLoading) {
    return (
      <div className="card card--pad">
        <LoadingRow label="Loading topic…" />
      </div>
    );
  }

  if (topic.error) {
    return (
      <div className="card card--pad">
        <ErrorState error={topic.error} onRetry={topic.reload} />
        <div style={{ marginTop: "var(--space-4)" }}>{backLink}</div>
      </div>
    );
  }

  if (!topic.data) {
    return (
      <div className="card card--pad">
        <EmptyState
          icon={<Share2 />}
          title="Topic not found"
          description="This topic either does not exist or is not visible to your account."
          action={backLink}
        />
      </div>
    );
  }

  return (
    <>
      <div className="page-head">
        <div className="page-head__title">
          <span className="page-head__eyebrow">Knowledge · topic</span>
          <h1>{topic.data.name}</h1>
          <p className="page-head__desc">
            {topic.data.description || "No description was recorded for this topic."}
          </p>
        </div>
        <div className="page-head__actions">
          {backLink}
          <Button
            variant="ghost"
            icon={<RefreshCw />}
            onClick={() => {
              topic.reload();
              sources.reload();
              passages.reload();
              questions.reload();
            }}
            disabled={topic.refreshing || sources.refreshing || passages.refreshing}
          >
            Refresh
          </Button>
          <Link to={`/questions?topic_id=${encodeURIComponent(topic.data.id)}`}>
            <Button variant="primary" icon={<FileQuestion />}>
              Browse questions
            </Button>
          </Link>
        </div>
      </div>

      <div className="stack gap-5">
        <Card title="Topic" icon={<Share2 />}>
          <dl className="dl">
            <dt>Slug</dt>
            <dd className="mono">{topic.data.slug}</dd>
            <dt>Topic id</dt>
            <dd className="mono">{topic.data.id}</dd>
            <dt>Scope</dt>
            <dd>{topic.data.org_id ? "Organization" : "Personal"}</dd>
            <dt>Visibility</dt>
            <dd>{topic.data.is_public ? "Public" : "Private"}</dd>
            <dt>Created</dt>
            <dd>{formatDate(topic.data.created_at)}</dd>
          </dl>
        </Card>

        <Card
          title={sources.initialLoading ? "Sources" : `Sources (${sources.data?.length ?? 0})`}
          icon={<BookOpen />}
          action={
            <Button
              size="sm"
              variant="ghost"
              icon={<RefreshCw />}
              onClick={sources.reload}
              disabled={sources.refreshing}
            >
              Refresh
            </Button>
          }
        >
          <div className="stack gap-4">
            <Alert tone="info" title="Provenance is recorded, not inferred">
              These rows are the provenance captured when each source was ingested: licence
              status, publisher, origin and retrieval time. A source with no passages has
              contributed no evidence yet.
            </Alert>
            {sources.initialLoading ? (
              <LoadingRow label="Loading sources…" />
            ) : sources.error ? (
              <ErrorState error={sources.error} onRetry={sources.reload} compact />
            ) : (sources.data?.length ?? 0) === 0 ? (
              <EmptyState
                icon={<BookOpen />}
                title="No sources recorded"
                description="No source has been ingested for this topic. Evidence cannot be shown until one is."
              />
            ) : (
              <ul className="stack gap-2">
                {sources.data!.map((source) => (
                  <SourceRow key={source.id} source={source} />
                ))}
              </ul>
            )}
          </div>
        </Card>

        <Card title="Source evidence" icon={<Quote />}>
          <div className="stack gap-4">
            {passages.initialLoading ? (
              <LoadingRow label="Loading passages…" />
            ) : passages.error ? (
              <ErrorState error={passages.error} onRetry={passages.reload} compact />
            ) : (passages.data?.items.length ?? 0) === 0 ? (
              <EmptyState
                icon={<Quote />}
                title="No passages recorded"
                description="No stored passage belongs to this topic yet. Nothing is synthesized to fill the gap."
              />
            ) : (
              <>
                <ul className="stack gap-2">
                  {passages.data!.items.map((passage) => (
                    <PassageRow key={passage.id} passage={passage} />
                  ))}
                </ul>
                {passages.data!.total > passages.data!.items.length && (
                  <Button
                    variant="secondary"
                    loading={passages.refreshing}
                    onClick={() => setPassageLimit((limit) => limit + PAGE_SIZE)}
                  >
                    Load more passages
                  </Button>
                )}
                <p className="text-xs text-muted">
                  Showing {passages.data!.items.length} of {passages.data!.total} stored passages.
                </p>
              </>
            )}
          </div>
        </Card>

        <Card
          title={questions.initialLoading ? "Questions" : `Questions (${questions.data?.total ?? 0})`}
          icon={<FileQuestion />}
        >
          {questions.initialLoading ? (
            <LoadingRow label="Loading questions…" />
          ) : questions.error ? (
            <ErrorState error={questions.error} onRetry={questions.reload} compact />
          ) : (questions.data?.items.length ?? 0) === 0 ? (
            <EmptyState
              icon={<FileQuestion />}
              title="No questions for this topic"
              description="Questions are authored through the assessment API. None is visible for this topic yet."
            />
          ) : (
            <ul className="stack gap-2">
              {questions.data!.items.map((question) => (
                <li key={question.id}>
                  <Link
                    className="doc-row"
                    to={`/questions/${encodeURIComponent(question.id)}`}
                    style={{ textDecoration: "none" }}
                  >
                    <span className="doc-row__icon" aria-hidden="true">
                      <FileText />
                    </span>
                    <span className="doc-row__body">
                      <span className="doc-row__title">{question.prompt}</span>
                      <span className="doc-row__meta">
                        <span className="mono">{question.question_type}</span>
                        <span>v{question.version}</span>
                      </span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  );
}
