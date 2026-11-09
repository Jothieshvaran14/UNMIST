/**
 * Overview dashboard behaviour.
 *
 * Every assertion is driven by the `GET /v1/overview` payload. The tests check
 * that real aggregates are rendered, that mastery is explicitly labelled
 * provisional, that activity is the persisted list (not a synthetic trend),
 * and that empty and failure states stay honest.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OverviewPage } from "@/pages/OverviewPage";
import * as api from "@/services/api";
import type { Overview } from "@/types/api";

vi.mock("@/auth/AuthContext", () => ({
  useAuth: () => ({ user: { display_name: "Alice Example" } }),
}));

vi.mock("@/services/api", () => ({
  getOverview: vi.fn(),
}));

const getOverview = vi.mocked(api.getOverview);

const overview: Overview = {
  metrics: {
    documents_total: 4,
    documents_processed: 2,
    documents_processing: 1,
    documents_needing_review: 1,
    topics_total: 3,
    questions_total: 7,
    assessments_completed: 2,
    retention_due: 5,
    topics_needing_attention: 1,
  },
  mastery: {
    model_version: "bkt-provisional-v1",
    assessed_concepts: 3,
    total_evidence: 9,
    distribution: [
      { state: "demonstrated", count: 1 },
      { state: "failing", count: 2 },
    ],
    strong_topics: [
      {
        topic_id: "t1",
        topic_name: "Strong Topic",
        assessed_concepts: 1,
        mean_mastery_probability: 0.9,
        min_mastery_probability: 0.9,
        max_mastery_probability: 0.9,
      },
    ],
    attention_topics: [
      {
        topic_id: "t2",
        topic_name: "Weak Topic",
        assessed_concepts: 2,
        mean_mastery_probability: 0.4,
        min_mastery_probability: 0.2,
        max_mastery_probability: 0.6,
      },
    ],
    provisional: true,
    note:
      "Mastery values are provisional Bayesian Knowledge Tracing estimates (bkt-provisional-v1) and are not calibrated or validated as a measure of competence.",
  },
  recent_activity: [
    {
      kind: "assessment",
      id: "a1",
      title: "Explain the water cycle",
      detail: "Graded 4/5 · deterministic-v1",
      occurred_at: "2026-01-04T10:00:00Z",
      href: "/questions/q1",
    },
    {
      kind: "document",
      id: "d1",
      title: "notes.pdf",
      detail: "Processing state: completed",
      occurred_at: "2026-01-03T09:00:00Z",
      href: "/documents/d1",
    },
  ],
  generated_at: "2026-01-05T00:00:00Z",
};

const emptyOverview: Overview = {
  metrics: {
    documents_total: 0,
    documents_processed: 0,
    documents_processing: 0,
    documents_needing_review: 0,
    topics_total: 0,
    questions_total: 0,
    assessments_completed: 0,
    retention_due: 0,
    topics_needing_attention: 0,
  },
  mastery: {
    model_version: null,
    assessed_concepts: 0,
    total_evidence: 0,
    distribution: [],
    strong_topics: [],
    attention_topics: [],
    provisional: true,
    note:
      "Mastery values are provisional Bayesian Knowledge Tracing estimates (bkt-provisional-v1) and are not calibrated or validated as a measure of competence.",
  },
  recent_activity: [],
  generated_at: "2026-01-05T00:00:00Z",
};

function renderOverview() {
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <OverviewPage />
    </MemoryRouter>,
  );
}

describe("OverviewPage", () => {
  beforeEach(() => {
    getOverview.mockReset();
  });

  it("renders the real workspace metrics and next actions", async () => {
    getOverview.mockResolvedValue(overview);

    renderOverview();

    expect(await screen.findByRole("heading", { name: /welcome back, alice/i })).toBeInTheDocument();
    const documentsStat = screen.getByText("Documents").closest(".stat");
    expect(documentsStat).not.toBeNull();
    expect(within(documentsStat as HTMLElement).getByText("4")).toBeInTheDocument();
    expect(screen.getByText("Awaiting review")).toBeInTheDocument();
    expect(screen.getByText(/waiting for human review/i)).toBeInTheDocument();
    expect(screen.getByText(/retention reviews due/i)).toBeInTheDocument();
    expect(screen.getAllByText(/provisional mastery below 60%/i).length).toBeGreaterThan(0);
  });

  it("labels mastery as provisional and shows the distribution and topic comparison", async () => {
    getOverview.mockResolvedValue(overview);

    renderOverview();

    expect(await screen.findByText("Mastery distribution")).toBeInTheDocument();
    expect(screen.getAllByText(/provisional · uncalibrated/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/not calibrated or validated/i)).toBeInTheDocument();
    expect(screen.getByText(/3 assessed concepts/)).toBeInTheDocument();
    expect(screen.getByText(/9 evidence points/)).toBeInTheDocument();
    expect(screen.getByText("Strong Topic")).toBeInTheDocument();
    expect(screen.getByText("Weak Topic")).toBeInTheDocument();
    expect(screen.getByText(/90% mean/)).toBeInTheDocument();
    expect(screen.getByText(/40% mean/)).toBeInTheDocument();
  });

  it("lists only the persisted recent activity with real destinations", async () => {
    getOverview.mockResolvedValue(overview);

    renderOverview();

    expect(await screen.findByText("Explain the water cycle")).toBeInTheDocument();
    expect(screen.getByText("notes.pdf")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /explain the water cycle/i })).toHaveAttribute(
      "href",
      "/questions/q1",
    );
  });

  it("shows honest empty states for a new account", async () => {
    getOverview.mockResolvedValue(emptyOverview);

    renderOverview();

    expect(await screen.findByText("No mastery estimates yet")).toBeInTheDocument();
    expect(screen.getByText("No recorded activity yet")).toBeInTheDocument();
    // With no documents the only next action is to upload one; the dashboard
    // must not claim there is nothing to do.
    expect(screen.getByText(/upload your first document/i)).toBeInTheDocument();
  });

  it("surfaces a failure and retries the same request", async () => {
    getOverview
      .mockRejectedValueOnce(new Error("Network down"))
      .mockResolvedValueOnce(emptyOverview);
    const user = userEvent.setup();

    renderOverview();

    expect(await screen.findByText("Could not load this view")).toBeInTheDocument();
    expect(screen.getByText("Network down")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /try again/i }));

    expect(await screen.findByText("No mastery estimates yet")).toBeInTheDocument();
    expect(getOverview).toHaveBeenCalledTimes(2);
  });
});
