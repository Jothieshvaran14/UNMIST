/**
 * Rubric authoring workspace.
 *
 * Pins ordered criterion editing, client validation, duplicate-id rejection,
 * and immutable versioning: an edit submits the loaded version as the
 * optimistic concurrency token and asks the backend for a new version.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { RubricEditorPage } from "@/pages/RubricEditorPage";
import { ToastProvider } from "@/components/ui";
import * as api from "@/services/api";
import type { Question, Rubric } from "@/types/api";

vi.mock("@/services/api", () => ({
  getQuestion: vi.fn(),
  getRubric: vi.fn(),
  createRubric: vi.fn(),
  updateRubric: vi.fn(),
}));

const getQuestion = vi.mocked(api.getQuestion);
const getRubric = vi.mocked(api.getRubric);
const createRubric = vi.mocked(api.createRubric);
const updateRubric = vi.mocked(api.updateRubric);

const question: Question = {
  id: "q1",
  topic_id: "t1",
  objective_id: null,
  concept_id: null,
  concept_name: null,
  version: 1,
  prompt: "What is 2 + 2?",
  question_type: "short_answer",
  created_at: "2026-01-01T00:00:00Z",
  rubric_count: 0,
  latest_rubric_version: null,
  reference_answer: "4",
  checks: [],
  reference_visible: true,
};

const rubric: Rubric = {
  id: "r1",
  question_id: "q1",
  version: 2,
  checks_visible: true,
  created_at: "2026-01-01T00:00:00Z",
  criteria: [
    {
      id: "answer",
      description: "States the correct sum",
      max_points: 2,
      check: { kind: "numeric", expected: 4 },
      partial_credit: false,
      acceptable_alternatives: ["4", "four"],
    },
  ],
};

function renderAt(entry: string) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <ToastProvider>
        <Routes>
          <Route path="/questions/:questionId/rubrics/new" element={<RubricEditorPage />} />
          <Route
            path="/questions/:questionId/rubrics/:rubricId/edit"
            element={<RubricEditorPage />}
          />
          <Route path="/questions/:questionId" element={<div>Question marker</div>} />
        </Routes>
      </ToastProvider>
    </MemoryRouter>,
  );
}

describe("RubricEditorPage", () => {
  beforeEach(() => {
    getQuestion.mockReset();
    getRubric.mockReset();
    createRubric.mockReset();
    updateRubric.mockReset();
    getQuestion.mockResolvedValue(question);
  });

  it("validates criterion id, description and points before saving", async () => {
    const user = userEvent.setup();
    renderAt("/questions/q1/rubrics/new");

    await user.click(await screen.findByRole("button", { name: /create rubric/i }));

    expect(await screen.findByText("Give this criterion a stable id.")).toBeInTheDocument();
    expect(screen.getByText("Describe what this criterion checks.")).toBeInTheDocument();
    expect(createRubric).not.toHaveBeenCalled();
  });

  it("creates a rubric with the existing criterion fields only", async () => {
    createRubric.mockResolvedValue({ ...rubric, version: 1 });
    const user = userEvent.setup();
    renderAt("/questions/q1/rubrics/new");

    await user.type(await screen.findByLabelText(/criterion id/i), "answer");
    await user.type(screen.getByLabelText(/description/i), "States the correct sum");
    await user.click(screen.getByRole("button", { name: /create rubric/i }));

    await waitFor(() => expect(createRubric).toHaveBeenCalledTimes(1));
    expect(createRubric).toHaveBeenCalledWith("q1", {
      criteria: [
        {
          id: "answer",
          description: "States the correct sum",
          max_points: 1,
          check: {},
          partial_credit: false,
          acceptable_alternatives: [],
        },
      ],
    });
    expect(await screen.findByText("Question marker")).toBeInTheDocument();
  });

  it("rejects duplicate criterion ids before calling the API", async () => {
    const user = userEvent.setup();
    renderAt("/questions/q1/rubrics/new");

    await user.type(await screen.findByLabelText(/criterion id/i), "same");
    await user.type(screen.getByLabelText(/description/i), "First");
    await user.click(screen.getByRole("button", { name: /add criterion/i }));

    const ids = await screen.findAllByLabelText(/criterion id/i);
    const descriptions = screen.getAllByLabelText(/description/i);
    await user.type(ids[1], "same");
    await user.type(descriptions[1], "Second");
    await user.click(screen.getByRole("button", { name: /create rubric/i }));

    expect(await screen.findByText("Criterion ids must be unique within a rubric.")).toBeInTheDocument();
    expect(createRubric).not.toHaveBeenCalled();
  });

  it("edits by asking the backend for a new version, not by mutating the old one", async () => {
    getRubric.mockResolvedValue(rubric);
    updateRubric.mockResolvedValue({ ...rubric, id: "r2", version: 3 });
    const user = userEvent.setup();
    renderAt("/questions/q1/rubrics/r1/edit");

    await waitFor(() =>
      expect(screen.getByLabelText(/description/i)).toHaveValue("States the correct sum"),
    );
    const description = screen.getByLabelText(/description/i);
    await user.clear(description);
    await user.type(description, "States the sum with units");
    await user.click(screen.getByRole("button", { name: /save as new version/i }));

    await waitFor(() => expect(updateRubric).toHaveBeenCalledTimes(1));
    expect(updateRubric).toHaveBeenCalledWith(
      "q1",
      "r1",
      expect.objectContaining({
        expected_version: 2,
        criteria: [
          expect.objectContaining({
            id: "answer",
            description: "States the sum with units",
            max_points: 2,
          }),
        ],
      }),
    );
  });
});
