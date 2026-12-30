/**
 * Portfolio entry form: a learner cannot present their own entry as assessed.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ToastProvider } from "@/components/ui";
import { PortfolioPage } from "@/pages/PortfolioPage";
import * as api from "@/services/api";

vi.mock("@/services/api", () => ({
  getPortfolioSettings: vi.fn(),
  listPortfolioItems: vi.fn(),
  createPortfolioItem: vi.fn(),
  updatePortfolioSettings: vi.fn(),
}));

const createPortfolioItem = vi.mocked(api.createPortfolioItem);

describe("PortfolioPage", () => {
  beforeEach(() => {
    vi.mocked(api.getPortfolioSettings).mockResolvedValue({
      public_id: "p1",
      is_public: false,
      headline: null,
      bio: null,
      show_assessed_only: true,
      published_at: null,
    });
    vi.mocked(api.listPortfolioItems).mockResolvedValue([]);
    createPortfolioItem.mockReset();
    createPortfolioItem.mockResolvedValue({
      id: "i1",
      item_type: "concept",
      title: "Algebra",
      evidence_summary: null,
      is_self_reported: true,
      visibility: "private",
      score: null,
      max_score: null,
    });
  });

  it("does not offer a choice about whether an entry is self-reported", async () => {
    const user = userEvent.setup();
    render(
      <ToastProvider>
        <PortfolioPage />
      </ToastProvider>,
    );

    await user.type(await screen.findByLabelText(/^title/i), "Algebra");
    expect(screen.queryByRole("checkbox", { name: /^self-reported$/i })).toBeNull();
    expect(screen.getByText(/entries you add are labelled self-reported/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /add entry/i }));
    await waitFor(() => expect(createPortfolioItem).toHaveBeenCalledTimes(1));
    expect(createPortfolioItem.mock.calls[0]?.[0]).not.toHaveProperty("is_self_reported");
  });
});
