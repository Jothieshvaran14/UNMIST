/** A failed document offers a retry of the stage that failed. */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DocumentDetailPage } from "@/pages/DocumentDetailPage";
import { ToastProvider } from "@/components/ui";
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
  retryProcessing: vi.fn(),
  requestOcr: vi.fn(),
  requestSegmentation: vi.fn(),
}));

const getDocument = vi.mocked(api.getDocument);
const getProcessingStatus = vi.mocked(api.getProcessingStatus);
const getSegmentationStatus = vi.mocked(api.getSegmentationStatus);
const listRegions = vi.mocked(api.listRegions);
const retryProcessing = vi.mocked(api.retryProcessing);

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

describe("DocumentDetailPage retry", () => {
  beforeEach(() => {
    getDocument.mockReset();
    getProcessingStatus.mockReset();
    getSegmentationStatus.mockReset();
    listRegions.mockReset();
    retryProcessing.mockReset();

    getDocument.mockResolvedValue(document);
    getProcessingStatus.mockResolvedValue(processing);
    getSegmentationStatus.mockResolvedValue(segmentation);
    listRegions.mockResolvedValue({ items: [], total: 0, limit: 60, offset: 0 });
  });

  it("runs failed preparation again", async () => {
    const failure = { processing_state: "failed", error_category: "storage" };
    getDocument.mockResolvedValue({ ...document, ...failure });
    getProcessingStatus.mockResolvedValue({ ...processing, ...failure, retry_available: true });
    retryProcessing.mockResolvedValue({ ...processing, processing_state: "queued" });

    const user = userEvent.setup();
    renderDetail();
    await user.click(await screen.findByRole("button", { name: /retry preparation/i }));

    expect(retryProcessing).toHaveBeenCalledWith("doc-1");
    expect(await screen.findByText("Preparation restarted")).toBeInTheDocument();
  });

  it("offers recognition, not preparation, when recognition failed", async () => {
    const failure = { processing_state: "failed", error_category: "ocr_failed" };
    getDocument.mockResolvedValue({ ...document, ...failure });
    getProcessingStatus.mockResolvedValue({ ...processing, ...failure, retry_available: true });

    renderDetail();
    expect(await screen.findByRole("button", { name: /retry recognition/i })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /retry preparation/i })).not.toBeInTheDocument();
  });
});
