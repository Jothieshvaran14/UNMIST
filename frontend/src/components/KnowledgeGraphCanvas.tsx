/**
 * Interactive knowledge-graph canvas.
 *
 * Cytoscape is used only for the visual graph. The accessible list/table below
 * the canvas is always rendered from the same data, so every node, edge and
 * selection is reachable without a mouse or a canvas.
 *
 * The canvas is skipped when the container has no measurable size (for example
 * under jsdom), which keeps component tests honest without faking a graph.
 */

import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from "react";
import cytoscape from "cytoscape";
import type * as Cytoscape from "cytoscape";
import type { GraphEdge, GraphNode, GraphTopic } from "@/types/api";
import { EDGE_COLORS, humanizeRelationship } from "@/components/graphPresentation";

export interface KnowledgeGraphCanvasHandle {
  fit: () => void;
  reset: () => void;
  focus: (nodeId: string) => void;
}

const TOPIC_PALETTE = [
  "#5fb68a",
  "#7fb4d9",
  "#e0b25c",
  "#c7e0be",
  "#a4c99b",
  "#e8838d",
  "#8fd0ae",
  "#b8a1d9",
];

const GRAPH_STYLE: Cytoscape.StylesheetStyle[] = [
  {
    selector: "node",
    style: {
      "background-color": "data(color)",
      "border-color": "data(borderColor)",
      "border-width": "2px",
      color: "#e8f0e9",
      label: "data(label)",
      "font-size": 11,
      "text-valign": "bottom",
      "text-margin-y": 6,
      "text-wrap": "wrap",
      "text-max-width": "110px",
      width: 26,
      height: 26,
    },
  },
  {
    selector: "node.is-selected",
    style: {
      "border-color": "#e8f0e9",
      "border-width": "4px",
      "background-color": "data(color)",
    },
  },
  {
    selector: "node.is-dimmed",
    style: { opacity: 0.2 },
  },
  {
    selector: "edge",
    style: {
      width: 1.5,
      "line-color": "data(color)",
      "target-arrow-color": "data(color)",
      "target-arrow-shape": "triangle",
      "curve-style": "bezier",
      opacity: 0.65,
    },
  },
  {
    selector: "edge.is-unverified",
    style: { "line-style": "dashed" },
  },
  {
    selector: "edge.is-highlighted",
    style: { width: 3, opacity: 1 },
  },
  {
    selector: "edge.is-dimmed",
    style: { opacity: 0.12 },
  },
];

const LAYOUT: Cytoscape.LayoutOptions = {
  name: "cose",
  animate: false,
  randomize: false,
  fit: true,
  padding: 40,
  nodeRepulsion: () => 9000,
  idealEdgeLength: () => 120,
  numIter: 500,
};

function topicColor(topicId: string, topics: GraphTopic[]): string {
  const index = topics.findIndex((topic) => topic.id === topicId);
  if (index >= 0) return TOPIC_PALETTE[index % TOPIC_PALETTE.length];
  let hash = 0;
  for (let i = 0; i < topicId.length; i += 1) {
    hash = (hash * 31 + topicId.charCodeAt(i)) >>> 0;
  }
  return TOPIC_PALETTE[hash % TOPIC_PALETTE.length];
}

function verificationBorder(status: string): string {
  switch (status) {
    case "verified":
      return "#8fd0ae";
    case "pending":
      return "#7fb4d9";
    case "contradicted":
    case "unsupported":
      return "#e8838d";
    default:
      return "#e0b25c";
  }
}

export const KnowledgeGraphCanvas = forwardRef<
  KnowledgeGraphCanvasHandle,
  {
    nodes: GraphNode[];
    edges: GraphEdge[];
    topics: GraphTopic[];
    selectedId: string | null;
    onSelect: (nodeId: string | null) => void;
  }
>(function KnowledgeGraphCanvas(
  { nodes, edges, topics, selectedId, onSelect },
  ref,
) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const cyRef = useRef<Cytoscape.Core | null>(null);
  const onSelectRef = useRef(onSelect);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    onSelectRef.current = onSelect;
  }, [onSelect]);

  // Initialise only when the canvas has real dimensions. jsdom reports zero,
  // so tests exercise the accessible list instead of pretending to render.
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return undefined;
    let cancelled = false;

    const init = () => {
      if (cancelled || cyRef.current) return;
      if (container.clientWidth <= 0 || container.clientHeight <= 0) return;
      const cy = cytoscape({
        container,
        elements: [],
        style: GRAPH_STYLE,
        layout: { name: "preset" },
        wheelSensitivity: 0.2,
        minZoom: 0.15,
        maxZoom: 3,
      });
      cy.on("tap", "node", (event) => onSelectRef.current(event.target.id()));
      cy.on("tap", (event) => {
        if (event.target === cy) onSelectRef.current(null);
      });
      cyRef.current = cy;
      setReady(true);
    };

    init();
    let observer: ResizeObserver | undefined;
    if (typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(() => {
        init();
        cyRef.current?.resize();
      });
      observer.observe(container);
    }

    return () => {
      cancelled = true;
      observer?.disconnect();
      cyRef.current?.destroy();
      cyRef.current = null;
    };
  }, []);

  const elements = useMemo<Cytoscape.ElementDefinition[]>(() => {
    const nodeElements = nodes.map((node) => ({
      group: "nodes" as const,
      data: {
        id: node.id,
        label: node.canonical_name,
        color: topicColor(node.topic_id, topics),
        borderColor: verificationBorder(node.verification_status),
        topicName: node.topic_name,
      },
    }));
    const edgeElements = edges.map((edge) => ({
      group: "edges" as const,
      classes: edge.status === "verified" ? "" : "is-unverified",
      data: {
        id: edge.id,
        source: edge.from_concept_id,
        target: edge.to_concept_id,
        type: edge.relationship_type,
        status: edge.status,
        color: EDGE_COLORS[edge.relationship_type] ?? "#8b9d92",
      },
    }));
    return [...nodeElements, ...edgeElements];
  }, [nodes, edges, topics]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || !ready) return;
    cy.elements().remove();
    if (elements.length > 0) {
      cy.add(elements);
      cy.layout(LAYOUT).run();
      cy.fit(undefined, 40);
    }
  }, [elements, ready]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || !ready) return;
    cy.elements().removeClass("is-highlighted is-dimmed");
    cy.nodes().removeClass("is-selected");
    if (!selectedId) return;
    const selected = cy.getElementById(selectedId);
    if (selected.empty()) return;
    selected.addClass("is-selected");
    const connected = selected.connectedEdges();
    connected.addClass("is-highlighted");
    const neighbours = connected.connectedNodes().union(selected);
    cy.elements().difference(neighbours).difference(connected).addClass("is-dimmed");
  }, [selectedId, ready, elements]);

  useImperativeHandle(
    ref,
    () => ({
      fit: () => cyRef.current?.fit(undefined, 40),
      reset: () => {
        const cy = cyRef.current;
        if (!cy) return;
        cy.zoom(1);
        cy.center();
        cy.elements().removeClass("is-highlighted is-dimmed");
        cy.nodes().removeClass("is-selected");
      },
      focus: (nodeId: string) => {
        const cy = cyRef.current;
        if (!cy) return;
        const node = cy.getElementById(nodeId);
        if (node.empty()) return;
        cy.center(node);
        cy.zoom(Math.max(cy.zoom(), 1.4));
      },
    }),
    [],
  );

  const nodeName = useMemo(() => {
    const map = new Map<string, string>();
    nodes.forEach((node) => map.set(node.id, node.canonical_name));
    return map;
  }, [nodes]);

  return (
    <div className="graph-canvas-wrap">
      <div
        ref={containerRef}
        className="graph-canvas"
        aria-hidden="true"
        data-testid="graph-canvas"
      />
      <p className="graph-canvas__hint">
        Drag to pan, scroll to zoom, drag a node to move it. Select a node to
        highlight its relationships. Keyboard and screen-reader users can use the
        list view below.
      </p>
      <details className="graph-fallback">
        <summary>
          Accessible list view · {nodes.length} concept
          {nodes.length === 1 ? "" : "s"} · {edges.length} relationship
          {edges.length === 1 ? "" : "s"}
        </summary>
        <div className="graph-fallback__grid">
          <div>
            <h3 className="graph-fallback__title">Concepts</h3>
            {nodes.length === 0 ? (
              <p className="text-sm text-muted">No concepts match the filters.</p>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Concept</th>
                    <th scope="col">Topic</th>
                    <th scope="col">Verification</th>
                    <th scope="col">Mastery</th>
                    <th scope="col">
                      <span className="sr-only">Select</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {nodes.map((node) => (
                    <tr key={node.id}>
                      <td>{node.canonical_name}</td>
                      <td>{node.topic_name}</td>
                      <td>{node.verification_status}</td>
                      <td>
                        {node.mastery_probability == null
                          ? "Not assessed"
                          : `${Math.round(node.mastery_probability * 100)}% provisional`}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn--ghost btn--sm"
                          aria-pressed={selectedId === node.id}
                          onClick={() => onSelect(node.id)}
                        >
                          Select
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
          <div>
            <h3 className="graph-fallback__title">Relationships</h3>
            {edges.length === 0 ? (
              <p className="text-sm text-muted">
                No relationships match the filters.
              </p>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">From</th>
                    <th scope="col">Relationship</th>
                    <th scope="col">To</th>
                    <th scope="col">Status</th>
                    <th scope="col">Confidence</th>
                  </tr>
                </thead>
                <tbody>
                  {edges.map((edge) => (
                    <tr key={edge.id}>
                      <td>{nodeName.get(edge.from_concept_id) ?? edge.from_concept_id}</td>
                      <td>{humanizeRelationship(edge.relationship_type)}</td>
                      <td>{nodeName.get(edge.to_concept_id) ?? edge.to_concept_id}</td>
                      <td>{edge.status}</td>
                      <td>{Math.round(edge.confidence * 100)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      </details>
    </div>
  );
});
