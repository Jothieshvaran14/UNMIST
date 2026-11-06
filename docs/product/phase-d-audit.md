# Phase D audit — knowledge-to-assessment workflow

Audited at commit `0337104` (Phase C complete). Every row below was checked
against the code, not against documentation. "Verified working" means a route
or service exists **and** has executed test coverage; "partially implemented"
means something real exists but the user-facing workflow cannot be completed;
"missing" means no implementation; "blocked" means implementation is
deliberately not possible in this environment.

## Method

- Backend: every route module under `backend/app/api/v1/` (49 v1 routes),
  their services, models, schemas, and the tests that exercise them.
- Frontend: every route in `frontend/src/App.tsx`, the API client
  (`frontend/src/services/api.ts`), and page-level call sites.
- CI: `.github/workflows/ci.yml` (only workflow in the repository).
- Live state: the development SQLite database.

## Gap matrix (baseline at audit time)

### Knowledge topics, source catalogue, and source evidence

| Capability | Status | Evidence |
| --- | --- | --- |
| Create / list / read topics with viewer scoping | ✅ verified working | `POST/GET /api/v1/topics`, `GET /topics/{id}`; `test_cross_tenant_authorization.py` (3 HTTP tests lock the scoping) |
| Ingest a source (licence gate → fetch → passages → provenance) | ⚠️ partially implemented | `POST /topics/{id}/sources` → `services/knowledge/ingestion.py`; service-level coverage only (`test_retrieval.py` 10, `test_extraction.py` 6) — **no HTTP test** |
| Read the source catalogue | ❌ missing | No `GET /topics/{id}/sources`, no `GET /sources/{id}` |
| Read source passages / evidence | ❌ missing | `SourcePassage` is never returned by any route |
| Topic update / delete | ❌ missing | No `PATCH`/`DELETE /topics/{id}` |
| Org-owned topics | ❌ missing | `create_topic` hard-codes `org_id=None` (`knowledge.py:54`) |

### Question catalogue

| Capability | Status | Evidence |
| --- | --- | --- |
| Create a question | ✅ verified working | `POST /api/v1/questions`; object-level authz tested |
| Read a question with object-level authz | ⚠️ partially implemented | `GET /questions/{id}`; cross-tenant denial tested — but `reference_answer` + `checks` (the answer key) are returned to **every** reader of the topic |
| List questions (catalogue) | ❌ missing | No `GET /questions`, no topic-scoped listing |
| Question update / delete / versioning | ❌ missing | `Question.version` is never incremented |
| Question-level evidence links | ❌ missing | No passage/claim link on `Question` |

### Rubrics

| Capability | Status | Evidence |
| --- | --- | --- |
| Create a rubric version | ✅ verified working | `POST /questions/{id}/rubrics`; tested in `test_cross_tenant_authorization.py` |
| List rubric versions | ⚠️ partially implemented | `GET /questions/{id}/rubrics` — returns every version's `check.expected` and `acceptable_alternatives` to any topic reader |
| Edit criteria after creation | ❌ missing | Only "create a new version" exists; no `PATCH`, no per-criterion endpoints |
| Single-rubric read | ❌ missing | No `GET .../rubrics/{id}` |
| Rubric UI | ❌ missing | No frontend route or component |

### Assessment attempts and evaluation

| Capability | Status | Evidence |
| --- | --- | --- |
| Create attempt (idempotency key) | ✅ verified working | `POST /api/v1/assessments` |
| Submit + deterministic criterion-level grading | ✅ verified working | `POST /assessments/{id}/submit` → `services/learning/grading.py`; 9 service tests in `test_grading.py` (numeric, exact, contains, regex, code, sandbox, prose evidence) |
| Read an attempt with criterion results | ✅ verified working | `GET /assessments/{id}`, owner-scoped |
| List attempts | ❌ missing | No `GET /assessments`; history only via `GET /me/profile` |
| Human review of flagged criterion results | ❌ missing | `review_status="review"` is written but no route can resolve it |
| Assessment-taking UI | ❌ missing | `AssessmentsPage` is a read-only history table; no attempt can be started from the SPA |
| Grading accuracy claim | ⚠️ unmeasured | Deterministic checks are tested for behaviour; no labelled evaluation of grading accuracy exists |

### Knowledge graph

| Capability | Status | Evidence |
| --- | --- | --- |
| Build graph versions, list versions, roll back | ⚠️ partially implemented | Routes + 5 service tests (`test_graph_service.py`); no HTTP tests |
| Node/edge retrieval | ❌ missing | `GraphVersionResponse` carries counts only; concepts/relationships are never exposed |
| Graph visualization | ❌ missing | `KnowledgePage` states the API exposes no node/edge list |

### Retention

| Capability | Status | Evidence |
| --- | --- | --- |
| Due-review query | ✅ verified working | `GET /learners/me/reviews/due`; 5 service tests |
| Record a review (SM-2) | ✅ verified working (API) | `POST /learners/me/reviews/{id}`; no frontend consumer |
| Schedule create / edit / suspend | ❌ missing | Schedules are created server-side only; no CRUD routes |
| Review-submission UI | ❌ missing | `RetentionPage` is read-only by design |

### Documents (context)

| Capability | Status | Evidence |
| --- | --- | --- |
| Upload → preprocess → OCR → segment → review | ✅ verified working | Phase C; live browser E2E + 281 backend tests |
| Deletion with tombstone + audit | ✅ verified working | Phase C; live E2E + purge tests |
| Server-side search | ❌ missing | `GET /documents` accepts `limit`/`offset`/`org_id` only; the SPA filters the loaded page client-side |

### Platform and CI

| Capability | Status | Evidence |
| --- | --- | --- |
| Backend lint / isort / mypy / migrations / tests | ✅ verified working | CI job `checks`, green on run `42250874579` (all three jobs) |
| Frontend typecheck / component tests / production build / prod dependency audit | ✅ verified working | CI job `frontend`; Vitest suite of 17 tests in 6 files runs as a gating step |
| Frontend test suite | ✅ verified working (component-level) | Vitest 2.1.9 + Testing Library (jsdom); `npm run test`; API client mocked, so this does not prove server behaviour |
| SAST | ✅ verified working | Bandit medium/high gates; all-severity run is informational (low findings reviewed, not suppressed) |
| Secret detection | ✅ verified working | Gitleaks full-history scan; one audited test-only false positive in `.gitleaksignore` |
| Backend dependency audit | ⚠️ informational | `pip-audit` runs with `continue-on-error` (no hash pinning) |

### Blocked in this environment

| Capability | Status | Reason |
| --- | --- | --- |
| Genuine TrOCR inference | 🚫 blocked | Model weights cannot be downloaded; only the labelled `fake` test double is available |
| PostgreSQL validation | 🚫 blocked | No server provisioned; nothing may be claimed beyond SQLite |
| LLM-backed extraction | 🚫 blocked by design | `LLM_PROVIDER=none` fails loudly |
| IAM / dataset terms verification | 🚫 blocked | No authoritative source available offline |

## Selected workflow

**Knowledge → assessment (RubricLens + LearnTrace).** It is the product's core
promise and the only major flow with *zero* user interface: the backend can
create questions, rubric versions, attempts and criterion-level results, but a
user cannot browse a question, read its rubric, answer it, or see a result.
Every other gap is narrower (graph rendering, retention CRUD, search) or
environment-blocked.

The workflow to complete:

1. Browse topics and questions (new catalogue endpoint + UI).
2. Open a question: prompt, provenance, and the topic's source evidence
   (new read endpoints for the source catalogue and passages).
3. Inspect the rubric and its criteria (answer-bearing fields redacted for
   learners).
4. Start an attempt and submit an answer.
5. Server-side deterministic grading (existing `grading.py`).
6. Criterion-level results, feedback and evidence spans (existing payload).
7. Persisted attempts visible after refresh and re-login (new attempt list).
8. Owner/tenant authorization at every step (existing rules, extended to the
   new routes and verified with HTTP tests).

## Execution plan

| Batch | Deliverable |
| --- | --- |
| 1 | This audit; committed and pushed on its own |
| 2 | Catalogue + evidence APIs, answer-key exposure policy, attempt list, the two UI pages, HTTP journey tests |
| 3 | Vitest + Testing Library setup; regression tests for auth, error/empty states, question/rubric rendering, assessment submission, and Phase C document flows; run in CI |
| 4 | Secret detection + SAST in CI, frontend tests gating, documented rationale for informational checks |
| 5 | README / feature-status / checklist updates, final verification, release commit |

## Status after Batch 2

Batch 2 closed the "zero UI" gap for the selected workflow. Delivered and
verified at the HTTP/API level and in a live browser run:

- `GET /questions` (topic-scoped catalogue, never carries the answer key) and
  `GET /assessments` (the caller's own attempt history).
- `GET /questions/{id}` now withholds `reference_answer` and `checks` from
  learners (`reference_visible=false`); `GET /questions/{id}/rubrics` withholds
  `check` and `acceptable_alternatives` (`checks_visible=false`). Authors
  (superuser, personal-topic creator, or org role ≥ `faculty`) still see them.
- `GET /topics/{id}/sources` and `GET /topics/{id}/passages` expose only
  recorded ingestion provenance and stored text.
- `POST /topics` accepts an optional `org_id`; creating an organization topic
  requires role ≥ `faculty` (or superuser) and a real organization.
- SPA routes `/questions`, `/questions/:id`, and `/knowledge/:id` complete the
  journey: catalogue → prompt/provenance → rubric → attempt → deterministic
  grading → criterion results and persisted history.

Two genuine defects were found and fixed during the live run:

1. **Numeric evidence spans cited text that did not occur.** The checker
   searched for `str(float)` (`"4.0"`) instead of the matched token (`"4"`), so
   a passing numeric check produced an empty span. It now cites the actual
   match offsets and text.
2. **Multi-element checks broke the `evidence_spans` contract.** `contains_all`,
   `contains_any` and `prose_evidence` returned a mapping of item → span, which
   was persisted as a single malformed span (`text` missing). Grading now
   normalises checker evidence into the documented list of spans.

Still open, and deliberately not claimed: question/rubric authoring UI, human
resolution of `review_status="review"`, grading-accuracy evaluation against a
labelled set, graph node/edge rendering, and PostgreSQL validation.

## Status after Batch 3

Batch 3 added a frontend regression suite and made it gating in CI.

- **Toolchain:** `vitest@2.1.9` (the Vite 5–compatible major) with
  `@testing-library/react`, `jest-dom`, `user-event`, and `jsdom`. Config lives
  in `frontend/vitest.config.ts`; shared cleanup in `frontend/src/test/setup.ts`.
- **17 tests in 6 files**, all passing locally; the same command gates the CI
  `frontend` job:
  - protected-route redirect (`App.test.tsx`);
  - catalogue list, empty state, and error + retry
    (`QuestionCataloguePage.test.tsx`);
  - learner answer-key/rubric redaction, attempt → submit → persisted criterion
    results and evidence spans, and the no-rubric guard
    (`QuestionDetailPage.test.tsx`);
  - stage attribution and separate OCR/segmentation/review axes
    (`DocumentDetailPage.test.tsx`);
  - deletion honesty: a 202 never claims completion, and navigation happens only
    after reads return 404 (`DocumentDetailPage.delete.test.tsx`);
  - segment confirm/correct mutations show only server-confirmed revisions
    (`SegmentWorkspacePage.test.tsx`).
- **Honest scope:** every test mocks `@/services/api`. The suite proves UI
  state handling and request payloads, not server authorization, real network
  behaviour, or grading correctness. Those remain covered by the backend suite
  and the documented live browser run.
- **No production impact:** the production `npm audit --omit=dev
  --audit-level=high` gate still passes; the only findings remain the two
  pre-existing moderate `react-router` advisories.

## Status after Batch 4

Batch 4 added security scanning and documented the gating rationale.

- **Secret detection:** a new `security` CI job runs `gitleaks` over the full
  git history (a removed secret still matters if it remains in history). One
  audited false positive — the deterministic test-only `SECRET_KEY` in
  `backend/tests/conftest.py` — is recorded with its rationale in
  `.gitleaksignore`; the current line also carries `# gitleaks:allow`. A local
  full-history scan reports **no leaks**; CI runs the same pinned image.
- **SAST:** bandit runs in the `checks` job. Medium/high findings gate; the
  all-severity run is informational so reviewed low-severity findings (asserts
  in operator scripts, the sandbox subprocess call, test-only passwords) remain
  visible rather than suppressed. The initial run found four medium `B615`
  findings: TrOCR loaded `from_pretrained()` without an immutable revision.
  This was fixed, not waived — the default checkpoint is now pinned to the
  verified Hugging Face commit `eaacaf452b06415df8f10bb6fad3a4c11e609406`
  (`OCR_MODEL_REVISION`), and custom model IDs must supply their own revision.
- **Dependency vulnerabilities:** the production `npm audit` gate is unchanged;
  `pip-audit` and the full `npm audit` remain informational because the pinned
  Python tree has advisories without fixed releases and the frontend dev
  toolchain carries known advisories. Both are documented rather than hidden.
- **Already-gating checks:** backend lint/isort/mypy/migration/tests and
  frontend typecheck/tests/build continue to gate.

## Phase D completion (Batch 5)

Phase D shipped the knowledge-to-assessment journey end to end:

- catalogue and source-evidence APIs, attempt history, org-topic creation, and
  learner answer-key redaction (Batch 2);
- the SPA journey `/knowledge/:id` → `/questions` → `/questions/:id`, with
  rubric display, attempt submission, deterministic criterion results and
  persisted history (Batch 2);
- two genuine grading-evidence defects fixed (numeric token spans and
  multi-element span normalization) (Batch 2);
- a 17-test frontend regression suite, gating in CI (Batch 3);
- bandit SAST and full-history gitleaks scanning, plus a pinned TrOCR model
  revision (Batch 4).

### Verified final state

- Backend: **296 passed, 1 skipped** on Python 3.10 / SQLite.
- Frontend: **17 passed** in 6 Vitest + Testing Library files.
- CI: run `42250874579`, all three jobs (`checks`, `security`, `frontend`) green,
  every step successful.
- Production dependency audit: `npm audit --omit=dev --audit-level=high` passes;
  the two moderate `react-router` advisories remain deferred.
- Secret scan: full history clean; the one audited test-only false positive is
  documented in `.gitleaksignore`.
- SAST: bandit medium+ clean; the all-severity run is informational.

### Remaining limitations

- Question/rubric **authoring** is API-only; the SPA can consume but not create
  questions or rubrics.
- Human resolution of `review_status="review"` (grading review) has no route or
  UI.
- Grading **accuracy** has not been evaluated against a labelled set; only
  deterministic checker behaviour is tested.
- PostgreSQL remains unvalidated; the suite is SQLite-only.
- Genuine TrOCR inference is still unverified here (weights egress-blocked), and
  the IAM training-data terms remain unconfirmed.
- No browser end-to-end suite in CI; the live journey was verified manually.
- No fuzzing or license-policy gate.

### Recommended next batch

A coherent next batch would be **question/rubric authoring plus human grading
review**: authoring UI over the existing API, a route to resolve
`review_status="review"`, and HTTP tests for both. That closes the remaining
authoring/review gap without changing the assessment contract. It has not been
started.

