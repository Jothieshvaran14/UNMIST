/**
 * Human review detail.
 *
 * Pins the machine/human distinction, score validation, single-shot conflict
 * handling, and the append-only history the backend returns.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ReviewDetailPage } from "@/pages/ReviewDetailPage";
import { ToastProvider } from "@/components/ui";
import { ApiClientError } from "@/services/http";
import * as api from "@/services/api";
import type { ReviewDetail } from "@/types/api";

vi.mock("@/services/api", () => ({
  getReview: vi.fn(),
  resolveReview: vi.fn(),
}));

const getReview = vi.mocked(api.getReview);
const resolveReview = vi.mocked(api.resolveReview);

const pending: ReviewDetail = {
  id: "cr1",
  attempt_id: "a1",
  question_id: "q1",
  question_prompt: "What is 2 + 2? Explain your reasoning.",
  topic_id: "t1",
  org_id: "o1",
  learner_id: "u2",
  learner_display_name: "Ada Learner",
  response_text: "It is 4 because two and two add to four.",
  criterion: {
    id: "analysis",
    description: "Explains the reasoning",
    max_points: 4,
    check: { kind: "prose_evidence", required_evidence: ["because"] },
    partial_credit: false,
    acceptable_alternatives: [],
  },
  machine: {
    points: 2,
    max_points: 4,
    evidence_spans: [{ start: 6, end: 13, text: "because" }],
    explanation: "The phrase 'because' appears, but the reasoning is incomplete.",
    confidence: 0.55,
    review_status: "review",
  },
  review_status: "review",
  review_revision: 0,
  reviewed_at: null,
  review_history: [],
  evidence: [
    {
      passage_id: "p1",
      document_id: "d1",
      document_title: "Arithmetic notes",
      locator: "passage:0",
      text: "Two plus two is four because addition combines quantities.",
      publisher: "Example Press",
      license_status: "permitted",
    },
  ],
  rubric_version: 1,
  evaluator_version: "deterministic-rubriclens-v1",
  submitted_at: "2026-01-01T00:05:00Z",
  attempt_score: 5,
  attempt_machine_score: 6,
  attempt_max_score: 8,
  review_state: "pending",
};

const accepted: ReviewDetail = {
  ...pending,
  review_status: "accepted",
  review_revision: 1,
  reviewed_at: "2026-01-01T00:10:00Z",
  review_history: [
    {
      reviewer_id: "u3",
      reviewer_display_name: "Professor Reviewer",
      decision: "accept",
      previous_points: 2,
      points: 2,
      feedback: "The reasoning is sound.",
      reason: "Checked the cited evidence.",
      created_at: "2026-01-01T00:10:00Z",
    },
  ],
  review_state: "pending",
};

function renderDetail() {
  return render(
    <MemoryRouter initialEntries={["/assessments/review/cr1"]}>
      <ToastProvider>
        <Routes>
          <Route path="/assessments/review/:reviewId" element={<ReviewDetailPage />} />
        </Routes>
      </ToastProvider>
    </MemoryRouter>,
  );
}

describe("ReviewDetailPage", () => {
  beforeEach(() => {
    getReview.mockReset();
    resolveReview.mockReset();
    getReview.mockResolvedValue(pending);
  });

  it("shows the response, machine result, evidence and empty history", async () => {
    renderDetail();

    expect(await screen.findByText(/It is 4 because/i)).toBeInTheDocument();
    expect(screen.getByText("2 / 4")).toBeInTheDocument();
    expect(screen.getByText(/reasoning is incomplete/i)).toBeInTheDocument();
    expect(screen.getByText(/Two plus two is four/i)).toBeInTheDocument();
    expect(screen.getByText("No human decision yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /accept result/i })).toBeInTheDocument();
  });

  it("accepts the machine result without changing its score", async () => {
    resolveReview.mockResolvedValue(accepted);
    const user = userEvent.setup();
    renderDetail();

    await user.click(await screen.findByRole("button", { name: /accept result/i }));

    await waitFor(() => expect(resolveReview).toHaveBeenCalledTimes(1));
    expect(resolveReview).toHaveBeenCalledWith(
      "cr1",
      expect.objectContaining({ decision: "accept", expected_revision: 0 }),
    );
    expect(await screen.findByText("This criterion has been reviewed")).toBeInTheDocument();
    expect(screen.getByText(/The reasoning is sound/)).toBeInTheDocument();
    expect(screen.getByText(/Professor Reviewer/)).toBeInTheDocument();
  });

  it("validates a corrected score against the criterion maximum", async () => {
    const user = userEvent.setup();
    renderDetail();

    await user.click(await screen.findByLabelText(/correct the score/i));
    await user.type(screen.getByLabelText(/corrected score/i), "99");
    await user.click(screen.getByRole("button", { name: /save correction/i }));

    expect(await screen.findByText("Score must be between 0 and 4.")).toBeInTheDocument();
    expect(resolveReview).not.toHaveBeenCalled();
  });

  it("records a valid correction with the human score", async () => {
    resolveReview.mockResolvedValue({ ...accepted, review_status: "corrected" });
    const user = userEvent.setup();
    renderDetail();

    await user.click(await screen.findByLabelText(/correct the score/i));
    await user.type(screen.getByLabelText(/corrected score/i), "1");
    await user.click(screen.getByRole("button", { name: /save correction/i }));

    await waitFor(() => expect(resolveReview).toHaveBeenCalledTimes(1));
    expect(resolveReview).toHaveBeenCalledWith(
      "cr1",
      expect.objectContaining({ decision: "correct", score: 1, expected_revision: 0 }),
    );
  });

  it("reports a concurrent decision as a conflict and reloads the item", async () => {
    resolveReview.mockRejectedValue(
      new ApiClientError("Another reviewer changed this item.", {
        status: 409,
        code: "conflict",
      }),
    );
    const user = userEvent.setup();
    renderDetail();

    await user.click(await screen.findByRole("button", { name: /accept result/i }));

    expect(
      await screen.findByText(/changed while you were reviewing it/i),
    ).toBeInTheDocument();
    await waitFor(() => expect(getReview).toHaveBeenCalledTimes(2));
  });

  it("hides the decision form once a human decision exists", async () => {
    getReview.mockResolvedValue(accepted);
    renderDetail();

    expect(await screen.findByText("This criterion has been reviewed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /accept result/i })).not.toBeInTheDocument();
    expect(screen.getByText(/The reasoning is sound/)).toBeInTheDocument();
  });
});
