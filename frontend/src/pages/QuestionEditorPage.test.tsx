/**
 * Question authoring workspace.
 *
 * Pins client validation, duplicate-submit prevention, optimistic versioning,
 * authorization messaging and unsaved-change handling. The API is mocked, but
 * every request shape asserted here matches the real backend contract.
 */

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { QuestionEditorPage } from "@/pages/QuestionEditorPage";
import { ToastProvider } from "@/components/ui";
import * as api from "@/services/api";
import type { KnowledgeGraph, Question, Topic } from "@/types/api";

vi.mock("@/services/api", () => ({
  listTopics: vi.fn(),
  getKnowledgeGraph: vi.fn(),
  getQuestion: vi.fn(),
  createQuestion: vi.fn(),
  updateQuestion: vi.fn(),
}));

const listTopics = vi.mocked(api.listTopics);
const getKnowledgeGraph = vi.mocked(api.getKnowledgeGraph);
const getQuestion = vi.mocked(api.getQuestion);
const createQuestion = vi.mocked(api.createQuestion);
const updateQuestion = vi.mocked(api.updateQuestion);

const topic: Topic = {
  id: "t1",
  name: "Arithmetic foundations",
  slug: "arithmetic-foundations",
  description: null,
  org_id: null,
  is_public: false,
  created_at: "2026-01-01T00:00:00Z",
  created_by: "u1",
};

const question: Question = {
  id: "q1",
  topic_id: "t1",
  objective_id: null,
  concept_id: null,
  concept_name: null,
  version: 3,
  prompt: "What is 2 + 2?",
  question_type: "short_answer",
  created_at: "2026-01-01T00:00:00Z",
  rubric_count: 1,
  latest_rubric_version: 1,
  reference_answer: "4",
  checks: [{ kind: "numeric", expected: 4 }],
  reference_visible: true,
};

/** Only the node fields the picker reads. */
function graphOf(...concepts: Array<[id: string, name: string]>): KnowledgeGraph {
  return {
    nodes: concepts.map(([id, canonical_name]) => ({ id, canonical_name })),
  } as unknown as KnowledgeGraph;
}

function renderAt(entry: string) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <ToastProvider>
        <Routes>
          <Route path="/questions/new" element={<QuestionEditorPage />} />
          <Route path="/questions/:questionId/edit" element={<QuestionEditorPage />} />
          <Route path="/questions/:questionId" element={<div>Question detail marker</div>} />
          <Route path="/questions" element={<div>Catalogue marker</div>} />
        </Routes>
      </ToastProvider>
    </MemoryRouter>,
  );
}

describe("QuestionEditorPage", () => {
  beforeEach(() => {
    listTopics.mockReset();
    getKnowledgeGraph.mockReset();
    getKnowledgeGraph.mockResolvedValue(graphOf(["c1", "Addition"]));
    getQuestion.mockReset();
    createQuestion.mockReset();
    updateQuestion.mockReset();

    listTopics.mockResolvedValue({ items: [topic], total: 1, limit: 100, offset: 0 });
  });

  it("validates required fields before calling the API", async () => {
    const user = userEvent.setup();
    renderAt("/questions/new");

    await screen.findByRole("option", { name: "Arithmetic foundations" });
    await user.click(screen.getByRole("button", { name: /create question/i }));

    expect(await screen.findByText("Choose the topic this question belongs to.")).toBeInTheDocument();
    expect(screen.getByText("Write the question prompt.")).toBeInTheDocument();
    expect(createQuestion).not.toHaveBeenCalled();
  });

  it("creates a question with the existing fields and no invented ones", async () => {
    createQuestion.mockResolvedValue(question);
    const user = userEvent.setup();
    renderAt("/questions/new");

    await screen.findByRole("option", { name: "Arithmetic foundations" });
    await user.selectOptions(screen.getByLabelText(/^topic/i), "t1");
    await user.type(screen.getByLabelText(/prompt/i), "What is 2 + 2?");
    await user.type(screen.getByLabelText(/reference answer/i), "4");
    await user.click(screen.getByRole("button", { name: /create question/i }));

    await waitFor(() => expect(createQuestion).toHaveBeenCalledTimes(1));
    expect(createQuestion).toHaveBeenCalledWith(
      expect.objectContaining({
        topic_id: "t1",
        prompt: "What is 2 + 2?",
        question_type: "short_answer",
        reference_answer: "4",
        checks: [],
      }),
    );
    expect(await screen.findByText("Question detail marker")).toBeInTheDocument();
  });

  it("prevents a duplicate submission while the first request is in flight", async () => {
    createQuestion.mockImplementation(() => new Promise(() => undefined));
    const user = userEvent.setup();
    renderAt("/questions/new");

    await screen.findByRole("option", { name: "Arithmetic foundations" });
    await user.selectOptions(screen.getByLabelText(/^topic/i), "t1");
    await user.type(screen.getByLabelText(/prompt/i), "What is 2 + 2?");
    await user.click(screen.getByRole("button", { name: /create question/i }));

    await waitFor(() => expect(createQuestion).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("button", { name: /saving/i }));
    expect(createQuestion).toHaveBeenCalledTimes(1);
  });

  it("edits with the loaded version as the optimistic concurrency token", async () => {
    getQuestion.mockResolvedValue(question);
    updateQuestion.mockResolvedValue({ ...question, version: 4, prompt: "What is 3 + 3?" });
    const user = userEvent.setup();
    renderAt("/questions/q1/edit");

    const prompt = await screen.findByLabelText(/prompt/i);
    expect(prompt).toHaveValue("What is 2 + 2?");
    await user.clear(prompt);
    await user.type(prompt, "What is 3 + 3?");
    await user.click(screen.getByRole("button", { name: /save changes/i }));

    await waitFor(() => expect(updateQuestion).toHaveBeenCalledTimes(1));
    expect(updateQuestion).toHaveBeenCalledWith(
      "q1",
      expect.objectContaining({
        expected_version: 3,
        prompt: "What is 3 + 3?",
        topic_id: "t1",
      }),
    );
  });

  it("shows an authorization message instead of the form when the key is withheld", async () => {
    getQuestion.mockResolvedValue({ ...question, reference_visible: false, reference_answer: null });
    renderAt("/questions/q1/edit");

    expect(await screen.findByText("Authoring access required")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /save changes/i })).not.toBeInTheDocument();
  });

  it("keeps the form when the author cancels an unsaved edit", async () => {
    getQuestion.mockResolvedValue(question);
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const user = userEvent.setup();
    renderAt("/questions/q1/edit");

    const prompt = await screen.findByLabelText(/prompt/i);
    await user.type(prompt, " More detail.");
    await user.click(screen.getAllByRole("button", { name: /^cancel$/i })[0]);

    expect(confirm).toHaveBeenCalled();
    expect(screen.queryByText("Question detail marker")).not.toBeInTheDocument();
    confirm.mockRestore();
  });

  it("links a new question to the chosen concept", async () => {
    createQuestion.mockResolvedValue(question);
    const user = userEvent.setup();
    renderAt("/questions/new");

    await screen.findByRole("option", { name: "Arithmetic foundations" });
    await user.selectOptions(screen.getByLabelText(/^topic/i), "t1");
    await screen.findByRole("option", { name: "Addition" });
    await user.selectOptions(screen.getByLabelText(/^concept/i), "c1");
    await user.type(screen.getByLabelText(/prompt/i), "What is 2 + 2?");
    await user.click(screen.getByRole("button", { name: /create question/i }));

    await waitFor(() =>
      expect(createQuestion).toHaveBeenCalledWith(
        expect.objectContaining({ concept_id: "c1" }),
      ),
    );
    expect(getKnowledgeGraph.mock.calls[0]?.[0]).toMatchObject({ topic_id: "t1" });
  });

  it("keeps the saved concept when the concept list cannot be loaded", async () => {
    getKnowledgeGraph.mockRejectedValue(new Error("offline"));
    getQuestion.mockResolvedValue({
      ...question,
      concept_id: "c1",
      concept_name: "Addition",
    });
    updateQuestion.mockResolvedValue(question);
    const user = userEvent.setup();
    renderAt("/questions/q1/edit");

    await user.type(await screen.findByLabelText(/prompt/i), " Explain.");
    expect(await screen.findByText(/concepts could not be loaded/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^concept/i)).toHaveValue("c1");
    await user.click(screen.getByRole("button", { name: /save changes/i }));

    await waitFor(() =>
      expect(updateQuestion).toHaveBeenCalledWith(
        "q1",
        expect.objectContaining({ concept_id: "c1" }),
      ),
    );
  });

  it("clears the concept when the topic changes", async () => {
    listTopics.mockResolvedValue({
      items: [topic, { ...topic, id: "t2", name: "Geometry" }],
      total: 2,
      limit: 100,
      offset: 0,
    });
    getQuestion.mockResolvedValue({
      ...question,
      concept_id: "c1",
      concept_name: "Addition",
    });
    const user = userEvent.setup();
    renderAt("/questions/q1/edit");

    await screen.findByRole("option", { name: "Addition" });
    getKnowledgeGraph.mockResolvedValue(graphOf());
    await user.selectOptions(screen.getByLabelText(/^topic/i), "t2");

    expect(screen.getByLabelText(/^concept/i)).toHaveValue("");
    expect(await screen.findByText(/has no concepts yet/i)).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "Addition" })).not.toBeInTheDocument();
  });
});
