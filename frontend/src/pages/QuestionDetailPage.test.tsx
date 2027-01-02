/**
 * The knowledge-to-assessment journey at the component level.
 *
 * These tests use the real page component and a mocked API module. They pin:
 *   - learner redaction (answer key and rubric checks never render);
 *   - an attempt is created then graded through the two real endpoints;
 *   - persisted criterion results and their evidence spans render;
 *   - a question without a rubric cannot be attempted.
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { QuestionDetailPage } from "@/pages/QuestionDetailPage";
import { ToastProvider } from "@/components/ui";
import * as api from "@/services/api";
import type { Attempt, Question, Rubric } from "@/types/api";

vi.mock("@/services/api", () => ({
  getQuestion: vi.fn(),
  getTopic: vi.fn(),
  listRubrics: vi.fn(),
  listAttempts: vi.fn(),
  createAttempt: vi.fn(),
  submitAttempt: vi.fn(),
  getAttempt: vi.fn(),
}));

const getQuestion = vi.mocked(api.getQuestion);
const getTopic = vi.mocked(api.getTopic);
const listRubrics = vi.mocked(api.listRubrics);
const listAttempts = vi.mocked(api.listAttempts);
const createAttempt = vi.mocked(api.createAttempt);
const submitAttempt = vi.mocked(api.submitAttempt);

const question: Question = {
  id: "q1",
  topic_id: "t1",
  objective_id: null,
  concept_id: null,
  concept_name: null,
  version: 1,
  prompt: "What is 2 + 2? Explain how you know.",
  question_type: "short_answer",
  created_at: "2026-01-01T00:00:00Z",
  reference_answer: "SECRET-REFERENCE-ANSWER",
  checks: [{ kind: "numeric", expected: 4 }],
  reference_visible: false,
  rubric_count: 1,
  latest_rubric_version: 1,
};

const topic = {
  id: "t1",
  name: "Arithmetic foundations",
  slug: "arithmetic-foundations",
  description: null,
  org_id: null,
  is_public: false,
  created_at: "2026-01-01T00:00:00Z",
  created_by: null,
};

const rubric: Rubric = {
  id: "r1",
  question_id: "q1",
  version: 1,
  checks_visible: false,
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
    {
      id: "method",
      description: "Explains the reasoning with both operands",
      max_points: 1,
      check: { kind: "contains_all", all: ["add", "two"] },
      partial_credit: true,
      acceptable_alternatives: [],
    },
  ],
};

const emptyAttempts = { items: [], total: 0, limit: 20, offset: 0 };

const gradedAttempt: Attempt = {
  id: "a1",
  question_id: "q1",
  status: "graded",
  score: 3,
  max_score: 3,
  rubric_version: 1,
  evaluator_version: "deterministic-rubriclens-v1",
  submitted_at: "2026-01-01T00:05:00Z",
  machine_score: 3,
  review_state: "none",
  criterion_results: [
    {
      criterion_id: "answer",
      criterion_description: "States the correct sum",
      points: 2,
      max_points: 2,
      evidence_spans: [{ start: 6, end: 7, text: "4" }],
      explanation: "Closest value 4.0 vs expected 4",
      confidence: 0.9,
      review_status: "auto",
      final_points: null,
      review_decision: null,
      review_feedback: null,
      review_reason: null,
      review_revision: 0,
      reviewed_at: null,
    },
    {
      criterion_id: "method",
      criterion_description: "Explains the reasoning with both operands",
      points: 1,
      max_points: 1,
      evidence_spans: [
        { start: 30, end: 33, text: "add" },
        { start: 14, end: 17, text: "two" },
      ],
      explanation: "All required elements present",
      confidence: 1,
      review_status: "auto",
      final_points: null,
      review_decision: null,
      review_feedback: null,
      review_reason: null,
      review_revision: 0,
      reviewed_at: null,
    },
  ],
};

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/questions/q1"]}>
      <ToastProvider>
        <Routes>
          <Route path="/questions/:questionId" element={<QuestionDetailPage />} />
        </Routes>
      </ToastProvider>
    </MemoryRouter>,
  );
}

describe("QuestionDetailPage", () => {
  beforeEach(() => {
    getQuestion.mockReset();
    getTopic.mockReset();
    listRubrics.mockReset();
    listAttempts.mockReset();
    createAttempt.mockReset();
    submitAttempt.mockReset();

    getQuestion.mockResolvedValue(question);
    getTopic.mockResolvedValue(topic);
    listRubrics.mockResolvedValue([rubric]);
    listAttempts.mockResolvedValue(emptyAttempts);
  });

  it("names the concept a question counts toward, or says there is none", async () => {
    const { unmount } = renderPage();
    expect(
      await screen.findByText("Not linked. Attempts do not update mastery."),
    ).toBeInTheDocument();
    unmount();

    getQuestion.mockResolvedValue({ ...question, concept_id: "c1", concept_name: "Addition" });
    renderPage();
    expect(await screen.findByText("Addition")).toBeInTheDocument();
  });

  it("withholds the answer key and grading checks from a learner", async () => {
    renderPage();

    expect(await screen.findByText("Grading key hidden")).toBeInTheDocument();
    expect(screen.getByText("checks redacted")).toBeInTheDocument();
    expect(screen.getByText("States the correct sum")).toBeInTheDocument();
    expect(screen.getByText("Explains the reasoning with both operands")).toBeInTheDocument();

    // Neither the reference answer nor the check definition may leak into the DOM.
    expect(screen.queryByText("SECRET-REFERENCE-ANSWER")).not.toBeInTheDocument();
    expect(screen.queryByText(/"expected"/)).not.toBeInTheDocument();
  });

  it("creates an attempt, submits it, and renders persisted criterion results", async () => {
    createAttempt.mockResolvedValue({
      ...gradedAttempt,
      status: "in_progress",
      score: 0,
      submitted_at: null,
      criterion_results: [],
    });
    submitAttempt.mockResolvedValue(gradedAttempt);
    listAttempts
      .mockResolvedValueOnce(emptyAttempts)
      .mockResolvedValueOnce({
        items: [
          {
            id: "a1",
            question_id: "q1",
            status: "graded",
            score: 3,
            max_score: 3,
            rubric_version: 1,
            evaluator_version: "deterministic-rubriclens-v1",
            submitted_at: "2026-01-01T00:05:00Z",
            created_at: "2026-01-01T00:00:00Z",
            review_state: "none",
          },
        ],
        total: 1,
        limit: 20,
        offset: 0,
      });

    const user = userEvent.setup();
    renderPage();

    const answer = "It is 4, because two and two add to four.";
    const textarea = await screen.findByLabelText(/response/i);
    await user.type(textarea, answer);
    await user.click(screen.getByRole("button", { name: /submit for grading/i }));

    expect(await screen.findByText("Criterion results")).toBeInTheDocument();
    expect(screen.getByText("3 / 3")).toBeInTheDocument();
    expect(screen.getByText(/“4”/)).toBeInTheDocument();
    expect(screen.getByText(/“add”/)).toBeInTheDocument();
    expect(screen.getByText(/“two”/)).toBeInTheDocument();

    expect(createAttempt).toHaveBeenCalledWith({ question_id: "q1" });
    expect(submitAttempt).toHaveBeenCalledWith("a1", answer);
    expect(listAttempts).toHaveBeenCalledTimes(2);
  });

  it("disables the attempt when the question has no rubric", async () => {
    listRubrics.mockResolvedValue([]);

    renderPage();

    expect(await screen.findByText("No rubric yet")).toBeInTheDocument();
    expect(screen.getByText("Attempt disabled")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /submit for grading/i })).toBeDisabled();
    expect(createAttempt).not.toHaveBeenCalled();
  });

  it("shows author actions only when the server marks the grading key visible", async () => {
    getQuestion.mockResolvedValue({
      ...question,
      reference_visible: true,
      reference_answer: "4",
    });

    renderPage();

    expect(await screen.findByRole("link", { name: /edit question/i })).toHaveAttribute(
      "href",
      "/questions/q1/edit",
    );
    expect(screen.getByRole("link", { name: /edit rubric/i })).toHaveAttribute(
      "href",
      "/questions/q1/rubrics/r1/edit",
    );
    expect(screen.getByRole("link", { name: /review queue/i })).toHaveAttribute(
      "href",
      "/assessments/review",
    );
  });

  it("displays the human score as effective while preserving the machine score", async () => {
    const reviewed: Attempt = {
      ...gradedAttempt,
      score: 2,
      review_state: "resolved",
      criterion_results: [
        {
          ...gradedAttempt.criterion_results[0],
          points: 2,
          final_points: 1,
          review_status: "corrected",
          review_feedback: "The explanation is incomplete.",
        },
        gradedAttempt.criterion_results[1],
      ],
    };
    createAttempt.mockResolvedValue({
      ...reviewed,
      status: "in_progress",
      score: 0,
      submitted_at: null,
      criterion_results: [],
    });
    submitAttempt.mockResolvedValue(reviewed);

    const user = userEvent.setup();
    renderPage();

    const textarea = await screen.findByLabelText(/response/i);
    await user.type(textarea, "It is 4.");
    await user.click(screen.getByRole("button", { name: /submit for grading/i }));

    expect(await screen.findByText("1 / 2")).toBeInTheDocument();
    expect(screen.getByText("machine 2")).toBeInTheDocument();
    expect(screen.getByText(/The explanation is incomplete/i)).toBeInTheDocument();
  });
});
