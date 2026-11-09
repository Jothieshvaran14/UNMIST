/**
 * Human review queue: real queue rows, status filtering through the API, and
 * the empty state that explains why a learner sees nothing.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ReviewQueuePage } from "@/pages/ReviewQueuePage";
import * as api from "@/services/api";
import type { ReviewQueueItem } from "@/types/api";

vi.mock("@/services/api", () => ({
  listReviews: vi.fn(),
}));

const listReviews = vi.mocked(api.listReviews);

const emptyPage = { items: [], total: 0, limit: 20, offset: 0 };

const item: ReviewQueueItem = {
  id: "cr1",
  attempt_id: "a1",
  question_id: "q1",
  question_prompt: "What is 2 + 2?",
  topic_id: "t1",
  org_id: "o1",
  learner_id: "u2",
  learner_display_name: "Ada Learner",
  criterion_id: "analysis",
  criterion_description: "Explains the reasoning",
  criterion_max_points: 4,
  machine_points: 2,
  machine_explanation: "The phrase 'because' appears.",
  confidence: 0.55,
  review_status: "review",
  submitted_at: "2026-01-01T00:05:00Z",
  created_at: "2026-01-01T00:05:01Z",
  review_revision: 0,
  priority: "low_confidence",
};

function renderQueue() {
  return render(
    <MemoryRouter initialEntries={["/assessments/review"]}>
      <ReviewQueuePage />
    </MemoryRouter>,
  );
}

describe("ReviewQueuePage", () => {
  beforeEach(() => {
    listReviews.mockReset();
  });

  it("renders queue items with machine result and learner context", async () => {
    listReviews.mockResolvedValue({ items: [item], total: 1, limit: 20, offset: 0 });
    renderQueue();

    expect(await screen.findByText("What is 2 + 2?")).toBeInTheDocument();
    expect(screen.getByText("Explains the reasoning")).toBeInTheDocument();
    expect(screen.getByText("Ada Learner")).toBeInTheDocument();
    expect(screen.getByText("2 / 4")).toBeInTheDocument();
    expect(screen.getByText("low_confidence")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /review/i })).toHaveAttribute(
      "href",
      "/assessments/review/cr1",
    );
  });

  it("filters by status through the real API parameter", async () => {
    listReviews.mockResolvedValue({ items: [item], total: 1, limit: 20, offset: 0 });
    const user = userEvent.setup();
    renderQueue();

    await screen.findByText("What is 2 + 2?");
    await user.click(screen.getByRole("button", { name: /^resolved$/i }));

    await waitFor(() =>
      expect(listReviews).toHaveBeenLastCalledWith(
        expect.objectContaining({ status: "resolved", limit: 20, offset: 0 }),
        expect.anything(),
      ),
    );
  });

  it("explains an empty pending queue instead of showing a fake row", async () => {
    listReviews.mockResolvedValue(emptyPage);
    renderQueue();

    expect(await screen.findByText("Nothing is waiting for review")).toBeInTheDocument();
  });

  it("recovers from a failed load with a retry", async () => {
    listReviews.mockRejectedValueOnce(new Error("Network down")).mockResolvedValueOnce(emptyPage);
    const user = userEvent.setup();
    renderQueue();

    expect(await screen.findByText("Could not load this view")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /try again/i }));

    expect(await screen.findByText("Nothing is waiting for review")).toBeInTheDocument();
    expect(listReviews).toHaveBeenCalledTimes(2);
  });
});
