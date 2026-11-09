/**
 * Rubric catalogue: real list rendering, server-side search, and the
 * authoring-scoped empty state. The catalogue never invents rubric rows.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { RubricCataloguePage } from "@/pages/RubricCataloguePage";
import * as api from "@/services/api";
import type { RubricSummary } from "@/types/api";

vi.mock("@/services/api", () => ({
  listRubricCatalogue: vi.fn(),
}));

const listRubricCatalogue = vi.mocked(api.listRubricCatalogue);

const emptyPage = { items: [], total: 0, limit: 20, offset: 0 };

const summary: RubricSummary = {
  id: "r1",
  question_id: "q1",
  question_prompt: "What is 2 + 2?",
  topic_id: "t1",
  version: 2,
  criterion_count: 3,
  total_points: 8,
  checks_visible: true,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-02T00:00:00Z",
};

function renderCatalogue() {
  return render(
    <MemoryRouter initialEntries={["/rubrics"]}>
      <RubricCataloguePage />
    </MemoryRouter>,
  );
}

describe("RubricCataloguePage", () => {
  beforeEach(() => {
    listRubricCatalogue.mockReset();
  });

  it("renders the current rubric versions returned by the server", async () => {
    listRubricCatalogue.mockResolvedValue({ items: [summary], total: 1, limit: 20, offset: 0 });
    renderCatalogue();

    expect(await screen.findByText("What is 2 + 2?")).toBeInTheDocument();
    expect(screen.getByText("v2")).toBeInTheDocument();
    expect(screen.getByText("Rubrics (1)")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /edit/i })).toHaveAttribute(
      "href",
      "/questions/q1/rubrics/r1/edit",
    );
  });

  it("searches through the real server-side parameter", async () => {
    listRubricCatalogue.mockResolvedValue({ items: [summary], total: 1, limit: 20, offset: 0 });
    const user = userEvent.setup();
    renderCatalogue();

    await screen.findByText("What is 2 + 2?");
    await user.type(screen.getByLabelText(/search rubrics/i), "arithmetic");
    await user.click(screen.getByRole("button", { name: /^search$/i }));

    await waitFor(() =>
      expect(listRubricCatalogue).toHaveBeenLastCalledWith(
        expect.objectContaining({ search: "arithmetic", limit: 20, offset: 0 }),
        expect.anything(),
      ),
    );
  });

  it("states the authoring-scoped empty state instead of inventing rows", async () => {
    listRubricCatalogue.mockResolvedValue(emptyPage);
    renderCatalogue();

    expect(await screen.findByText("No authorable rubrics")).toBeInTheDocument();
  });
});
