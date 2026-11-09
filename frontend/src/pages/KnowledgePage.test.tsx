/**
 * Knowledge Graph workspace behaviour.
 *
 * The graph payload in these tests is exactly what `GET /v1/graph` returns:
 * stored concepts, stored relationships, recorded status/confidence/evidence
 * and the caller's own provisional mastery. The canvas is intentionally not
 * drawn under jsdom, so the assertions exercise the accessible list/table
 * fallback that carries the same data and selection controls.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { KnowledgePage } from "@/pages/KnowledgePage";
import * as api from "@/services/api";
import type { KnowledgeGraph } from "@/types/api";

vi.mock("@/services/api", () => ({
  listTopics: vi.fn(),
  getKnowledgeGraph: vi.fn(),
  createTopic: vi.fn(),
}));

const listTopics = vi.mocked(api.listTopics);
const getKnowledgeGraph = vi.mocked(api.getKnowledgeGraph);

const topicPage = {
  items: [
    {
      id: "t1",
      name: "Graph Topic",
      slug: "graph-topic",
      description: "A topic",
      org_id: null,
      is_public: false,
      created_at: "2026-01-01T00:00:00Z",
      created_by: "u1",
    },
  ],
  total: 1,
  limit: 200,
  offset: 0,
};

const graph: KnowledgeGraph = {
  nodes: [
    {
      id: "c1",
      topic_id: "t1",
      topic_name: "Graph Topic",
      stable_key: "alpha",
      canonical_name: "Alpha",
      definition: "Alpha is the first concept.",
      explanation: "It introduces the topic.",
      aliases: ["A"],
      difficulty: 0.4,
      verification_status: "unverified",
      last_verified_at: null,
      mastery_probability: 0.42,
      mastery_state: "failing",
      mastery_model_version: "bkt-provisional-v1",
      mastery_evidence_count: 3,
      mastery_last_activity_at: "2026-01-02T00:00:00Z",
    },
    {
      id: "c2",
      topic_id: "t1",
      topic_name: "Graph Topic",
      stable_key: "beta",
      canonical_name: "Beta",
      definition: "Beta depends on Alpha.",
      explanation: null,
      aliases: [],
      difficulty: null,
      verification_status: "verified",
      last_verified_at: "2026-01-03T00:00:00Z",
      mastery_probability: null,
      mastery_state: null,
      mastery_model_version: null,
      mastery_evidence_count: null,
      mastery_last_activity_at: null,
    },
  ],
  edges: [
    {
      id: "e1",
      from_concept_id: "c1",
      to_concept_id: "c2",
      relationship_type: "prerequisite_of",
      confidence: 0.3,
      status: "unverified",
      evidence: [{ passage_id: "p1", kind: "text" }],
      evidence_kinds: ["text"],
    },
  ],
  topics: [{ id: "t1", name: "Graph Topic", slug: "graph-topic" }],
  relationship_types: ["prerequisite_of"],
  total_nodes: 2,
  total_edges: 1,
  returned_nodes: 2,
  returned_edges: 1,
  truncated: false,
  limit: 1000,
  generated_at: "2026-01-04T00:00:00Z",
  relationship_semantics:
    "Edges are stored rule-derived relationships. status is not proof.",
};

const emptyGraph: KnowledgeGraph = {
  ...graph,
  nodes: [],
  edges: [],
  topics: [],
  relationship_types: [],
  total_nodes: 0,
  total_edges: 0,
  returned_nodes: 0,
  returned_edges: 0,
};

function renderGraph() {
  return render(
    <MemoryRouter initialEntries={["/knowledge"]}>
      <KnowledgePage />
    </MemoryRouter>,
  );
}

describe("KnowledgePage", () => {
  beforeEach(() => {
    listTopics.mockReset();
    getKnowledgeGraph.mockReset();
    listTopics.mockResolvedValue(topicPage);
  });

  it("renders the real node and edge counts and the relationship semantics", async () => {
    getKnowledgeGraph.mockResolvedValue(graph);

    renderGraph();

    expect((await screen.findAllByText("Alpha")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Beta").length).toBeGreaterThan(0);
    const summary = document.querySelector(".graph-summary") as HTMLElement;
    expect(summary.textContent).toContain("2 concepts shown");
    expect(summary.textContent).toContain("1 relationship shown");
    expect(
      screen.getByText(/status is not proof/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/unverified \(dashed\)/i)).toBeInTheDocument();
  });

  it("shows the selected concept, its evidence and provisional mastery", async () => {
    getKnowledgeGraph.mockResolvedValue(graph);
    const user = userEvent.setup();

    renderGraph();

    const selectButtons = await screen.findAllByRole("button", { name: "Select" });
    await user.click(selectButtons[0]);

    const panel = screen.getByRole("complementary", {
      name: /selected concept details/i,
    });
    expect(within(panel).getByRole("heading", { name: "Alpha" })).toBeInTheDocument();
    expect(within(panel).getByText("Alpha is the first concept.")).toBeInTheDocument();
    expect(within(panel).getAllByText(/42%/).length).toBeGreaterThan(0);
    expect(within(panel).getByText(/provisional · uncalibrated/i)).toBeInTheDocument();
    expect(within(panel).getByText(/3 evidence points/)).toBeInTheDocument();
    expect(within(panel).getByText(/text · p1/)).toBeInTheDocument();
    expect(within(panel).getAllByRole("button", { name: /beta/i }).length).toBeGreaterThan(0);
    expect(within(panel).getByRole("link", { name: /open topic/i })).toHaveAttribute(
      "href",
      "/knowledge/t1",
    );
  });

  it("filters the list by search and relationship status", async () => {
    getKnowledgeGraph.mockResolvedValue(graph);
    const user = userEvent.setup();

    renderGraph();

    await screen.findAllByText("Alpha");

    await user.type(
      screen.getByRole("searchbox", { name: /search the knowledge graph/i }),
      "beta",
    );
    expect(screen.queryAllByText("Alpha")).toHaveLength(0);
    expect(screen.getByText("Beta")).toBeInTheDocument();
    const summary = document.querySelector(".graph-summary") as HTMLElement;
    expect(summary.textContent).toContain("1 concept shown");

    await user.clear(
      screen.getByRole("searchbox", { name: /search the knowledge graph/i }),
    );
    await user.selectOptions(
      screen.getByRole("combobox", { name: /filter by relationship status/i }),
      "verified",
    );

    const filteredSummary = document.querySelector(".graph-summary") as HTMLElement;
    expect(filteredSummary.textContent).toContain("0 relationships shown");
    expect(screen.getByText(/No relationships match the filters/i)).toBeInTheDocument();
  });

  it("states that no concepts exist instead of inventing a graph", async () => {
    getKnowledgeGraph.mockResolvedValue(emptyGraph);

    renderGraph();

    expect(await screen.findByText("No concepts to display")).toBeInTheDocument();
    expect(
      screen.getByText(/Topics without concepts are not drawn/i),
    ).toBeInTheDocument();
  });

  it("surfaces a load failure and retries the same request", async () => {
    getKnowledgeGraph
      .mockRejectedValueOnce(new Error("Network down"))
      .mockResolvedValueOnce(emptyGraph);
    const user = userEvent.setup();

    renderGraph();

    expect(await screen.findByText("Could not load this view")).toBeInTheDocument();
    expect(screen.getByText("Network down")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /try again/i }));

    expect(await screen.findByText("No concepts to display")).toBeInTheDocument();
    expect(getKnowledgeGraph).toHaveBeenCalledTimes(2);
  });
});
