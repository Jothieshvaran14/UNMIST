/**
 * Knowledge Graph workspace.
 *
 * Data boundary:
 *   - `GET /v1/graph` returns stored `Concept` nodes and stored
 *     `ConceptRelationship` edges, scoped to topics the caller may read.
 *   - Edges carry the recorded `status`, `confidence` and evidence kinds.
 *     `verified` means a human confirmed the edge; every other status is not a
 *     fact and is labelled as such.
 *   - Mastery is the caller's own provisional BKT estimate.
 *
 * Filtering by topic is server-side so a large workspace is narrowed before it
 * is sent. Search, relationship type, review status and mastery filters operate
 * on the bounded response. No node, edge, confidence or mastery value is
 * invented client-side.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  BrainCircuit,
  ChevronRight,
  FileStack,
  Focus,
  Info,
  Maximize2,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Share2,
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
  Modal,
  toUserMessage,
  type BadgeTone,
} from "@/components/ui";
import {
  EDGE_COLORS,
  humanizeRelationship,
  humanizeState,
} from "@/components/graphPresentation";
import {
  KnowledgeGraphCanvas,
  type KnowledgeGraphCanvasHandle,
} from "@/components/KnowledgeGraphCanvas";
import * as api from "@/services/api";
import type { GraphEdge, GraphNode, Topic } from "@/types/api";

const GRAPH_LIMIT = 1000;

function masteryTone(probability: number | null): BadgeTone {
  if (probability == null) return "neutral";
  if (probability >= 0.85) return "success";
  if (probability >= 0.6) return "info";
  return "warning";
}

function verificationTone(status: string): BadgeTone {
  if (status === "verified") return "success";
  if (status === "contradicted" || status === "unsupported") return "danger";
  if (status === "pending") return "info";
  return "warning";
}

function relationshipStatusTone(status: string): BadgeTone {
  if (status === "verified") return "success";
  if (status === "contradicted" || status === "unsupported") return "danger";
  if (status === "pending") return "info";
  return "warning";
}

function GraphLegend({ relationshipTypes }: { relationshipTypes: string[] }) {
  return (
    <div className="graph-legend" aria-label="Graph legend">
      <div className="graph-legend__group">
        <span className="graph-legend__title">Node border</span>
        <span className="graph-legend__item">
          <span className="graph-legend__swatch graph-legend__swatch--verified" />
          Verified
        </span>
        <span className="graph-legend__item">
          <span className="graph-legend__swatch graph-legend__swatch--unverified" />
          Unverified
        </span>
        <span className="graph-legend__item">
          <span className="graph-legend__swatch graph-legend__swatch--pending" />
          Pending
        </span>
        <span className="graph-legend__item">
          <span className="graph-legend__swatch graph-legend__swatch--contradicted" />
          Contradicted
        </span>
      </div>
      <div className="graph-legend__group">
        <span className="graph-legend__title">Relationship</span>
        {relationshipTypes.length === 0 ? (
          <span className="text-xs text-muted">No relationships returned.</span>
        ) : (
          relationshipTypes.map((type) => (
            <span className="graph-legend__item" key={type}>
              <span
                className="graph-legend__line"
                style={{ background: EDGE_COLORS[type] ?? "#8b9d92" }}
              />
              {humanizeRelationship(type)}
            </span>
          ))
        )}
      </div>
      <div className="graph-legend__group">
        <span className="graph-legend__title">Edge style</span>
        <span className="graph-legend__item">
          <span className="graph-legend__line graph-legend__line--dashed" />
          Unverified (dashed)
        </span>
        <span className="graph-legend__item">
          <span className="graph-legend__line" />
          Verified (solid)
        </span>
      </div>
    </div>
  );
}

export function KnowledgePage() {
  const [search, setSearch] = useState("");
  const [topicFilter, setTopicFilter] = useState("all");
  const [typeFilter, setTypeFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [masteryFilter, setMasteryFilter] = useState("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const canvasRef = useRef<KnowledgeGraphCanvasHandle>(null);

  const topics = useAsyncData((signal) => api.listTopics({ limit: 200 }, signal), []);
  const graph = useAsyncData(
    (signal) =>
      api.getKnowledgeGraph(
        {
          limit: GRAPH_LIMIT,
          ...(topicFilter !== "all" ? { topic_id: topicFilter } : {}),
        },
        signal,
      ),
    [topicFilter],
  );

  // Topic creation (real POST /v1/topics).
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [createBusy, setCreateBusy] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | null>(null);

  const allNodes = useMemo(() => graph.data?.nodes ?? [], [graph.data]);
  const allEdges = useMemo(() => graph.data?.edges ?? [], [graph.data]);
  const topicOptions: Array<Pick<Topic, "id" | "name">> =
    topics.data?.items ?? graph.data?.topics ?? [];

  const nodes = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return allNodes.filter((node) => {
      if (masteryFilter === "assessed" && node.mastery_probability == null) return false;
      if (masteryFilter === "unassessed" && node.mastery_probability != null) return false;
      if (
        masteryFilter === "needs_attention" &&
        !(node.mastery_probability != null && node.mastery_probability < 0.6)
      ) {
        return false;
      }
      if (!needle) return true;
      const haystack = [
        node.canonical_name,
        node.stable_key,
        node.definition,
        node.explanation,
        node.topic_name,
        ...node.aliases,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(needle);
    });
  }, [allNodes, masteryFilter, search]);

  const visibleNodeIds = useMemo(
    () => new Set(nodes.map((node) => node.id)),
    [nodes],
  );

  const edges = useMemo(
    () =>
      allEdges.filter(
        (edge) =>
          visibleNodeIds.has(edge.from_concept_id) &&
          visibleNodeIds.has(edge.to_concept_id) &&
          (typeFilter === "all" || edge.relationship_type === typeFilter) &&
          (statusFilter === "all" || edge.status === statusFilter),
      ),
    [allEdges, statusFilter, typeFilter, visibleNodeIds],
  );

  const nodeById = useMemo(() => {
    const map = new Map<string, GraphNode>();
    allNodes.forEach((node) => map.set(node.id, node));
    return map;
  }, [allNodes]);

  const selectedNode = useMemo(
    () => (selectedId ? nodeById.get(selectedId) ?? null : null),
    [nodeById, selectedId],
  );

  const selectedEdges = useMemo(
    () =>
      selectedNode
        ? allEdges.filter(
            (edge) =>
              edge.from_concept_id === selectedNode.id ||
              edge.to_concept_id === selectedNode.id,
          )
        : [],
    [allEdges, selectedNode],
  );

  const prerequisites = useMemo(
    () =>
      selectedNode
        ? selectedEdges.filter(
            (edge) =>
              edge.relationship_type === "prerequisite_of" &&
              edge.to_concept_id === selectedNode.id,
          )
        : [],
    [selectedEdges, selectedNode],
  );

  const dependents = useMemo(
    () =>
      selectedNode
        ? selectedEdges.filter(
            (edge) =>
              edge.relationship_type === "prerequisite_of" &&
              edge.from_concept_id === selectedNode.id,
          )
        : [],
    [selectedEdges, selectedNode],
  );

  const evidenceRefs = useMemo(() => {
    const seen = new Set<string>();
    selectedEdges.forEach((edge) => {
      edge.evidence.forEach((item) => {
        const kind = typeof item.kind === "string" ? item.kind : "unknown";
        const passage = typeof item.passage_id === "string" ? item.passage_id : "unreferenced";
        seen.add(`${kind} · ${passage}`);
      });
    });
    return Array.from(seen);
  }, [selectedEdges]);

  useEffect(() => {
    if (selectedId && !nodes.some((node) => node.id === selectedId)) {
      setSelectedId(null);
    }
  }, [nodes, selectedId]);

  function resetFilters() {
    setSearch("");
    setTopicFilter("all");
    setTypeFilter("all");
    setStatusFilter("all");
    setMasteryFilter("all");
    setSelectedId(null);
  }

  function focusFirstMatch() {
    const first = nodes[0];
    if (!first) return;
    setSelectedId(first.id);
    canvasRef.current?.focus(first.id);
  }

  async function submitTopic() {
    const name = newName.trim();
    if (!name) {
      setFieldError("A topic name is required.");
      return;
    }
    setCreateBusy(true);
    setCreateError(null);
    setFieldError(null);
    try {
      const topic = await api.createTopic({
        name,
        ...(newDesc.trim() ? { description: newDesc.trim() } : {}),
      });
      setCreating(false);
      setNewName("");
      setNewDesc("");
      topics.reload();
      setTopicFilter(topic.id);
    } catch (err) {
      setCreateError(toUserMessage(err));
    } finally {
      setCreateBusy(false);
    }
  }

  const loaded = graph.data;
  const relationshipTypes = loaded?.relationship_types ?? [];
  const truncated = loaded?.truncated ?? false;

  return (
    <>
      <div className="page-head">
        <div className="page-head__title">
          <span className="page-head__eyebrow">Knowledge</span>
          <h1>Knowledge Graph</h1>
          <p className="page-head__desc">
            Explore the concepts extracted from your sources and the relationships
            recorded between them. Every edge carries its review status, confidence
            and evidence; unverified edges are not facts.
          </p>
        </div>
        <div className="page-head__actions">
          <Button
            variant="ghost"
            icon={<RefreshCw />}
            onClick={() => {
              graph.reload();
              topics.reload();
            }}
            disabled={graph.refreshing}
          >
            Refresh
          </Button>
          <Button
            variant="primary"
            icon={<Plus />}
            onClick={() => {
              setCreateError(null);
              setFieldError(null);
              setCreating(true);
            }}
          >
            New topic
          </Button>
          <Link to="/documents">
            <Button variant="secondary" icon={<FileStack />}>
              Documents
            </Button>
          </Link>
        </div>
      </div>

      <div style={{ marginBottom: "var(--space-4)" }}>
        <Alert tone="info" title="How to read this graph">
          {loaded?.relationship_semantics ??
            "Edges are stored, rule-derived relationships. Only a verified edge has been human-confirmed; unverified edges are dashed and must not be read as facts."}
        </Alert>
      </div>

      <Card className="graph-toolbar" pad>
        <div className="graph-toolbar__row">
          <div className="input-group graph-search">
            <Search aria-hidden="true" />
            <input
              className="input"
              type="search"
              placeholder="Search concepts, aliases or topics…"
              aria-label="Search the knowledge graph"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  focusFirstMatch();
                }
              }}
            />
          </div>
          <label className="graph-filter">
            <span className="sr-only">Filter by topic</span>
            <select
              className="select"
              value={topicFilter}
              onChange={(event) => {
                setTopicFilter(event.target.value);
                setSelectedId(null);
              }}
            >
              <option value="all">All topics</option>
              {topicOptions.map((topic) => (
                <option value={topic.id} key={topic.id}>
                  {topic.name}
                </option>
              ))}
            </select>
          </label>
          <label className="graph-filter">
            <span className="sr-only">Filter by relationship type</span>
            <select
              className="select"
              value={typeFilter}
              onChange={(event) => setTypeFilter(event.target.value)}
            >
              <option value="all">All relationships</option>
              {relationshipTypes.map((type) => (
                <option value={type} key={type}>
                  {humanizeRelationship(type)}
                </option>
              ))}
            </select>
          </label>
          <label className="graph-filter">
            <span className="sr-only">Filter by relationship status</span>
            <select
              className="select"
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value)}
            >
              <option value="all">All statuses</option>
              <option value="verified">Verified</option>
              <option value="unverified">Unverified</option>
              <option value="pending">Pending</option>
              <option value="contradicted">Contradicted</option>
              <option value="unsupported">Unsupported</option>
            </select>
          </label>
          <label className="graph-filter">
            <span className="sr-only">Filter by mastery</span>
            <select
              className="select"
              value={masteryFilter}
              onChange={(event) => setMasteryFilter(event.target.value)}
            >
              <option value="all">All mastery</option>
              <option value="assessed">Assessed</option>
              <option value="needs_attention">Needs attention</option>
              <option value="unassessed">Not assessed</option>
            </select>
          </label>
          <div className="graph-toolbar__actions">
            <Button
              size="sm"
              variant="secondary"
              icon={<Focus />}
              onClick={focusFirstMatch}
              disabled={nodes.length === 0}
            >
              Focus first
            </Button>
            <Button
              size="sm"
              variant="secondary"
              icon={<Maximize2 />}
              onClick={() => canvasRef.current?.fit()}
              disabled={nodes.length === 0}
            >
              Fit
            </Button>
            <Button
              size="sm"
              variant="ghost"
              icon={<RotateCcw />}
              onClick={() => {
                canvasRef.current?.reset();
                setSelectedId(null);
              }}
            >
              Reset view
            </Button>
          </div>
        </div>
        <div className="graph-summary" aria-live="polite">
          <span>
            <strong>{nodes.length}</strong> concept{nodes.length === 1 ? "" : "s"} shown
          </span>
          <span>
            <strong>{edges.length}</strong> relationship{edges.length === 1 ? "" : "s"} shown
          </span>
          <span>
            <strong>{topicOptions.length}</strong> topic{topicOptions.length === 1 ? "" : "s"}
          </span>
          {truncated && loaded && (
            <span className="graph-summary__warning">
              Showing {loaded.returned_nodes} of {loaded.total_nodes} concepts in this
              scope. Select a topic to narrow the graph.
            </span>
          )}
        </div>
      </Card>

      {graph.initialLoading ? (
        <div className="card card--pad">
          <LoadingRow label="Loading knowledge graph…" />
        </div>
      ) : graph.error ? (
        <div className="card card--pad">
          <ErrorState error={graph.error} onRetry={graph.reload} />
        </div>
      ) : allNodes.length === 0 ? (
        <div className="card card--pad">
          <EmptyState
            icon={<BrainCircuit />}
            title="No concepts to display"
            description="The server returned no concepts for the topics you can read. A graph appears after source material is ingested and a graph build publishes concepts. Topics without concepts are not drawn."
            action={
              <Link to="/documents">
                <Button variant="primary" icon={<FileStack />}>
                  Start from a document
                </Button>
              </Link>
            }
          />
        </div>
      ) : (
        <div className="graph-workspace">
          <div className="graph-main">
            <div className="graph-surface">
              {nodes.length === 0 ? (
                <EmptyState
                  icon={<Search />}
                  title="No concepts match these filters"
                  description="Widen the search, choose another topic, or clear the relationship and mastery filters."
                  action={
                    <Button variant="secondary" icon={<RotateCcw />} onClick={resetFilters}>
                      Clear filters
                    </Button>
                  }
                />
              ) : (
                <KnowledgeGraphCanvas
                  ref={canvasRef}
                  nodes={nodes}
                  edges={edges}
                  topics={loaded?.topics ?? []}
                  selectedId={selectedId}
                  onSelect={setSelectedId}
                />
              )}
            </div>
            <GraphLegend relationshipTypes={relationshipTypes} />
          </div>

          <aside className="graph-details" aria-label="Selected concept details">
            {selectedNode ? (
              <Card
                title={selectedNode.canonical_name}
                icon={<Share2 />}
                action={
                  <Link
                    to={`/knowledge/${encodeURIComponent(selectedNode.topic_id)}`}
                  >
                    <Button size="sm" variant="secondary" icon={<ChevronRight />}>
                      Open topic
                    </Button>
                  </Link>
                }
              >
                <div className="stack gap-4">
                  <div className="row gap-2 wrap">
                    <Badge tone="neutral">{selectedNode.topic_name}</Badge>
                    <Badge tone={verificationTone(selectedNode.verification_status)}>
                      {selectedNode.verification_status}
                    </Badge>
                    {selectedNode.mastery_probability != null && (
                      <Badge tone={masteryTone(selectedNode.mastery_probability)}>
                        {Math.round(selectedNode.mastery_probability * 100)}% provisional
                      </Badge>
                    )}
                  </div>

                  <div>
                    <div className="field__label">Description</div>
                    <p className="text-sm text-secondary" style={{ margin: 0 }}>
                      {selectedNode.definition ||
                        selectedNode.explanation ||
                        "No description was recorded for this concept."}
                    </p>
                    {selectedNode.explanation &&
                      selectedNode.explanation !== selectedNode.definition && (
                        <p className="text-sm text-muted" style={{ marginBottom: 0 }}>
                          {selectedNode.explanation}
                        </p>
                      )}
                  </div>

                  {selectedNode.aliases.length > 0 && (
                    <div>
                      <div className="field__label">Aliases</div>
                      <div className="row gap-2 wrap">
                        {selectedNode.aliases.map((alias) => (
                          <Badge tone="neutral" key={alias}>
                            {alias}
                          </Badge>
                        ))}
                      </div>
                    </div>
                  )}

                  <div>
                    <div className="field__label">Mastery</div>
                    {selectedNode.mastery_probability == null ? (
                      <p className="text-sm text-muted" style={{ margin: 0 }}>
                        No mastery estimate has been recorded for this concept.
                      </p>
                    ) : (
                      <div className="stack gap-2">
                        <div className="row gap-2 wrap">
                          <strong>
                            {Math.round(selectedNode.mastery_probability * 100)}%
                          </strong>
                          <Badge tone="warning">Provisional · uncalibrated</Badge>
                        </div>
                        <div className="text-xs text-muted">
                          State: {humanizeState(selectedNode.mastery_state ?? "unknown")} ·{" "}
                          {selectedNode.mastery_evidence_count ?? 0} evidence point
                          {(selectedNode.mastery_evidence_count ?? 0) === 1 ? "" : "s"} ·{" "}
                          {selectedNode.mastery_model_version ?? "model version not recorded"}
                        </div>
                        <p className="text-xs text-muted" style={{ margin: 0 }}>
                          This is a Bayesian Knowledge Tracing estimate, not a validated
                          measure of competence.
                        </p>
                      </div>
                    )}
                  </div>

                  <div>
                    <div className="field__label">Prerequisite topics / concepts</div>
                    {prerequisites.length === 0 ? (
                      <p className="text-sm text-muted" style={{ margin: 0 }}>
                        No stored prerequisite relationship points into this concept.
                      </p>
                    ) : (
                      <ul className="graph-relation-list">
                        {prerequisites.map((edge) => (
                          <RelationRow
                            key={edge.id}
                            edge={edge}
                            other={nodeById.get(edge.from_concept_id)}
                            direction="incoming"
                            onSelect={setSelectedId}
                          />
                        ))}
                      </ul>
                    )}
                  </div>

                  <div>
                    <div className="field__label">Dependent concepts</div>
                    {dependents.length === 0 ? (
                      <p className="text-sm text-muted" style={{ margin: 0 }}>
                        No stored prerequisite relationship points out of this concept.
                      </p>
                    ) : (
                      <ul className="graph-relation-list">
                        {dependents.map((edge) => (
                          <RelationRow
                            key={edge.id}
                            edge={edge}
                            other={nodeById.get(edge.to_concept_id)}
                            direction="outgoing"
                            onSelect={setSelectedId}
                          />
                        ))}
                      </ul>
                    )}
                  </div>

                  <div>
                    <div className="field__label">All recorded relationships</div>
                    {selectedEdges.length === 0 ? (
                      <p className="text-sm text-muted" style={{ margin: 0 }}>
                        No relationship is recorded for this concept.
                      </p>
                    ) : (
                      <ul className="graph-relation-list">
                        {selectedEdges.map((edge) => (
                          <RelationRow
                            key={edge.id}
                            edge={edge}
                            other={
                              nodeById.get(
                                edge.from_concept_id === selectedNode.id
                                  ? edge.to_concept_id
                                  : edge.from_concept_id,
                              )
                            }
                            direction={
                              edge.from_concept_id === selectedNode.id
                                ? "outgoing"
                                : "incoming"
                            }
                            onSelect={setSelectedId}
                          />
                        ))}
                      </ul>
                    )}
                  </div>

                  <div>
                    <div className="field__label">Source evidence</div>
                    {evidenceRefs.length === 0 ? (
                      <p className="text-sm text-muted" style={{ margin: 0 }}>
                        No evidence reference is stored on the relationships of this
                        concept.
                      </p>
                    ) : (
                      <ul className="graph-evidence-list">
                        {evidenceRefs.map((reference) => (
                          <li className="mono text-xs" key={reference}>
                            {reference}
                          </li>
                        ))}
                      </ul>
                    )}
                    <p className="text-xs text-muted">
                      Evidence references point to stored passages. Open the topic to
                      read the source catalogue and passages.
                    </p>
                  </div>

                  <div className="row gap-2">
                    <Button
                      size="sm"
                      variant="secondary"
                      icon={<Focus />}
                      onClick={() => canvasRef.current?.focus(selectedNode.id)}
                    >
                      Focus
                    </Button>
                    <Link to={`/knowledge/${encodeURIComponent(selectedNode.topic_id)}`}>
                      <Button size="sm" variant="primary" icon={<ChevronRight />}>
                        Sources &amp; questions
                      </Button>
                    </Link>
                  </div>
                </div>
              </Card>
            ) : (
              <Card title="Concept details" icon={<Info />}>
                <div className="stack gap-3 text-sm text-secondary">
                  <p style={{ margin: 0 }}>
                    Select a node on the canvas or in the accessible list to see its
                    description, prerequisite and dependent concepts, recorded
                    evidence, and provisional mastery.
                  </p>
                  <p className="text-muted" style={{ margin: 0 }}>
                    Node borders show verification: amber is unverified, blue is
                    pending, green is verified, red is contradicted. Dashed edges are
                    unverified.
                  </p>
                </div>
              </Card>
            )}
          </aside>
        </div>
      )}

      <Modal
        open={creating}
        onClose={() => setCreating(false)}
        title="New topic"
        description="Topics are created server-side and appear in your knowledge library once the API accepts them."
        footer={
          <>
            <Button variant="ghost" onClick={() => setCreating(false)} disabled={createBusy}>
              Cancel
            </Button>
            <Button
              variant="primary"
              onClick={submitTopic}
              loading={createBusy}
              disabled={!newName.trim()}
            >
              Create topic
            </Button>
          </>
        }
      >
        <div className="stack gap-4">
          {createError && (
            <Alert tone="danger" title="Could not create topic">
              {createError}
            </Alert>
          )}
          <Field label="Name" htmlFor="topic-name" required error={fieldError}>
            <input
              id="topic-name"
              className="input"
              value={newName}
              onChange={(event) => setNewName(event.target.value)}
              placeholder="e.g. Classical mechanics"
              maxLength={200}
              aria-invalid={fieldError ? "true" : undefined}
              disabled={createBusy}
            />
          </Field>
          <Field
            label="Description"
            htmlFor="topic-desc"
            hint="Optional. Shown on the topic detail card."
          >
            <textarea
              id="topic-desc"
              className="textarea"
              style={{ minHeight: 90 }}
              value={newDesc}
              onChange={(event) => setNewDesc(event.target.value)}
              maxLength={2000}
              disabled={createBusy}
            />
          </Field>
        </div>
      </Modal>
    </>
  );
}

function RelationRow({
  edge,
  other,
  direction,
  onSelect,
}: {
  edge: GraphEdge;
  other: GraphNode | undefined;
  direction: "incoming" | "outgoing";
  onSelect: (nodeId: string) => void;
}) {
  return (
    <li className="graph-relation">
      <div className="row gap-2 wrap">
        <Badge tone={relationshipStatusTone(edge.status)}>{edge.status}</Badge>
        <span className="text-xs text-muted">
          {humanizeRelationship(edge.relationship_type)} ·{" "}
          {Math.round(edge.confidence * 100)}% confidence
        </span>
      </div>
      <button
        type="button"
        className="graph-relation__link"
        onClick={() => other && onSelect(other.id)}
        disabled={!other}
      >
        {direction === "incoming" ? "← " : "→ "}
        {other?.canonical_name ?? "Unavailable concept"}
      </button>
      {edge.evidence_kinds.length > 0 && (
        <div className="text-xs text-muted">
          Evidence: {edge.evidence_kinds.map(humanizeRelationship).join(", ")}
        </div>
      )}
    </li>
  );
}
