# Testing

## How to run

```powershell
$env:PYTHONPATH="backend"
python -m pytest backend/tests -q
```

Tests run against **SQLite** by default (in-memory-per-file) with foreign keys
enforced, so they need no external services. The suite sets its own test
environment in `conftest.py`; you do not need a `.env` file to run tests.

To run the same suite against **PostgreSQL 16**:

```powershell
$env:PYTHONPATH="backend"
$env:DATABASE_URL="postgresql+psycopg2://unmist:...@localhost:5432/unmist"
$env:TEST_DATABASE_URL=$env:DATABASE_URL
python -m alembic upgrade head
python scripts/verify_migration.py $env:DATABASE_URL
python -m pytest backend/tests -q
```

PostgreSQL-specific and S3-service tests are opt-in: they skip on SQLite and run
when the corresponding service URL is configured.

### Frontend tests

```powershell
cd frontend
npm ci
npm run test        # vitest run
```

The frontend suite runs in jsdom with Vitest and Testing Library. Each test
mocks `@/services/api`, so it verifies component behaviour and state handling,
not server behaviour. Server behaviour is covered by the backend suite and the
live browser runs recorded in
[`product/feature-status.md`](product/feature-status.md). The suite is a gating
step in the CI `frontend` job.

### Opt-in real-model OCR smoke test

Ordinary runs skip the real-model test and never download anything. To exercise
genuine TrOCR inference, first populate the Hugging Face cache once (manual,
never automatic):

```powershell
$env:PYTHONPATH="backend"
python scripts/download_trocr_model.py   # ~1.27 GiB; requires the `ocr` extra
# then opt in:
$env:UNMIST_OCR_SMOKE="1"
$env:OCR_REAL_MODEL_SMOKE_ENABLED="1"
python -m pytest backend/tests/test_documents_ocr_smoke.py -q -s
```

If the model is not cached, the smoke test reports the blocker and skips
honestly rather than substituting the fake provider or downloading silently.

### Model-quality evaluation (separate from the test suite)

`scripts/evaluate_ocr.py` scores a provider against a lawful ground-truth
JSONL file and writes a reproducible CER/WER report. It is never run by the
test suite; real-model scoring is refused unless `--dataset-license` is given.

## Current state

Last verified full runs on Python 3.12:

| Target | Result |
| --- | --- |
| SQLite (default) | **464 passed, 16 skipped** |
| PostgreSQL 16 (no S3 service) | **478 passed, 2 skipped** (opt-in real-model OCR smoke, S3-service test) |
| S3 adapter against an S3-compatible service | **18 passed** |

The 12 SQLite skips are the 10 PostgreSQL-specific regression tests plus the two
S3-service tests; they run in the PostgreSQL/CI jobs. The frontend suite is
**68 tests in 17 files** (Vitest + Testing Library, jsdom) and passes in about
29 seconds locally. It is component-level only; see
[What is not covered](#what-is-not-covered-honest-gaps).

Test categories, reported separately:

- **Fast unit** — pure logic, no DB, no model (normalization, geometry, line
  extraction, CER/WER, config validation, question/answer segmentation).
- **Integration (with doubles)** — the real queue, DB, and object store driven
  by the `fake` OCR provider; no model, download, or GPU.
- **Opt-in real-model smoke** — `test_documents_ocr_smoke.py`; skipped unless
  `UNMIST_OCR_SMOKE=1` and `OCR_REAL_MODEL_SMOKE_ENABLED=1`. Ordinary CI never
  loads a model or downloads weights.
- **Model-quality evaluation** — `scripts/evaluate_ocr.py`; a separate,
  explicit tool, never part of the test suite.

| Test module | Focus |
| --- | --- |
| `test_auth.py` | Registration, login, Argon2id, access/refresh tokens, rotation, reuse detection |
| `test_retrieval.py` | SSRF defenses, host allowlist, private-IP blocking, robots.txt, size/redirect limits |
| `test_extraction.py` | Deterministic extraction, claim citation, LLM boundary fails loud |
| `test_validation.py` | Graph validation: cycles, duplicates, evidence, orphans |
| `test_graph_service.py` | Graph build, immutable versions, rollback |
| `test_grading.py` | Deterministic checks (numeric/exact/contains/regex/code/prose), the regex time limit, rubric scoring, sandbox opt-in |
| `test_security_regressions.py` | API-level security regressions: code execution off by default, org role ranks, refresh-token reuse, graph write roles, diagnosis access, `org_id` checks, portfolio labelling |
| `test_nginx_config.py` | No nginx `location` drops the server-level security headers |
| `test_portfolio_migration.py` | Existing portfolio items are relabelled as self-reported |
| `test_mastery.py` | BKT mastery updates and state thresholds |
| `test_mastery_tracking.py` | Concept links on questions; attempts and resolved reviews updating mastery and retention |
| `test_diagnosis.py` | Prerequisite-gap hypotheses, question selection, `insufficient_evidence` |
| `test_retention.py` | Spaced schedule, review recording, due queries |
| `test_portfolio.py` | Portfolio curation, public read-only endpoint |
| `test_jobs_queue.py` | Queue attempts, bounded retry, permanent errors, lease renewal and reclamation, lost leases, cleanup after dead jobs, graph build status |
| `test_documents_validation.py` | Magic-byte + real-parser upload validation, limits, filename sanitization |
| `test_documents_ingestion.py` | Upload/storage/state machine, authorization, IDOR, processing-status API |
| `test_documents_preprocess.py` | Image normalization, EXIF, downscale, coordinate mapping, PDF rasterization + limits |
| `test_documents_processing.py` | `document.process` end-to-end: claim, idempotency, lease, retry, cancellation, deletion |
| `test_documents_ocr_providers.py` | OCR contract, none/fake providers, normalization, bbox validation, coordinate mapping, line extraction, provider selection + production guard, CER/WER metrics |
| `test_documents_ocr_pipeline.py` | `document.ocr` end-to-end: persisted regions, idempotent redelivery, reviewer-correction preservation, provider-unavailable, lease expiry, stale-worker, cancellation, deletion, `/regions` endpoint authorization + tenant isolation |
| `test_documents_ocr_smoke.py` | Opt-in real TrOCR inference (skipped in ordinary CI) |
| `test_documents_ocr_trigger_and_deletion.py` | `POST /documents/{id}/ocr` (eligibility, 409 before preprocessing, idempotent re-trigger, audit, tenant isolation) and `DELETE /documents/{id}` (202 → purge → tombstone, storage objects removed before rows, owner-scoped 404, full dispatch through the registered `document.purge` handler) |
| `test_documents_segmentation.py` | Checkpoint E: 22 enumerated scenarios — pure segmenter (S01–S15), durable `document.segment` job (S16–S21), API auth/validation/audit (S22) |
| `test_documents_workflow_e2e.py` | Checkpoint F: the whole document workflow in one continuous scenario over the live stack (upload → preprocess → OCR → segments → review → reprocess → redelivery), plus end-to-end tenant isolation and org scoping |
| `test_cross_tenant_authorization.py` | Checkpoint F: regression tests for two verified P0 cross-tenant defects (topic listing leak; question/answer-key object authorization) — 9 scenarios |
| `test_graph_and_overview.py` | Phase E Batch B: bounded `GET /graph` (visible-topic scope, authorized `topic_id`, limit bounds, invalid params, provenance/evidence, empty data), `GET /overview` aggregates (owner/learner/visible-topic scoping, mastery distribution, persisted activity, empty data), and the `/me/profile` personal-topic leak regression |
| `test_learning_authoring_review.py` | Phase E Batch C: question create/update with optimistic concurrency and authorization, rubric create/versioned update/catalogue scoping, review queue/detail/evidence, accept/correct resolution, invalid/duplicate/stale resolution, unauthorized review, and audit |

### Integration scenario (Checkpoint F)

`test_documents_workflow_e2e.py` exercises the **real application stack**, not a
test-only reimplementation: authenticated multipart HTTP upload, the real
private object store, the real SQLite session, the real durable job queue, and
the registered `document.process` / `document.ocr` / `document.segment`
handlers.

Two boundaries are honest and deliberate, and are recorded rather than papered
over:

- **OCR now has an API trigger.** `POST /api/v1/documents/{id}/ocr` schedules
  recognition (202, owner-scoped, audited), and the end-to-end suite exercises
  upload → preprocess → OCR through that route. The Checkpoint D service-level
  tests still call `ingestion.enqueue_ocr` directly for pipeline detail.
- **The OCR text is fixture-derived, not recognized.** The genuine `fake`
  provider still runs the real line extractor and the real coordinate mapper, so
  geometry, provenance and persistence are genuinely exercised. Nothing in this
  suite supports any claim about TrOCR accuracy, which stays unverified because
  the weights cannot be downloaded in this environment.

### Segmentation scenarios (Checkpoint E)

`test_documents_segmentation.py` enumerates 22 scenarios, indexed in its module
docstring (S01–S22). S01–S15 drive `BaselineSegmenter` with synthetic
`RegionInput`/`PageInput` fixtures — no database, model, download, or network.
S16–S21 drive the real queue job over SQLite with hand-written `OcrRegion`
rows (Checkpoints B/C/D concerns are already covered elsewhere, so segmentation
consumes persisted evidence directly). S22 exercises the HTTP surface:
authentication, ownership, validation, tenant isolation, and audit.

```powershell
$env:PYTHONPATH="backend"
python -m pytest backend/tests/test_documents_segmentation.py -q
```

The fixtures are deliberately synthetic. **They do not establish segmentation
accuracy on real documents** — there is no labeled benchmark, and the rules are
documented heuristics, not a document-understanding model.

### Knowledge graph and overview (Phase E Batch B)

`test_graph_and_overview.py` (11 tests) covers the two new read-only endpoints
and the profile-scoping regression:

- **Graph retrieval** — real stored `Concept`/`ConceptRelationship` rows,
  visible-topic scope, an authorized `topic_id` filter, limit bounds and invalid
  parameters, unchanged `status`/`confidence`/evidence, empty data, and
  cross-tenant isolation (another user's topic returns no nodes and cannot be
  requested).
- **Overview aggregates** — document counts are owner-scoped, topics/questions
  use the visible-topic rule, assessments/retention/mastery are learner-scoped,
  mastery distribution and strong/attention comparisons are returned with the
  provisional note, activity contains only persisted events, and a new account
  produces honest zeros.
- **Profile leak regression** — a user sees only their own personal topic after
  `build_profile` was scoped through `visible_topic_ids`.

The frontend tests (`KnowledgePage.test.tsx`, 5; `OverviewPage.test.tsx`, 5)
mock `@/services/api`. The Cytoscape canvas deliberately skips initialization
when its container has no measurable size (jsdom), so the graph assertions run
against the **accessible list/table fallback** that carries the same nodes,
edges, selection and details. They verify rendering and real counts, selection
and the details panel (description, evidence, provisional mastery, detail link),
search/status filtering, empty and failure/retry states; and for the overview,
real metrics, the provisional disclaimer and distribution, persisted activity
links, next actions, empty account, and failure/retry. The canvas itself is not
pixel-tested, and no browser E2E suite exists.

### Question/rubric authoring and human review (Phase E Batch C)

`test_learning_authoring_review.py` (13 tests) drives the authoring and review
HTTP surface over the real app + SQLite:

- **Question authoring** — personal-topic creators can create a question
  without an org; org topics require `faculty`+; update uses `expected_version`
  and a stale edit returns `409`; the version increments; search/type filters
  and pagination return only visible questions; learners never receive the
  answer key.
- **Rubric authoring** — create and versioned update, duplicate criterion-id
  rejection, points validation, authorable-topic catalogue scope, and the
  guarantee that a historical attempt keeps the rubric version it was graded
  with.
- **Human review** — the queue is scoped to authorable topics (empty for a
  learner), detail returns the response, criterion, machine result, evidence and
  history; accept and correct both preserve the machine value and recompute the
  attempt's final score; invalid scores, duplicate resolution and a stale
  `review_revision` return `409`; an unauthorized reviewer gets `403`; every
  resolution appends an audit entry.

The frontend tests (`QuestionEditorPage` 6, `RubricEditorPage` 4,
`RubricCataloguePage` 3, `ReviewQueuePage` 4, `ReviewDetailPage` 6, plus 2 new
`QuestionDetailPage` tests) mock `@/services/api`. They pin client validation,
duplicate-submit prevention, the optimistic-concurrency token, authorization
messaging, unsaved-change handling, ordered criterion editing, the
authoring-scoped empty states, status/search filters through real query
parameters, corrected-score range validation, the 409 conflict reload, and the
machine-vs-human score display (`final_points ?? points`).

## Test design principles

- **No network in tests.** `test_retrieval.py` injects a fake `httpx` transport
  and a fake DNS resolver, so SSRF and robots behavior are verified without real
  egress. This is why `RetrievalClient` accepts `transport=` and `resolver=`.
- **Real FK constraints.** Tests create real `User`/`Topic` rows rather than
  string literals for foreign keys, so referential integrity is actually
  exercised.
- **Fresh DB per test.** The `db_session` fixture creates and drops tables per
  test, so tests are order-independent and isolated.
- **No fabricated data.** Tests assert honest behavior — including the
  `insufficient_evidence` and fail-loud paths — rather than happy-path-only
  assertions.

## Schema / migration verification

Migrations are checked against the ORM metadata by:

```powershell
$env:PYTHONPATH="backend"
python -m alembic upgrade head   # against a scratch SQLite DB
python scripts/verify_migration.py <db_path>
```

`scripts/verify_migration.py` compares the migrated table set to
`Base.metadata` and fails if any table is missing or extra.

### Checkpoint F re-validation

Re-run against a dedicated scratch database, all clean:

| Check | Result |
| --- | --- |
| Full revision chain | 5 revisions, single head `d2f6b81c4e07` (no branches) |
| Fresh `alembic upgrade head` | 5 upgrades applied, exit 0 |
| Stepwise `alembic downgrade base` | 5 downgrades applied, exit 0 |
| Re-`upgrade head` after downgrade | 5 upgrades re-applied, exit 0 |
| `verify_migration.py` | 33 expected / 34 migrated (incl. `alembic_version`) — **OK: matches model metadata** |
| `verify_region_uid.py` | `region_uid` present, `(page_id, region_uid)` unique — **OK** |

Dedupe and integrity protections confirmed present in the **migrated** schema
(inspected via `PRAGMA`, not just the ORM definitions):

- `document_segments` — `UNIQUE(document_id, segment_uid)`, 2 CHECK, 3 FK
- `segment_regions` — `UNIQUE(region_id)` and `UNIQUE(segment_id, position)`, 1 CHECK, 2 FK
- `segment_reviews` — `UNIQUE(segment_id, revision)`, 1 CHECK, 2 FK
- `ocr_regions` — `UNIQUE(page_id, region_uid)`, 2 CHECK, 2 FK
- `document_pages` — `UNIQUE(document_id, page_number)`, 2 CHECK, 1 FK

**PostgreSQL validation (now performed).** The full Alembic chain and the full
backend suite run against a real PostgreSQL 16 server, locally and in CI. The
specific concerns previously listed are resolved and covered:

- The `CURRENT_TIMESTAMP` server default renders valid PostgreSQL DDL; the full
  chain applies from an empty database to head `b5d2f8a91c47`.
- `jobs.claim_next` uses `FOR UPDATE SKIP LOCKED` on PostgreSQL, and a regression
  test proves two workers claim distinct rows and that an expired lease is
  reclaimed.
- `op.batch_alter_table(...)` migrations apply successfully on PostgreSQL.
- `sa.JSON()` columns, timezone-aware timestamps, foreign-key cascades, unique
  idempotency, and transaction rollback have dedicated PostgreSQL tests.
- Pool settings in `backend/app/db.py` are exercised by the PostgreSQL run.

`scripts/verify_migration.py` inspects the migrated PostgreSQL schema (35 tables
including `alembic_version`, all mapped columns) and asserts the database is at
the single migration head. CI runs the same checks in the `postgres` job.

## What is **not** covered (honest gaps)

- **PostgreSQL 16 only.** The full suite and migration chain pass on
  PostgreSQL 16; other major versions and provider-specific behaviour (backup,
  replication, managed-service tuning) are not exercised.
- **No load / performance tests.**
- **No fuzzing** of the retrieval or extraction parsers.
- **No segmentation accuracy benchmark.** Checkpoint E is verified for
  *behavior* (structure, ordering, coverage, idempotency, reviewer
  preservation) on synthetic fixtures only. Its precision/recall on real
  documents is unmeasured and **not claimed**.
- **Segmentation on real OCR output is untested end to end** — the Checkpoint D
  TrOCR model weights still cannot be downloaded in this environment (see
  [`feature-status.md`](product/feature-status.md)), so no real region set has
  been run through the segmenter.
- **Segmentation tables are covered on PostgreSQL** by the full-suite run and
  the migration/column verification; there is still no real-document accuracy
  benchmark.
- **Dependency audits, SAST, and secret scanning run in CI.** The frontend job
  gates on `npm audit --omit=dev --audit-level=high` (plus an informational full
  audit); the backend job gates on bandit at medium severity and above, reports
  an all-severity bandit run informationally, and reports `pip-audit`
  informationally — see [Continuous integration](#continuous-integration).
  Gitleaks scans the full git history. There is no fuzzing in CI.
- **Frontend tests are component-level only.** 68 Vitest + Testing Library
  tests in 14 files cover protected-route redirect, question catalogue
  list/empty/error +
  retry, learner answer-key redaction, attempt creation → submission →
  persisted results, the no-rubric guard, the document stage timeline, deletion
  honesty (202 vs. 404), segment confirm/correct, the Phase E shell (active
  navigation, breadcrumbs, account menu and Escape dismissal, persisted sidebar
  collapse, mobile drawer), the knowledge-graph workspace (real node/edge
  counts and relationship semantics, selection/details/evidence, search and
  status filters, empty state, load failure + retry), and the overview dashboard
  (real metrics, provisional-mastery disclaimer/distribution, persisted
  activity links, next actions, new-account empty state, failure + retry). They
  mock `@/services/api`, so they do **not** exercise the real network, token
  refresh, or backend authorization. There is no browser end-to-end suite in CI;
  those flows were verified by the manual live runs recorded in
  [`product/feature-status.md`](product/feature-status.md). The shell was also
  checked once against a live authenticated session through the accessibility
  tree and computed styles; that check is not automated.
- **Sandbox escape testing.** The sandbox is known to be escapable, which is why
  it is off by default and refused in production. See
  [`security.md`](security.md).
- **Deletion is covered over HTTP and through the real queue.**
  `test_documents_ocr_trigger_and_deletion.py` exercises
  `DELETE /documents/{id}` (202, idempotent while pending, owner-scoped 404,
  audited), `POST /documents/{id}/ocr` (202 on eligibility, 409 before
  preprocessing, the active job returned instead of a second schedule, owner
  scope, audit), `POST /documents/{id}/process` (retry after failed preparation), the purge pipeline (storage objects removed before rows,
  tombstone, retry-safety, refusal for non-pending documents, lost-lease stop,
  tenant isolation), a delete that races in-flight preprocessing/OCR/
  segmentation jobs, and one full dispatch through `job_service.run_once` with
  the registered `document.purge` handler. Purge behaviour also runs in the
  PostgreSQL full-suite job.
- **The upload → preprocess → OCR transition is exercised over HTTP** in
  `test_documents_workflow_e2e.py`, which posts to the real OCR trigger and
  then runs the registered handler.
- **No authorization tests existed for the topics/learning surface before this
  checkpoint.** Two P0 cross-tenant defects were found and fixed
  (`test_cross_tenant_authorization.py`), but coverage there is still narrow —
  it targets the specific defects rather than a full role/tenant matrix.
- **Job queue concurrency is validated on PostgreSQL.** Two concurrent claimers
  get distinct rows via `FOR UPDATE SKIP LOCKED`, and an expired lease is
  reclaimed; these are covered by `test_postgres_integration.py`. On SQLite the
  clause is a no-op, so multi-worker claim races are intentionally not claimed
  there. The live Compose stack was also smoke-tested with two worker replicas.

## Continuous integration

`.github/workflows/ci.yml` runs on pushes to `main` and on pull requests, as
five jobs:

**`checks` (Python 3.12)**

1. **flake8** — style/lint.
2. **isort** — import order (check-only).
3. **mypy** — static types.
4. **alembic upgrade head** + `scripts/verify_migration.py` — migration applies
   and matches the ORM metadata.
5. **pytest** — the full test suite, against SQLite (no external services). CI
   installs the documented `pdf` extra so the preprocessing tests keep their
   real `pypdfium2` rasterization coverage.
6. **bandit (medium+)** — SAST, gating.
7. **bandit (all severities)** — informational; low-severity findings are
   reviewed rather than suppressed.
8. **pip-audit** — informational only (`continue-on-error: true`).

**`postgres` (Python 3.12 + PostgreSQL 16)**

1. Starts `postgres:16-alpine` and an `adobe/s3mock` S3-compatible service as
   job services.
2. **`alembic upgrade head`** against PostgreSQL — full chain from empty.
3. **`scripts/verify_migration.py`** against PostgreSQL — tables, columns, and
   single-head assertion.
4. **pytest** — the full backend suite with `DATABASE_URL` pointing at
   PostgreSQL. PostgreSQL-specific and S3-service tests run here instead of
   skipping; SQLite coverage remains in `checks`.

**`containers`**

1. Builds `docker/backend.Dockerfile` and `docker/frontend.Dockerfile`.
2. Validates all three Compose combinations (`compose.yaml`, `+ compose.s3.yaml`,
   `+ compose.smoke.yaml`).
3. Container security checks: both images run non-root; `pytest` must not be
   importable in the backend runtime image.
4. Starts the disposable `compose.smoke.yaml` stack and runs
   `scripts/smoke_deployment.py` against it, then tears it down.

**`security`**

1. **gitleaks** — scans the full git history, gating. The single audited false
   positive (a deterministic test-only `SECRET_KEY` in the pytest fixture) is
   recorded with its rationale in `.gitleaksignore`; current code also carries
   an inline `# gitleaks:allow` on that line.

**`frontend` (Node 24)**

1. `npm ci`.
2. `npm run typecheck` — TypeScript, gating.
3. `npm run test` — Vitest component/unit tests, gating.
4. `npm run build` — production build, gating.
5. `npm audit --omit=dev --audit-level=high` — **gating** production dependency
   audit.
6. `npm audit` (full, including dev tooling) — informational only.

CI includes **SAST**, **full-history secret scanning**,
**dependency-vulnerability scanning**, **PostgreSQL integration tests**, and a
**disposable deployment smoke test** as described above. It does **not** include
fuzzing, browser end-to-end tests, or load/performance tests.

## Adding tests

1. Put them in `backend/tests/test_<area>.py`.
2. Use the `db_session` / `client` fixtures from `conftest.py`; create real
   parent rows for any foreign key.
3. Keep them hermetic: no network, no wall-clock sleeps beyond what is needed,
   no reliance on test ordering.
4. Assert honest behavior — if a feature is provisional, assert the provisional
   contract (e.g. `insufficient_evidence`) rather than a confident result.
