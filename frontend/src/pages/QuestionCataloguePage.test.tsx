/**
 * Question catalogue behaviour: real list rendering, empty state, and a
 * recoverable error. The catalogue payload by contract carries no answer key,
 * so these tests never assert that a reference answer appears here.
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { QuestionCataloguePage } from "@/pages/QuestionCataloguePage";
import * as api from "@/services/api";

vi.mock("@/services/api", () => ({
  listQuestions: vi.fn(),
}));

const listQuestions = vi.mocked(api.listQuestions);

function renderCatalogue(initialEntry = "/questions") {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <QuestionCataloguePage />
    </MemoryRouter>,
  );
}

const emptyPage = { items: [], total: 0, limit: 20, offset: 0 };

describe("QuestionCataloguePage", () => {
  beforeEach(() => {
    listQuestions.mockReset();
  });

  it("renders the questions the server returned", async () => {
    listQuestions.mockResolvedValue({
      items: [
        {
          id: "q1",
          topic_id: "t1",
          objective_id: null,
          version: 1,
          prompt: "What is 2 + 2? Explain how you know.",
          question_type: "short_answer",
          created_at: "2026-01-01T00:00:00Z",
          rubric_count: 1,
          latest_rubric_version: 1,
        },
      ],
      total: 1,
      limit: 20,
      offset: 0,
    });

    renderCatalogue();

    expect(await screen.findByText("What is 2 + 2? Explain how you know.")).toBeInTheDocument();
    expect(screen.getByText("Questions (1)")).toBeInTheDocument();
  });

  it("states that the catalogue is empty instead of inventing entries", async () => {
    listQuestions.mockResolvedValue(emptyPage);

    renderCatalogue();

    expect(await screen.findByText("No questions available")).toBeInTheDocument();
  });

  it("shows an error and retries the same request", async () => {
    listQuestions.mockRejectedValueOnce(new Error("Network down")).mockResolvedValueOnce(emptyPage);

    const user = userEvent.setup();
    renderCatalogue();

    expect(await screen.findByText("Could not load this view")).toBeInTheDocument();
    expect(screen.getByText("Network down")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /try again/i }));

    expect(await screen.findByText("No questions available")).toBeInTheDocument();
    expect(listQuestions).toHaveBeenCalledTimes(2);
  });
});
