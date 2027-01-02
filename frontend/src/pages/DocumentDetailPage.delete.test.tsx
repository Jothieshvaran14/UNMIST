/**
 * Deletion honesty regression.
 *
 * The Phase C decision: a `202 Accepted` means deletion was *scheduled*, not
 * finished. Completion is only claimed once the server stops serving the
 * document (reads return 404). These tests pin both halves of that rule.
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DocumentDetailPage } from "@/pages/DocumentDetailPage";
import { ToastProvider } from "@/components/ui";
import { ApiClientError } from "@/services/http";
import * as api from "@/services/api";
import type {
  DocumentProcessingStatus,
  SegmentationStatus,
  SourceDocument,
} from "@/types/api";

vi.mock("@/services/api", () => ({
  getDocument: vi.fn(),
  getProcessingStatus: vi.fn(),
  getSegmentationStatus: vi.fn(),
  listRegions: vi.fn(),
  listSegments: vi.fn(),
  deleteDocument: vi.fn(),
  requestOcr: vi.fn(),
  requestSegmentation: vi.fn(),
}));

const getDocument = vi.mocked(api.getDocument);
const getProcessingStatus = vi.mocked(api.getProcessingStatus);
const getSegmentationStatus = vi.mocked(api.getSegmentationStatus);
const listRegions = vi.mocked(api.listRegions);
const deleteDocument = vi.mocked(api.deleteDocument);

const document: SourceDocument = {
  id: "doc-1",
  owner_user_id: "u1",
  org_id: null,
  original_filename: "worksheet.pdf",
  media_type: "application/pdf",
  content_hash: "hash",
  size_bytes: 1024,
  page_count: 1,
  processing_state: "preprocessed",
  error_category: null,
  error_detail: null,
  last_job_id: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

const processing: DocumentProcessingStatus = {
  id: "doc-1",
  processing_state: "preprocessed",
  page_count: 1,
  pages_processed: 1,
  artifacts_ready: true,
  retry_available: false,
  error_category: null,
  error_detail: null,
  last_job_id: null,
};

const segmentation: SegmentationStatus = {
  id: "doc-1",
  segmentation_status: "not_run",
  segmentation_version: null,
  segmentation_error_category: null,
  segmentation_error_detail: null,
  last_segment_job_id: null,
  segmentation_run: 0,
  segment_available: false,
  total_segments: 0,
  pending_review: 0,
  reviewed: 0,
};

function renderDetail() {
  return render(
    <MemoryRouter initialEntries={["/documents/doc-1"]}>
      <ToastProvider>
        <Routes>
          <Route path="/documents/:documentId" element={<DocumentDetailPage />} />
          <Route path="/documents" element={<div>Documents page</div>} />
        </Routes>
      </ToastProvider>
    </MemoryRouter>,
  );
}

describe("DocumentDetailPage deletion", () => {
  beforeEach(() => {
    getDocument.mockReset();
    getProcessingStatus.mockReset();
    getSegmentationStatus.mockReset();
    listRegions.mockReset();
    deleteDocument.mockReset();

    getDocument.mockResolvedValue(document);
    getProcessingStatus.mockResolvedValue(processing);
    getSegmentationStatus.mockResolvedValue(segmentation);
    listRegions.mockResolvedValue({ items: [], total: 0, limit: 60, offset: 0 });
  });

  it("does not claim completion on the 202 alone", async () => {
    deleteDocument.mockResolvedValue(processing);

    const user = userEvent.setup();
    renderDetail();

    await user.click(await screen.findByRole("button", { name: /^delete$/i }));
    await user.click(await screen.findByRole("button", { name: /delete document/i }));

    expect(await screen.findByText("Deletion in progress")).toBeInTheDocument();
    expect(screen.queryByText("Document deleted")).not.toBeInTheDocument();
    expect(screen.queryByText("Documents page")).not.toBeInTheDocument();
    // A second deletion cannot be started while the first is unconfirmed.
    expect(screen.getByRole("button", { name: /^delete$/i })).toBeDisabled();
  });

  it("confirms and navigates only after reads return 404", async () => {
    let purged = false;
    getDocument.mockImplementation(() =>
      purged
        ? Promise.reject(
            new ApiClientError("That item could not be found.", {
              status: 404,
              code: "not_found",
            }),
          )
        : Promise.resolve(document),
    );
    deleteDocument.mockImplementation(async () => {
      purged = true;
      return processing;
    });

    const user = userEvent.setup();
    renderDetail();

    await user.click(await screen.findByRole("button", { name: /^delete$/i }));
    await user.click(await screen.findByRole("button", { name: /delete document/i }));

    expect(await screen.findByText("Documents page")).toBeInTheDocument();
    expect(screen.getByText("Document deleted")).toBeInTheDocument();
  });

  it("lets a deletion that gave up be requested again", async () => {
    const pending = { ...document, processing_state: "deletion_pending" };
    getDocument.mockResolvedValue(pending);
    getProcessingStatus.mockResolvedValue({
      ...processing,
      processing_state: "deletion_pending",
      retry_available: true,
    });
    deleteDocument.mockResolvedValue(processing);

    const user = userEvent.setup();
    renderDetail();

    expect(await screen.findByText("Deletion did not finish")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^delete$/i }));
    await user.click(await screen.findByRole("button", { name: /delete document/i }));
    expect(deleteDocument).toHaveBeenCalledTimes(1);
  });
});
