/**
 * Regression tests for the document stage timeline.
 *
 * These pin two Phase C decisions that are easy to regress and hard to see in a
 * screenshot:
 *   1. a failure is attributed to the stage named by the server's bounded
 *      error category, never guessed from timing or free text;
 *   2. OCR, segmentation and human review stay on separate axes.
 */

import { describe, expect, it } from "vitest";
import { buildStages, ocrStageFailed } from "@/pages/DocumentDetailPage";
import type { DocumentProcessingStatus } from "@/types/api";

function processing(
  overrides: Partial<DocumentProcessingStatus> = {},
): DocumentProcessingStatus {
  return {
    id: "doc-1",
    processing_state: "failed",
    page_count: 3,
    pages_processed: 3,
    artifacts_ready: true,
    retry_available: true,
    error_category: null,
    error_detail: null,
    last_job_id: null,
    ...overrides,
  };
}

function stage(stages: ReturnType<typeof buildStages>, key: string) {
  const found = stages.find((item) => item.key === key);
  if (!found) throw new Error(`missing stage ${key}`);
  return found;
}

describe("ocrStageFailed", () => {
  it("is true only for a failed document whose category is an ocr_ category", () => {
    expect(ocrStageFailed("failed", processing({ error_category: "ocr_provider_unavailable" }))).toBe(
      true,
    );
    expect(ocrStageFailed("failed", processing({ error_category: "preprocessing_failed" }))).toBe(
      false,
    );
    expect(ocrStageFailed("completed", processing({ error_category: "ocr_provider_unavailable" }))).toBe(
      false,
    );
    expect(ocrStageFailed("failed", null)).toBe(false);
  });
});

describe("buildStages", () => {
  it("attributes an ocr_ failure to recognition and keeps preparation complete", () => {
    const stages = buildStages(
      "failed",
      processing({ error_category: "ocr_provider_unavailable" }),
      "not_run",
      0,
      0,
      0,
    );

    expect(stage(stages, "upload").kind).toBe("done");
    expect(stage(stages, "preprocess").kind).toBe("done");
    expect(stage(stages, "ocr").kind).toBe("error");
    expect(stage(stages, "ocr").description).toContain("ocr_provider_unavailable");
    // Recognition never ran, so segmentation cannot be blamed for the failure.
    expect(stage(stages, "segmentation").kind).toBe("pending");
    expect(stage(stages, "review").kind).toBe("pending");
  });

  it("attributes a preparation failure to preprocessing and marks recognition unavailable", () => {
    const stages = buildStages(
      "failed",
      processing({ error_category: "preprocessing_failed" }),
      "not_run",
      0,
      0,
      0,
    );

    expect(stage(stages, "preprocess").kind).toBe("error");
    expect(stage(stages, "ocr").kind).toBe("unavailable");
    expect(stage(stages, "ocr").description).toContain("Not applicable");
  });

  it("shows human review as needed when a partial run leaves segments unreviewed", () => {
    const stages = buildStages("completed", processing(), "partial", 2, 1, 3);

    expect(stage(stages, "ocr").kind).toBe("done");
    expect(stage(stages, "segmentation").kind).toBe("review");
    expect(stage(stages, "review").kind).toBe("review");
    expect(stage(stages, "review").description).toBe("1 of 3 segments reviewed");
  });

  it("shows human review as complete only when every segment is reviewed", () => {
    const stages = buildStages("completed", processing(), "completed", 0, 3, 3);

    expect(stage(stages, "segmentation").kind).toBe("done");
    expect(stage(stages, "review").kind).toBe("done");
  });

  it("does not offer recognition actions for a deleted document", () => {
    const stages = buildStages("deleted", processing(), "not_run", 0, 0, 0);

    expect(stage(stages, "upload").kind).toBe("unavailable");
    expect(stage(stages, "ocr").kind).toBe("unavailable");
  });
});
