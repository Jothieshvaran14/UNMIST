# Feature Status

Honest, per-feature status. "Working" means there is code **and** passing tests
that exercise it. Nothing is listed as working without a test.

Legend:

- ✅ **Working** — implemented and covered by passing tests.
- ⚠️ **Provisional / baseline** — implemented and tested, but with a documented
  limitation (uncalibrated model, non-hardened isolation, etc.).
- ❌ **Not implemented** — the boundary exists and fails loudly; no functionality
  is claimed.

Last verified: full backend suite **307 passed, 1 skipped** (opt-in real-model
smoke test) on Python 3.10 / SQLite, the **33-test frontend component suite in 9
files**, a live browser run of the knowledge-to-assessment journey against the
development API (real source ingestion, learner submission, deterministic
grading, persisted result), and a live authenticated shell check for Phase E
Batch A (dark tokens, active navigation, breadcrumbs, account menu, persisted
collapse). Phase E Batch B (knowledge-graph workspace + real-data overview) is
covered by 11 new backend tests and 10 new frontend tests; its canvas is not
drawn under jsdom, so the component tests exercise the accessible list/table
fallback that carries the same data.

A route-by-route audit of the knowledge-to-assessment surface (backend, tests,
frontend consumers, CI) lives in
[`phase-d-audit.md`](phase-d-audit.md). The Phase E frontend/backend audit and
gap matrix lives in [`phase-e-audit.md`](phase-e-audit.md).

---

## 1. Authentication & accounts

| Feature | Status | Evidence |
| --- | --- | --- |
| Register (email + password) | ✅ | `test_auth.py` |
| Login → access + refresh tokens | ✅ | `test_auth.py` |
| Argon2id password hashing | ✅ | `security/passwords.py`, `test_auth.py` |
| Access token (HS256 JWT, short TTL) | ✅ | `security/tokens.py` |
| Opaque rotating refresh tokens (hashed at rest) | ✅ | `test_auth.py` |
| Refresh rotation; reuse revokes the token family | ✅ | `test_auth.py`, `test_security_regressions.py` |
| Logout (refresh revocation) | ✅ | `test_auth.py` |

## 2. Organizations & authorization

| Feature | Status | Evidence |
| --- | --- | --- |
| Create organization | ✅ | orgs API + service |
| Membership with roles (owner/admin/member) | ✅ | `security/rbac.py` |
| Server-side authorization on every org route | ✅ | `OrgRole` dependency |
| Member management (add/remove/list) | ✅ | orgs API |

## 3. Knowledge ingestion & provenance

| Feature | Status | Evidence |
| --- | --- | --- |
| Source registration with license metadata | ✅ | `sources.py` |
| License enforcement at ingestion | ✅ | ingestion blocked when license forbids it |
| SSRF-safe HTTP retrieval | ✅ | `test_retrieval.py` |
| Host allowlist (empty = deny all) | ✅ | `test_retrieval.py` |
| Private/loopback/link-local IP blocking | ✅ | `test_retrieval.py` |
| robots.txt respect (self-contained parser) | ✅ | `test_retrieval.py` |
| Size, redirect, and time limits | ✅ | `test_retrieval.py` |
| Injectable transport + resolver (testable) | ✅ | `test_retrieval.py` |
| Document + passage storage with content hashing | ✅ | `extraction.py`, models |
| Deterministic extraction (sentence/keyword baseline) | ✅ | `test_extraction.py` |
| Claim extraction with passage citation | ✅ | `test_extraction.py` |
| Source catalogue with recorded provenance | ✅ | `GET /topics/{id}/sources`; `test_knowledge_assessment_journey.py` |
| Evidence passage reads with document/source provenance | ✅ | `GET /topics/{id}/passages`; `test_knowledge_assessment_journey.py` |
| LLM extraction | ❌ | `LLM_PROVIDER=none`; `UnconfiguredLLMExtractor` raises |

## 4. Knowledge graph

| Feature | Status | Evidence |
| --- | --- | --- |
| Graph build (job-driven) | ✅ | `test_graph_service.py` |
| Concept + relationship upsert with stable keys | ✅ | `test_graph_service.py` |
| Validation: cycle detection | ✅ | `test_validation.py` |
| Validation: duplicate detection | ✅ | `test_validation.py` |
| Validation: evidence requirement | ✅ | `test_validation.py` |
| Validation: orphan detection | ✅ | `test_validation.py` |
| Immutable published graph versions | ✅ | `test_graph_service.py` |
| Rollback to a prior version | ✅ | `test_graph_service.py` |
| Version listing / diffing | ✅ | `test_graph_service.py` |
| Read-only graph projection (`GET /graph`) | ✅ | `test_graph_and_overview.py`; visible-topic scope, optional authorized `topic_id`, bounded limit |
| Relationship status/confidence/evidence exposed unchanged | ✅ | `test_graph_and_overview.py`; all stored edges are rule-derived and default `unverified` |
| Per-concept mastery for the caller only | ✅ | `test_graph_and_overview.py`; provisional `bkt-provisional-v1` |

## 5. Jobs & workers

| Feature | Status | Evidence |
| --- | --- | --- |
| Durable DB-backed queue | ✅ | `services/jobs.py` |
| Idempotent enqueue | ✅ | `services/jobs.py` |
| Claim sets `running` + `started_at`, increments `attempts` | ✅ | `test_jobs_queue.py` |
| Bounded retry (attempts exhaust → `dead`, no infinite loop) | ✅ | `test_jobs_queue.py` |
| Lease reclamation of abandoned `running` jobs | ✅ | `test_jobs_queue.py` |
| `PermanentJobError` fails fast without burning retries | ✅ | `test_jobs_queue.py` |
| `graph.build` handler | ✅ | `workers/handlers.py` |
| `document.process` handler | ✅ | `workers/handlers.py`, `test_documents_processing.py` |
| Worker runner (poll loop) | ✅ | `workers/runner.py` |
| Multi-worker claim safety (`FOR UPDATE SKIP LOCKED`) | ✅ PostgreSQL | `test_postgres_integration.py`; two-replica live smoke |
| Worker heartbeat + `--health-check` probe | ✅ | `workers/runner.py`, `test_worker_runner.py` |
| Graceful shutdown on SIGTERM/SIGINT | ✅ | `workers/runner.py`, `test_worker_runner.py` |
| Startup database connectivity check | ✅ | `workers/runner.py` |

## 5b. Document ingestion & preprocessing (Checkpoints B & C)

| Feature | Status | Evidence |
| --- | --- | --- |
| Secure upload (magic-byte + real-parser validation) | ✅ | `test_documents_validation.py` |
| Private, immutable, hash-verified `ObjectStore` | ✅ | `test_documents_ingestion.py` |
| Document processing state machine | ✅ | `test_documents_ingestion.py` |
| Idempotent `document.process` enqueue on upload | ✅ | `test_documents_ingestion.py` |
| Upload → queued → worker claims → preprocesses | ✅ | `test_documents_processing.py` |
| Image normalization (EXIF, downscale, grayscale, blank flag) | ✅ | `test_documents_preprocess.py` |
| Coordinate mapping (working ↔ original space) | ✅ | `test_documents_preprocess.py` |
| Page records persisted idempotently (no duplicates on redelivery) | ✅ | `test_documents_processing.py` |
| PDF rasterization via pypdfium2 (optional `pdf` extra) | ✅ | `test_documents_preprocess.py` |
| PDF unavailable-backend → explicit permanent error | ✅ | `test_documents_preprocess.py` |
| Page-count / dimension / pixel / timeout limits enforced | ✅ | `test_documents_preprocess.py` |
| Retryable vs. permanent failure classification | ✅ | `test_documents_processing.py` |
| Lease lost → stale worker cannot finalize | ✅ | `test_documents_processing.py` |
| Cancellation before / during multi-page processing | ✅ | `test_documents_processing.py` |
| Deletion-pending document is never resurrected | ✅ | `test_documents_processing.py` |
| Partial page failure never reaches `preprocessed` | ✅ | `test_documents_processing.py` |
| Safe processing-status API (state, progress, retry, artifacts-ready) | ✅ | `test_documents_ingestion.py` |
| Preprocessing produces **page images only** — no OCR | ✅ | pipeline is not OCR by design |

## 5c. Handwriting OCR (Checkpoint D)

**Scope in one line:** line-level handwriting recognition with traceable
provenance. TrOCR reads *individual text lines*; it does **not** detect question
numbers, associate text with questions, read tables/diagrams, reconstruct
multi-column layout, understand math reliably, or grade anything.

| Feature | Status | Evidence |
| --- | --- | --- |
| Provider-neutral OCR contract (`OcrProvider`) | ✅ | `ocr/base.py`, `test_documents_ocr_providers.py` |
| `none` provider fails explicitly (never invents text) | ✅ | `ocr/none.py`, `test_documents_ocr_providers.py` |
| `fake` provider isolated to tests, refused in production | ✅ | `ocr/registry.py`, `test_documents_ocr_providers.py` |
| TrOCR adapter, real local inference (CPU) | ⚠️ provisional | `ocr/trocr.py`; genuine inference depends on the optional `ocr` extra + cached model |
| Lazy model loading (no torch/transformers at import or startup) | ✅ | verified: `torch`/`transformers` absent from `sys.modules` after import |
| Text-line extraction (projection profile, Pillow-only) | ✅ | `ocr/lines.py`, `test_documents_ocr_providers.py` |
| Blank page → no invented geometry | ✅ | `ocr/lines.py` returns `[]` |
| Coordinate mapping working → original, clamped to page | ✅ | `ocr/lines.py`, `test_documents_ocr_providers.py` |
| Explicit, versioned text normalization (signs/units kept) | ✅ | `ocr/normalization.py` |
| No invented confidence (TrOCR reports `NULL`) | ✅ | `test_documents_ocr_providers.py`, `test_documents_ocr_pipeline.py` |
| Durable `document.ocr` job, separate from preprocessing | ✅ | `ocr_pipeline.py`, `test_documents_ocr_pipeline.py` |
| Region persistence idempotent (`region_uid` unique per page) | ✅ | migration `b7d1e0c4a9f2`, `test_documents_ocr_pipeline.py` |
| Reviewer corrections survive OCR retries | ✅ | `test_documents_ocr_pipeline.py` |
| Lease check — stale worker cannot finalize | ✅ | `test_documents_ocr_pipeline.py` |
| Cancellation / deletion-pending honored | ✅ | `test_documents_ocr_pipeline.py` |
| Partial OCR → `review_required`, never `completed` | ✅ | `test_documents_ocr_pipeline.py` |
| Authorized `GET /documents/{id}/regions` (owner-scoped) | ✅ | `test_documents_ocr_pipeline.py` |
| CER / WER + reproducible JSON evaluation reports | ✅ | `services/evaluation/`, `test_documents_ocr_providers.py` |
| Dataset-license required before real-model scoring | ✅ | `scripts/evaluate_ocr.py` exits 2 without it |
| Real-model smoke test (opt-in, no auto-download) | ⚠️ opt-in | `test_documents_ocr_smoke.py`; skipped in ordinary CI |

## 5d. Question/answer segmentation (Checkpoint E)

**Scope in one line:** deterministic, auditable conversion of recognized OCR
regions into *reviewable question/answer candidates*. Segmentation **infers
structure only** — it never alters OCR evidence, never reports a numeric
confidence, and never decides whether an answer is correct (assessment stays
out of scope). It runs on a status axis of its own, so it can be requested,
fail, and be re-run without touching the OCR `processing_state` lifecycle.

| Feature | Status | Evidence |
| --- | --- | --- |
| Pure rule baseline (`rule_baseline`), no model / LLM / network | ✅ | `segmentation/segmenter.py`, `test_documents_segmentation.py` S01–S15 |
| Versioned rules; version surfaced per segment (`algorithm_version`) | ✅ | `segmentation/rules.py` (`SEGMENT_ALGORITHM_VERSION`) |
| Question / subpart / answer structure with parent–child links | ✅ | S01, S03 |
| Cross-page continuation only when text is unfinished | ✅ | S04 merged → `suspected_continuation`; S05 declined when sentence-final |
| Page furniture (header / footer / page number) excluded from body | ✅ | S06 |
| Positional answers flagged `ambiguous_boundary`, never "verified" | ✅ | S07 |
| Conflicting question numbering flagged `conflicting_numbering` | ✅ | S08 |
| Categorical uncertainty only — no invented numeric confidence | ✅ | `SegmentUncertainty` enum; no score column exists |
| Explicit `unclassified` fallback; no region ever silently dropped | ✅ | S09, S15 |
| Missing OCR text reported as `missing_ocr`, never synthesized | ✅ | S10 |
| Diagram / equation / table detection is conservative | ✅ | S11 (prose *mentioning* them stays prose) |
| Idempotent `segment_uid` (region + type, text/version independent) | ✅ | S12, S17 |
| Segment box is an anchor on `start_page` only; page-local region geometry kept | ✅ | S13, S16 |
| Deterministic output for identical input | ✅ | S14 |
| Durable `document.segment` job, separate from OCR | ✅ | `segmentation_pipeline.py`, S16 |
| Redelivery / explicit reprocess never duplicates segments | ✅ | S17 |
| Lease lost → stale worker does not finalize | ✅ | S18 |
| Reviewer confirmation/correction survives reprocess, regions not reassigned | ✅ | S19 |
| No OCR regions → permanent failure (job dead), bounded safe error | ✅ | S20 |
| Deletion-pending document neither segmented nor resurrected | ✅ | S21 |
| Owner-scoped, audited API (`segment`, `segmentation`, `segments`, review) | ✅ | S22 |
| `segment_regions.region_id` unique → one region, at most one segment | ✅ | migration `d2f6b81c4e07`, S15/S19 |
| Segmentation accuracy on real documents | ❌ not claimed | rules are heuristics; no labeled benchmark exists |

**How to run:** `python -m pytest backend/tests/test_documents_segmentation.py -q`
(22 scenarios, all synthetic fixtures — no model, download, or network).

**Known limits:** rules are English/marker heuristics over OCR output; they do
not understand layout (columns, text boxes), do not parse tables without pipe
delimiters, do not parse math beyond a keyword heuristic, and treat any
unplaceable content as `unclassified`. Every heuristic and its uncertainty
value is defined in `segmentation/rules.py` and `models/documents.py`.

## 5e. Integration audit (Checkpoint F)

**Scope in one line:** no new capability — an end-to-end audit of whether
Checkpoints B–E actually connect, a real integration test over the live stack,
and two verified cross-tenant security defects fixed.

### End-to-end transitions verified

Driven in one continuous scenario through the **real** authenticated API, real
private object store, real SQLite session, real durable queue and the registered
`document.process` / `document.ocr` / `document.segment` handlers
(`backend/tests/test_documents_workflow_e2e.py`):

upload → private storage → preprocess → OCR regions with provenance →
segmentation request → segment structure → retrieval → review correction →
explicit reprocess → job redelivery.

Verified at every step: reviewer corrections survive both a reprocess and a
redelivery; segment identity (`segment_uid`) is stable; no duplicate segments or
region links are ever created; and `processing_state` and `segmentation_status`
remain genuinely independent axes.

### Verified gaps found by the audit

| # | Gap | Priority | Evidence |
| --- | --- | --- | --- |
| G-A | ~~Document deletion unimplemented.~~ **Resolved.** `DELETE /documents/{id}` schedules an idempotent, one-way purge (`enqueue_deletion` → `document.purge` handler → `DocumentPurgePipeline`): storage objects are removed before their rows, the `deleted` tombstone is written only while the worker still holds its lease, reads of a purged document return 404, and the list endpoint excludes tombstones. Covered by `test_documents_ocr_trigger_and_deletion.py` (19 tests). | P1 (resolved) | `api/v1/documents.py` (`delete_document`); `services/documents/purge.py`; `workers/handlers.py` (`handle_document_purge`) |
| G-B | ~~OCR cannot be triggered through the application.~~ **Resolved.** `POST /documents/{id}/ocr` calls `ingestion.enqueue_ocr`: owner-scoped, eligibility-checked (409 before preprocessing), audited, run-suffixed so re-running after failure schedules fresh work, idempotent while a run is in flight. Covered by `test_documents_ocr_trigger_and_deletion.py`. | P1 (resolved) | `api/v1/documents.py` (`request_ocr`) |
| G-C | `enqueue_processing` still uses a fixed document-scoped idempotency key (`ingestion.py:238`), so once its job succeeds a re-enqueue returns the finished job and schedules nothing. `enqueue_ocr`, `enqueue_deletion` and `enqueue_segmentation` are all run-suffixed and support explicit reprocessing. Latent for preprocessing (nothing re-enqueues it twice today). | P2 | `ingestion.py:238` vs `:358`, `:415`, `:485`; `jobs.enqueue` returns the existing job regardless of status |
| G-D | ~~`claim_next` uses `.with_for_update()`, a no-op on SQLite, so concurrent SQLite workers could double-claim.~~ **Resolved for production:** PostgreSQL was validated in Batch D and the queue uses `FOR UPDATE SKIP LOCKED` there; a regression test and a two-replica smoke run prove distinct claiming. SQLite remains single-worker by design (the clause is a no-op), which is acceptable because SQLite is dev/test only. | P2 (resolved for PostgreSQL) | `services/jobs.py`; `test_postgres_integration.py` |

### Cross-tenant defects fixed in this checkpoint

Both were reproduced against the running app *before* the fix and confirmed
closed afterwards; regression tests now guard them permanently in
`backend/tests/test_cross_tenant_authorization.py` (9 scenarios).

| Defect | Before | After |
| --- | --- | --- |
| `GET /api/v1/topics` returned **every user's personal topics** — `list_topics` filtered only `org_id IS NULL`, and `create_topic` hardcodes `org_id=None`, so that predicate matched every personal topic in the database | User B's listing contained user A's private topic (status 200, topic id present) | Listing is scoped by the same rule that guards single-topic reads: personal topics visible only to their creator, org topics only to members |
| `GET /api/v1/questions/{id}` had **no object-level authorization** — a bare `session.get` returned another tenant's question *including `reference_answer`*, the grading key. `/questions/{id}/rubrics` (GET+POST) and `POST /assessments` shared the gap | User B read user A's answer key with status 200 | Questions resolve through their topic via a single shared `graph_service.authorize_topic_access`; a non-owner now gets 403/404 and never sees the key |

**How to run:** `python -m pytest backend/tests/test_documents_workflow_e2e.py backend/tests/test_cross_tenant_authorization.py -q`

## 5f. Document workflow UI (Phase C)

**Scope in one line:** the recognition and deletion workflows are reachable and
*accurate* from the SPA — every state the UI shows is derived from server
responses, and success is only ever claimed on evidence from the server.

| Behaviour | Status | Evidence |
| --- | --- | --- |
| `POST /documents/{id}/ocr` driven from the document detail page | ✅ | live browser run: button → `202` + "Recognition requested" toast; `api.ts` `requestOcr()` |
| No duplicate submission while a job is in flight (UI guard + server idempotency) | ✅ | guard in `startOcr()`; server returns the active job instead of scheduling a second |
| Honest pending / conflict / failure states | ✅ | 202 → pending; 409 → server's bounded conflict message; 404 → "no longer exists"; network error → explicitly retryable |
| Failure attributed to the right stage | ✅ | `ocrStageFailed()` — the bounded `DocumentErrorCategory` decides: `ocr_*` means preparation succeeded and recognition failed; shared by the timeline and the
  failure notice so the two never disagree |
| "Retry recognition" offered only when retrying can help | ✅ | hidden when preparation failed (the API would accept 202 and fail again permanently); copy states what a retry will and will not do |
| `DELETE /documents/{id}` behind an accessible confirm modal | ✅ | `role="dialog"`, `aria-modal`, `aria-labelledby`, focus moved into the dialog; cancel disabled while the request is in flight |
| Deletion success reported only once reads return 404 | ✅ | live run: `DELETE → 202` → "Deletion in progress" alert → polls `404` → "Document deleted" toast → navigate to `/documents`; the 202 alone never claims success |
| Provenance chips (`.prov`) on regions and segments | ✅ | live run: 3 × `machine suggestion · unverified` on regions, 2 × `inferred structure` + `observed page region` in the segment workspace |
| Real provider label shown per region | ✅ | regions render their actual `provider`/`model_id` (e.g. `fake/fake://fixture`) — a test double is never presented as TrOCR |

**Live verification performed in this checkpoint** (dev backend + worker, SQLite):

- Recognition on a `preprocessed` document: `POST …/ocr → 202`, job completes,
  `GET …/regions` returns 3 regions with `provider: fake`, and the detail page
  renders them with provenance chips and an all-complete timeline.
- Segmentation: `POST …/segment → 202`, status `completed`, 2 segments, both
  `pending_review`; chips visible on the detail page and in the segment
  workspace.
- Deletion on a throwaway document (twice, to cover both paths): modal →
  confirm → single `DELETE → 202` (no duplicate request) → poll `404` → success
  toast → navigation. Console showed only the expected 404 poll responses, no
  JavaScript errors.
- Server side after purge: tombstone rows (`processing_state='deleted'`,
  `storage_key NULL`), audit events `document.delete_requested` and
  `document.purged`, zero remaining page/segment/region rows, and **zero files**
  left under `storage/documents/<id>/`.
- Conflict/containment matrix exercised over HTTP: OCR on a `completed` document
  → `409 conflict` (bounded message); `DELETE`, `POST …/ocr` and
  `POST …/segment` on a purged document → `404`; another tenant's document →
  `404`.

**Stated limits:** recognition here was exercised with the sanctioned `fake`
test double (refused in production), because TrOCR weights are unobtainable in
this environment — see `README.md` known limitations. Frontend component tests
now pin the stage timeline and deletion honesty
(`DocumentDetailPage.test.tsx`, `DocumentDetailPage.delete.test.tsx`); the real
API contract is covered by the backend tests and the manual end-to-end runs
above.

## 5g. Application shell & design system (Phase E, Batch A)

**Scope in one line:** a dark-first evergreen workspace built from centralized
tokens, with an honest, accessible shell — no placeholder destinations, no
fabricated metrics, and no change to API contracts.

| Behaviour | Status | Evidence |
| --- | --- | --- |
| Centralized dark evergreen tokens (`tokens.css`) | ✅ | `--bg: #0c1411`, `--surface`, `--accent`, semantic + epistemic token families; verified in the live app via computed styles |
| Dark base typography, links, selection, scrollbars | ✅ | `base.css`; body computed `rgb(12, 20, 17)` / `rgb(232, 240, 233)` in the live shell |
| Dark component surfaces (buttons, alerts, cards, tables, modal, toast, segmented control) | ✅ | `components.css`; no hardcoded light-only state colours remain in the shared components |
| Persistent desktop sidebar with active-route indicator | ✅ | `AppShell.tsx`; live run shows `Overview` active with the emerald indicator |
| Collapsible desktop sidebar with persisted preference | ✅ | `localStorage` key `unmist.sidebar.collapsed`; live run: 252px → 72px, labels hidden, preference stored |
| Route-aware breadcrumbs and document titles | ✅ | `crumbsFor()` / `ROUTE_TITLES`; live run: `Unmist / Overview`, title `Overview · Unmist` |
| Account menu (Settings, Portfolio, Sign out) instead of one-click logout | ✅ | `AppShell.test.tsx`; live run lists all three actions |
| Keyboard and pointer dismissal (Escape, outside click, focus return) | ✅ | `AppShell.test.tsx` account-menu Escape test |
| Responsive drawer below 900px with scrim | ✅ | `layout.css` + `AppShell.test.tsx` open/close test |
| Real API connectivity indicator (30s re-check, manual retry) | ✅ | live run: `API connected` after a real `GET /v1/health` |
| No new navigation destination without a real screen/data source | ✅ | nav unchanged; Knowledge Graph stays out of the shell until Batch B adds a node/edge API |

**Live verification performed for Batch A** (dev backend on :8000, Vite on
:5173, SQLite): registered a throwaway account, signed in through the real
form, and checked the authenticated shell. Computed styles confirmed the dark
tokens, the active nav state, breadcrumbs, the account menu items, the 72px
collapsed sidebar, and the persisted collapse preference. Console showed no
errors. Screenshots were unavailable because the desktop browser window was not
visible; verification is DOM/computed-style plus the component tests, not a
pixel review.

**Stated limits:** this batch is presentation and shell behaviour only. It does
not add authoring UI, human grading review, a graph node/edge API, browser E2E,
or deployment configuration — those remain in the gap matrix. Automated
accessibility and cross-browser testing are still absent; the shell was checked
through the accessibility tree and keyboard paths manually.

**CI:** commit `89bfc0abf8f0dff6f2def9f75ef05f471ff83df5` passed all three CI
jobs (`checks`, `security`, `frontend`) in GitHub Actions run `42575430632`.

## 5h. Knowledge graph workspace & overview dashboard (Phase E, Batch B)

**Scope in one line:** a real, interactive view of stored graph data and a real
aggregate dashboard — every node, edge, metric and activity entry comes from the
backend; nothing is synthesised, and provisional mastery is labelled as such.

| Behaviour | Status | Evidence |
| --- | --- | --- |
| Bounded read-only `GET /api/v1/graph` | ✅ | `api/v1/graph.py`, `services/knowledge/graph_view.py`; `limit` 1–2000 (default 500) |
| Server-side topic authorization and visible-topic scope | ✅ | `authorize_topic_access` + `visible_topic_ids`; `test_graph_and_overview.py` |
| Stored concept nodes with real ids and detail links | ✅ | `/knowledge/:topicId`; nodes carry `topic_id`, canonical name, definition, aliases, verification status |
| Stored relationship edges with type, confidence, status, evidence | ✅ | `GraphEdgeResponse`; evidence `{passage_id, kind}`; kinds `text` / `co_occurrence` |
| Explicit unverified/inferred distinction | ✅ | dashed unverified edges, status/confidence in the details panel and legend; copy states “status is not proof” |
| Per-concept provisional mastery | ✅ | caller-scoped `MasteryEstimate`; labelled `provisional · uncalibrated` |
| Interactive canvas (pan, zoom, drag, select, connected-edge highlight, fit/reset/focus) | ✅ | `KnowledgeGraphCanvas.tsx` (Cytoscape); bounded graph |
| Search, subject, relationship-type, status and mastery filters | ✅ | client-side over the bounded response; `KnowledgePage.test.tsx` |
| Accessible list/table fallback for the same data and selection | ✅ | canvas skips under jsdom; 5 component tests exercise the fallback |
| Honest empty and failure states | ✅ | “No concepts to display”, retry on error; tests cover both |
| Real aggregate `GET /api/v1/overview` | ✅ | `services/overview.py`; owner/learner/visible-topic scoping |
| Real metrics: documents, processed, topics, questions, assessments, retention due, attention | ✅ | `test_graph_and_overview.py` |
| Mastery distribution and strong/attention topic comparison | ✅ | CSS bars (no chart dependency); threshold mean ≥0.85 / <0.60 |
| Explicit provisional-mastery disclaimer | ✅ | `bkt-provisional-v1`, “not calibrated or validated”; component test asserts it |
| Persisted recent activity only | ✅ | bounded list from attempts/reviews/documents; links to existing routes |
| Action-oriented next actions | ✅ | links to Documents, Retention, Assessments, Knowledge; empty account starts with “Upload your first document” |
| `/me/profile` personal-topic leak fixed | ✅ | scoped through `visible_topic_ids`; regression test asserts a user sees only their own personal topic |

**Relationship semantics (stated limits):** there is **no graph write API** and
no manual edge authoring. Every stored edge was produced by the deterministic
extractor; `status` defaults to `unverified`, `confidence` is the extractor's
recorded value rather than a calibrated probability, and `co_occurrence`
evidence is an inference from proximity, not an explicit statement. The UI never
upgrades an inferred or unverified edge to “verified”.

**Graph scope limits:** the endpoint returns a bounded slice (default 500, the
client requests 1000). Topic filtering is server-side; search/type/status/mastery
filtering is client-side over that slice. `truncated` is reported so the UI can
say when the view is incomplete. Mastery appears only where the caller has an
estimate for that concept.

**Overview limits:** there is no historical time-series or trend chart — the
activity list is the persisted events that exist, and no chart is drawn from
synthetic data. Mastery thresholds are product heuristics over an uncalibrated
model, not validated competence bands. The dashboard does not claim a metric is
“good” or “improving”; it only reports what the backend can compute.

**CI:** Batch B is verified by 11 backend tests in
`test_graph_and_overview.py` and 10 frontend tests
(`KnowledgePage.test.tsx`, `OverviewPage.test.tsx`). Full suites: backend
**307 passed, 1 skipped**; frontend **33 passed in 9 files**. Typecheck, build,
flake8, isort and mypy are clean; the graph engine is isolated in the lazy
`KnowledgePage` chunk (main JS ~269 kB) so the overview does not pull Cytoscape
into the eager bundle. Code commit `4160ad113f851a926839aef2a7b9e65eddb4bee5`
passed all three CI jobs (`checks`, `security`, `frontend`) in GitHub Actions
run `42584800886`.

## 5i. Question/rubric authoring & human grading review (Phase E, Batch C)

**Scope in one line:** authors can create and edit questions and rubrics from the
SPA with real validation and concurrency control, and topic authors can resolve
the criteria the deterministic grader flagged for human judgment — without ever
overwriting the machine result.

### Authoring

| Behaviour | Status | Evidence |
| --- | --- | --- |
| Question catalogue with server-side search, type filter, pagination | ✅ | `GET /questions` (`search`, `question_type`, `topic_id`, `limit`/`offset`); `QuestionCataloguePage.tsx` |
| Question create/edit with existing fields only | ✅ | `POST /questions`, `PATCH /questions/{id}`; `QuestionEditorPage.tsx` |
| Client + server validation, duplicate-submit prevention | ✅ | required fields, points/check validation, disabled submit while in flight; `test_learning_authoring_review.py` |
| Optimistic concurrency on question edit | ✅ | `expected_version`; stale edit returns `409`; `question.version` increments |
| Author-only answer key | ✅ | `reference_visible=false` for learners; authoring pages refuse to render the form when grading material is withheld |
| Unsaved-change handling | ✅ | `beforeunload` + confirm-on-cancel (BrowserRouter has no router blocker) |
| Rubric catalogue scoped to authorable topics | ✅ | `GET /rubrics`; personal topics for their creator, org topics for `faculty`+; `RubricCataloguePage.tsx` |
| Rubric authoring: ordered criteria, add/edit/remove/up/down | ✅ | `RubricEditorPage.tsx`, `CheckEditor.tsx` (`single` mode) |
| Points and duplicate-id validation, one deterministic check per criterion | ✅ | client validation + server duplicate-id rejection |
| Rubric edits create an immutable new version | ✅ | `PATCH /questions/{id}/rubrics/{rubric_id}` with `expected_version`; historical attempts keep their original `rubric_version` |

### Human review

| Behaviour | Status | Evidence |
| --- | --- | --- |
| Authorized-only review queue with status/search/pagination | ✅ | `GET /reviews`; empty for learners by design; `ReviewQueuePage.tsx` |
| Detail: response, criterion, machine result, evidence, history | ✅ | `GET /reviews/{id}`; `ReviewDetailPage.tsx` |
| Accept or correct score/feedback/decision | ✅ | `POST /reviews/{id}/resolve` |
| Machine result preserved | ✅ | machine value stays in `points`/`explanation`/`evidence_spans`; human value in `final_points`/`review_*` |
| Reviewer, time and audit recorded | ✅ | `reviewed_at`, `reviewed_by`, append-only `criterion_reviews` rows + audit event |
| Single-shot conflict handling | ✅ | `review_revision` + unique `criterion_result_id`; duplicate/stale resolution returns `409` |
| Attempt score recomputed from effective criterion points | ✅ | `Attempt.score` is final; `machine_score` preserves the deterministic total |
| Mastery/progress recorded after review | ✅ | recorded once, when the last pending criterion is resolved; `test_mastery_tracking.py` |

**Authorization:** question/rubric authoring is gated by the same
`authorize_topic_access` rule used everywhere else (personal topics to their
creator, org topics to `faculty`+). Review queue/detail/resolution are scoped to
topics the caller may author; detail/resolve return `403` for an unauthorized
reviewer and the queue returns `200` empty for a caller with no authorable
topics. Cross-tenant question/rubric/review access, unauthorized modification,
answer-key/evidence leakage, impersonation, invalid scores, duplicate
submissions and stale revisions all have negative tests in
`test_learning_authoring_review.py`.

**CI:** Batch C adds 13 backend tests in
`test_learning_authoring_review.py` and 25 frontend tests across
`QuestionEditorPage`, `RubricEditorPage`, `RubricCataloguePage`,
`ReviewQueuePage`, `ReviewDetailPage` and the extended `QuestionDetailPage`.
Full suites: backend **320 passed, 1 skipped**; frontend **58 passed in 14
files**. Typecheck, production build, flake8, isort, mypy, bandit, the migration
check and the production `npm audit` gate are clean.

## 6. Assessment & grading (RubricLens)

| Feature | Status | Evidence |
| --- | --- | --- |
| Question authoring (typed) | ✅ | `POST /questions`, `PATCH /questions/{id}`; `QuestionEditorPage.tsx` |
| Rubric authoring (criteria + max points) | ✅ | `POST /questions/{id}/rubrics`, `PATCH .../rubrics/{rubric_id}`; `RubricEditorPage.tsx` |
| Question/rubric authoring UI (validation, concurrency, unsaved-change guard) | ✅ | `QuestionEditorPage.tsx`, `RubricEditorPage.tsx`, `RubricCataloguePage.tsx`; `test_learning_authoring_review.py` |
| Human grading review (accept/correct, machine result preserved) | ✅ | `GET /reviews`, `GET /reviews/{id}`, `POST /reviews/{id}/resolve`; `ReviewQueuePage.tsx`, `ReviewDetailPage.tsx` |
| Deterministic check: numeric | ✅ | `test_grading.py` |
| Deterministic check: exact (case-insensitive) | ✅ | `test_grading.py` |
| Deterministic check: contains all/any | ✅ | `test_grading.py` |
| Deterministic check: regex | ✅ | `test_grading.py` |
| Deterministic check: code (run + stdout compare) | ✅ | `test_grading.py` |
| Deterministic check: prose evidence (requires review) | ✅ | `test_grading.py` |
| Rubric-based scoring with per-criterion results | ✅ | `test_grading.py` |
| Multi-element checks persist one evidence span per matched item | ✅ | `test_grading.py`; numeric checks cite the token as written |
| Question catalogue scoped to visible topics (no answer key) | ✅ | `GET /questions`; `test_knowledge_assessment_journey.py` |
| Answer key (`reference_answer`, `checks`) shown only to topic authors | ✅ | `GET /questions/{id}`; learner receives `reference_visible=false` |
| Rubric `check` / `acceptable_alternatives` redacted for learners | ✅ | `GET /questions/{id}/rubrics`; `checks_visible=false` |
| Attempt history for the signed-in learner only | ✅ | `GET /assessments`; `test_knowledge_assessment_journey.py` |
| Attempt result survives refresh and re-login | ✅ | persisted `GET /assessments/{id}`; live browser run |
| Knowledge-to-assessment UI (browse → rubric → submit → results) | ✅ | `/questions`, `/questions/:id`, `/knowledge/:id`; live browser run |
| Code sandbox | ⚠️ off by default | Development only and refused in production; `code` criteria go to human review instead. Subprocess, time limit and construct deny-list are **not** an isolation boundary |

## 7. Mastery & diagnosis (LearnTrace)

| Feature | Status | Evidence |
| --- | --- | --- |
| Bayesian Knowledge Tracing mastery update | ⚠️ provisional | `test_mastery.py`; **uncalibrated** (`provisional-v1`) |
| Questions linked to a concept, so attempts update mastery and schedule reviews | ✅ | `concept_id` on questions, picker in the question editor; `test_mastery_tracking.py` |
| Mastery state thresholds (insufficient/learning/demonstrated) | ✅ | `test_mastery.py` |
| Prerequisite-gap diagnosis (competing hypotheses) | ✅ | `test_diagnosis.py` |
| Information-gain question selection, limited to questions about the prerequisite | ✅ | `test_diagnosis.py` |
| `insufficient_evidence` when the graph or the answers are missing; no gap is named without evidence | ✅ | `test_diagnosis.py` |
| Diagnosis does not invent missing prerequisites | ✅ | `test_diagnosis.py` |

## 8. Retention & portfolio

| Feature | Status | Evidence |
| --- | --- | --- |
| SM-2-style spaced schedule | ✅ | `test_retention.py` |
| Review recording (recalled / lapse) | ✅ | `test_retention.py` |
| Due-review queries | ✅ | `test_retention.py` |
| Profile + portfolio curation | ✅ | `test_portfolio.py` |
| Public read-only portfolio endpoint | ✅ | `test_portfolio.py` |

## 9. Platform

| Feature | Status | Evidence |
| --- | --- | --- |
| Health endpoint | ✅ | health API |
| Structured JSON logging + correlation IDs | ✅ | `logging.py` |
| Audit events with redaction | ✅ | `services/audit.py` |
| Alembic migrations (8 chained revisions, single head `b5d2f8a91c47`, 34 tables) | ✅ | verified vs SQLite and PostgreSQL via `scripts/verify_migration.py`; upgrade → downgrade → re-upgrade all clean on SQLite; fresh upgrade from empty on PostgreSQL |
| CI: lint (flake8), import order (isort), types (mypy), migration verify, tests, SAST (bandit medium+ gate), `pip-audit` (informational) | ✅ | `.github/workflows/ci.yml`, job `checks` |
| CI: full-history secret scan (gitleaks) | ✅ | `.github/workflows/ci.yml`, job `security`; one audited test-only false positive in `.gitleaksignore` |
| CI: frontend typecheck, unit/component tests (Vitest), production build, `npm audit` prod gate + full audit (informational) | ✅ | `.github/workflows/ci.yml`, job `frontend`; 58 tests in 14 files |
| CI: PostgreSQL 16 migrations + `verify_migration.py` + full suite | ✅ | `.github/workflows/ci.yml`, job `postgres` |
| CI: Docker builds, Compose validation, non-root/dev-tool checks, deployment smoke | ✅ | `.github/workflows/ci.yml`, job `containers` |
| PostgreSQL 16 support | ✅ locally validated | Full suite **387 passed / 1 skipped**; PostgreSQL regression tests; CI `postgres` job |
| Production backend/frontend images | ✅ built + smoke-tested | `docker/backend.Dockerfile`, `docker/frontend.Dockerfile`; non-root; no dev deps in runtime |
| Production-like Compose stack | ✅ locally verified | `compose.yaml`: PostgreSQL, one-shot migration, API, worker, SPA, private storage |
| Readiness (`/readyz`) and liveness (`/healthz`) | ✅ | `services/health.py`, `test_health.py`; live `200 {"status":"ready"}` |
| S3-compatible private storage adapter | ✅ against test double | `test_storage_s3.py` (18 passed vs `adobe/s3mock`); real AWS/KMS unverified |
| Deployment smoke test | ✅ locally verified | `scripts/smoke_deployment.py`; restart-in-flight and 2-worker runs passed |
| Actually deployed to a cloud/production environment | ❌ not performed | No cloud deployment, TLS edge, backup automation, or monitoring provisioned |

## 10. Phase E Batch D — PostgreSQL & production foundation

**Scope:** make PostgreSQL a validated target, add reproducible production
containers and an orchestrated deployment, implement private S3-compatible
storage, harden configuration/secrets, and add health/readiness plus a
deployment smoke test.

| Area | Claim | Evidence |
| --- | --- | --- |
| PostgreSQL 16 | Validated locally and in CI | Fresh migration from empty; `verify_migration.py` (35 tables incl. `alembic_version`, all columns); full suite **387 passed / 1 skipped** |
| PostgreSQL regression coverage | Implemented | `test_postgres_integration.py` (8 tests): JSON, timezone-aware timestamps, FK cascade, unique idempotency, `SKIP LOCKED` claiming, lease reclaim, rollback |
| SQLite regression | Preserved | **378 passed, 10 skipped** |
| Connection handling | Implemented | Pool, pre-ping, connect/pool/recycle timeouts in `db.py` |
| Production fail-closed config | Implemented | Missing/SQLite DB URL, weak secret, debug, wildcard CORS, missing hosts, fake OCR, bad S3 config all abort startup |
| Backend image | Built locally | Multi-stage, pinned deps, non-root UID 10001, runtime-only deps, healthcheck, graceful shutdown |
| Frontend image | Built locally | Production Vite build, unprivileged nginx, SPA fallback, same-origin `/api` proxy, security headers + CSP |
| Compose stack | Validated + smoke-tested | PostgreSQL, one-shot migrate, API, worker, frontend, volumes, healthchecks, restart policies, internal networks |
| Migration procedure | Implemented | One-shot `migrate` service; replicas never migrate |
| Worker independence | Verified | Startup DB check, claim/lease/retry, SIGTERM drain, heartbeat probe, multi-worker safety, restart recovery |
| Object storage | Implemented | `S3ObjectStore` private/immutable writes, key validation, SSE config, timeouts/retries; 18 tests vs S3Mock |
| Health/readiness | Implemented + verified | `/healthz` liveness; bounded `/readyz` DB+storage; worker heartbeat; live 200 response |
| Deployment smoke | Passed locally | 30-check flow incl. auth, upload, preprocessing, OCR, regions, segmentation, graph, assessment, review, delete |
| CI | Configured (run pending) | New `postgres` and `containers` jobs; existing gates preserved |
| Cloud deployment | **Not performed** | No public environment, TLS, backups, or monitoring provisioned |

## Not implemented (by design, fail-loud)

- **LLM integration.** `LLM_PROVIDER=none` is the default. The extraction
  boundary raises `UnconfiguredLLMExtractor` rather than silently degrading, so
  no LLM-generated content can appear without an explicit, configured provider.
- **Handwriting OCR (Checkpoint D) — implemented, with stated limits.**
  A real, provider-neutral OCR stage now runs: line detection → TrOCR line
  recognition → traceable region persistence. The default `OCR_PROVIDER=none`
  still fails OCR explicitly rather than inventing text. Limits that are *not*
  claimed: this is **line-level** recognition only. Page-layout understanding,
  question-number detection, table/diagram reading, multi-column
  reconstruction, and reliable math notation are **not implemented**. No
  accuracy figure has been measured against a lawful, representative benchmark,
  so no accuracy or competitor-parity claim is made. Training-data terms for
  TrOCR's IAM fine-tuning corpus were **not verified** in this checkpoint
  (the IAM host was unreachable) — confirm them before commercial deployment.
- **Equation recognition, answer reconstruction, grading-of-handwriting.**
  All belong to later checkpoints; not started. Checkpoint E does *detect* a
  formula-shaped line as an `equation` segment type, but it does **not**
  recognize, parse, LaTeX-ize, or solve it — that is a separate capability.
- **Segmentation is structure, not understanding (Checkpoint E).** The
  question/answer segmentation delivered in E is a deterministic rule baseline
  over OCR regions. It reports *where* questions, subparts, and candidate
  answers appear and how confident the boundary evidence is, in categorical
  terms. It does **not** judge whether any answer is correct — assessment is a
  separate, out-of-scope stage. No precision/recall or accuracy figure is
  claimed for the rules, because no labeled benchmark exists and the TrOCR
  weights still cannot be downloaded in this environment.
- **OCR in the base install.** The default install does not ship torch or
  transformers. Install the optional `ocr` extra (`torch`, `transformers`) to
  enable real recognition. Without it, `OCR_PROVIDER=trocr` fails with a clear,
  permanent `ocr_unavailable` error rather than a wrong or empty result.
- **PDF rasterization in the base install.** The default install does not ship a
  PDF renderer. Install the optional `pdf` extra (`pypdfium2`, BSD-3-Clause /
  Apache-2.0) to enable it. Without it, PDFs that require rasterization fail with
  a clear, permanent `pdf_renderer_unavailable` error rather than a wrong result.
- **Frontend test coverage is component-level.** The React SPA has 58
  Vitest + Testing Library tests in 14 files, covering route protection,
  catalogue empty/error/retry, learner answer-key redaction, attempt submission
  and persisted results, document stage attribution, deletion honesty, segment
  review, question/rubric authoring and validation, the human review queue and
  detail/decision flow, the Phase E shell (active nav, breadcrumbs, account menu,
  Escape dismissal, collapse persistence, drawer), the knowledge-graph workspace
  (rendering, selection/details, search/status filters, empty, failure/retry),
  and the overview dashboard (real metrics, provisional-mastery labelling,
  persisted activity, next actions, empty, failure/retry). They mock
  `@/services/api`; there is no browser end-to-end suite in CI, so token
  refresh, real network failure modes, and cross-tenant behaviour remain covered
  by backend tests and manual live runs rather than the frontend suite.
- **CI security scanning (SAST and secrets).** CI now runs gitleaks over the
  full git history and bandit at medium severity and above (gating), plus an
  informational all-severity bandit run. Dependency scanning remains as before
  (gating production `npm audit --omit=dev --audit-level=high`, informational
  full `npm audit`, informational `pip-audit`). Fuzzing and license-policy
  gates are still not configured.
- **Isolated code execution.** The sandbox is not an isolation boundary, so it is
  off by default and refused in production; `code` criteria go to human review.
- **Calibrated mastery.** BKT parameters are fixed defaults, explicitly marked
  `provisional-v1`. They are not calibrated to any population.
- **Email delivery / managed cloud deployment.** Storage supports a private local
  backend and an S3-compatible backend (validated against a local S3-compatible
  test double, not real AWS/KMS/IAM). No transactional email is wired up, and no
  cloud environment has been deployed from this repository.
