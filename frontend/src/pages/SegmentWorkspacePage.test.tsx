/**
 * Human-review regression tests for the segment workspace.
 *
 * A structural confirmation/correction is a real server mutation and is
 * explicitly *not* a judgment about answer correctness. These tests pin that
 * the two actions call the endpoint with the right payload and that the UI
 * reflects only what the server confirmed.
 */

import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SegmentWorkspacePage } from "@/pages/SegmentWorkspacePage";
import { ToastProvider } from "@/components/ui";
import * as api from "@/services/api";
import type { DocumentSegment, SegmentReviewResponse, SourceDocument } from "@/types/api";

vi.mock("@/services/api", () => ({
  getDocument: vi.fn(),
  listSegments: vi.fn(),
  reviewSegment: vi.fn(),
}));

const getDocument = vi.mocked(api.getDocument);
const listSegments = vi.mocked(api.listSegments);
const reviewSegment = vi.mocked(api.reviewSegment);

const document: SourceDocument = {
  id: "doc-1",
  owner_user_id: "u1",
  org_id: null,
  original_filename: "worksheet.pdf",
  media_type: "application/pdf",
  content_hash: "hash",
  size_bytes: 1024,
  page_count: 1,
  processing_state: "completed",
  error_category: null,
  error_detail: null,
  last_job_id: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

const segment: DocumentSegment = {
  id: "seg-1",
  document_id: "doc-1",
  parent_id: null,
  segment_type: "question",
  label: "Q1",
  start_page: 1,
  end_page: 1,
  reading_order: 1,
  bbox_left: 0,
  bbox_top: 0,
  bbox_width: 100,
  bbox_height: 20,
  text: "What is 2 + 2?",
  effective_text: null,
  corrected_text: null,
  uncertainty: "none",
  algorithm: "layout",
  algorithm_version: "1",
  review_status: "pending",
  reviewed_by: null,
  reviewed_at: null,
  region_count: 1,
  region_refs: [
    {
      region_id: "r1",
      page_number: 1,
      position: 0,
      bbox_left: 0,
      bbox_top: 0,
      bbox_width: 100,
      bbox_height: 20,
      text: "What is 2 + 2?",
      review_status: "pending",
    },
  ],
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

function renderWorkspace() {
  return render(
    <MemoryRouter initialEntries={["/documents/doc-1/segments"]}>
      <ToastProvider>
        <Routes>
          <Route path="/documents/:documentId/segments" element={<SegmentWorkspacePage />} />
        </Routes>
      </ToastProvider>
    </MemoryRouter>,
  );
}

describe("SegmentWorkspacePage", () => {
  beforeEach(() => {
    getDocument.mockReset();
    listSegments.mockReset();
    reviewSegment.mockReset();

    getDocument.mockResolvedValue(document);
    listSegments.mockResolvedValue({ items: [segment], total: 1, limit: 200, offset: 0 });
  });

  it("confirms a segment and shows only the server-confirmed revision", async () => {
    const response: SegmentReviewResponse = {
      segment_id: "seg-1",
      revision: 2,
      review_status: "confirmed",
      effective_text: "What is 2 + 2?",
      reviewed_at: "2026-01-01T00:10:00Z",
    };
    reviewSegment.mockResolvedValue(response);

    const user = userEvent.setup();
    renderWorkspace();

    // Selection is explicit here so the test does not depend on the
    // auto-select-first-segment convenience.
    await user.click(await screen.findByText("Q1"));
    await user.click(await screen.findByRole("button", { name: /confirm structure/i }));
    expect(await screen.findByText("Confirm this structure?")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /record confirmation/i }));

    expect(await screen.findByText("Server confirmed the review")).toBeInTheDocument();
    expect(screen.getAllByText(/Revision 2/).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Confirmed").length).toBeGreaterThan(0);
    expect(reviewSegment).toHaveBeenCalledWith("doc-1", "seg-1", { action: "confirm" });
  });

  it("submits a correction with the replacement text", async () => {
    const response: SegmentReviewResponse = {
      segment_id: "seg-1",
      revision: 3,
      review_status: "corrected",
      effective_text: "What is two plus two?",
      reviewed_at: "2026-01-01T00:12:00Z",
    };
    reviewSegment.mockResolvedValue(response);

    const user = userEvent.setup();
    renderWorkspace();

    await user.click(await screen.findByText("Q1"));
    await user.click(await screen.findByRole("button", { name: /correct text/i }));
    const textarea = await screen.findByLabelText(/corrected text/i);
    fireEvent.change(textarea, { target: { value: "What is two plus two?" } });
    expect(textarea).toHaveValue("What is two plus two?");
    await user.click(screen.getByRole("button", { name: /submit correction/i }));

    expect(await screen.findByText("Server confirmed the review")).toBeInTheDocument();
    expect(screen.getAllByText(/Revision 3/).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Corrected").length).toBeGreaterThan(0);
    expect(reviewSegment).toHaveBeenCalledWith("doc-1", "seg-1", {
      action: "correct",
      corrected_text: "What is two plus two?",
    });
  });
});
