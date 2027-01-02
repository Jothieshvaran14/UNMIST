/** A diagnosis leads to the question it suggests, and claims no more than the server did. */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { LearnTracePage } from "@/pages/LearnTracePage";
import * as api from "@/services/api";
import type { Diagnosis, LearnerProfile } from "@/types/api";

vi.mock("@/services/api", () => ({ getMyProfile: vi.fn(), runDiagnosis: vi.fn() }));

const diagnosis: Diagnosis = {
  id: "diagnosis-1",
  concept_id: "c1",
  status: "awaiting_response",
  hypotheses: [],
  selected_question_id: "question-1",
  conclusion: "No gap can be named yet.",
  evidence_summary: null,
  created_at: "2027-01-01T00:00:00Z",
};

async function run(result: Partial<Diagnosis>) {
  vi.mocked(api.runDiagnosis).mockResolvedValue({ ...diagnosis, ...result });
  const user = userEvent.setup();
  render(
    <MemoryRouter>
      <LearnTracePage />
    </MemoryRouter>,
  );
  await user.click(await screen.findByRole("button", { name: /decorators/i }));
  await user.click(screen.getByRole("button", { name: /run diagnosis/i }));
}

describe("LearnTracePage", () => {
  beforeEach(() => {
    vi.mocked(api.getMyProfile).mockResolvedValue({
      mastery: [
        {
          concept_id: "c1",
          canonical_name: "Decorators",
          topic_id: "t1",
          mastery_probability: 0.2,
          evidence_count: 2,
          state: "failing",
          model_version: "bkt-provisional-v1",
          last_activity_at: null,
        },
      ],
      prerequisite_gaps: [],
      diagnoses: [],
    } as unknown as LearnerProfile);
  });

  it("links to the suggested question", async () => {
    await run({});
    expect(await screen.findByRole("link", { name: /answer the next question/i })).toHaveAttribute(
      "href",
      "/questions/question-1",
    );
  });

  it("offers no question when there is none", async () => {
    await run({ status: "insufficient_evidence", selected_question_id: null });
    expect(await screen.findByText(/no gap asserted/i)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /answer the next/i })).not.toBeInTheDocument();
  });
});
