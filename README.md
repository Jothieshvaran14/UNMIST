# Unmist

**Evidence-based knowledge intelligence for learners and institutions.**

Unmist turns source material into an auditable knowledge graph, then uses that
graph to drive assessment, mastery estimation, prerequisite-gap diagnosis, and
spaced retention. Every generated statement is tied back to a cited source
passage; when evidence is missing the system returns `insufficient_evidence`
instead of guessing.

---

## Problem statement

Learners and instructors work across documents, quizzes, and revision schedules
that rarely connect to each other. Study tools tend to produce answers without
showing where those answers came from, and there is no reliable way to see which
prerequisite a learner is actually missing.

Unmist is built for:

- **Learners** — review material with citations back to the original passage,
  see mastery state, and get told which prerequisite gap is blocking progress.
- **Instructors / institutions** — ingest material they are permitted to use,
  keep an auditable graph of what was derived, and assess with deterministic
  checks rather than opaque scoring.

The design principle throughout is that **the system must not invent evidence**.
Where a capability does not exist, the API and the UI say so explicitly instead
of returning a plausible-looking guess.

---

## Current status

This is a working prototype with a tested backend and a functional web client.
It is **not** production-ready. See [Known limitations](#known-limitations) —
several items there are load-bearing, not decoration.

| Area | State | Notes |
| --- | --- | --- |
| Auth (register/login/refresh/logout) | ✅ working | Argon2id passwords, HS256 access tokens, opaque rotating refresh tokens; replaying a rotated token ends that session |
| Organizations & RBAC | ✅ working | Owner/admin/member roles, server-side authorization on every org route |
| Source & license enforcement | ✅ working | Ingestion blocked unless the source license permits it |
| SSRF-safe retrieval | ✅ working | Host allowlist, private-IP blocking, robots.txt, size/redirect/time limits |
| Deterministic extraction | ✅ working | Sentence/keyword baseline; LLM path fails loudly when unconfigured |
| Knowledge graph build & versioning | ✅ working | Immutable published versions, validation, rollback |
| Knowledge graph workspace | ✅ working | Read-only `GET /graph`; interactive canvas with a list/table fallback; stored edges labelled by status, confidence and evidence; provisional mastery |
| Durable job queue | ✅ working | DB-backed, idempotent, claim/lease/run semantics |
| Document upload & preprocessing | ✅ working | Magic-byte validation, image normalization, optional PDF rasterization |
| Questions, rubrics, grading | ✅ working | Deterministic checks (numeric/exact/contains/regex/code/prose); immutable rubric versions |
| Question & rubric authoring UI | ✅ working | `/questions/new`, `/questions/:id/edit`, `/rubrics`; client + server validation, optimistic concurrency, author-only answer key |
| Human grading review | ✅ working | `/assessments/review`; accept or correct a flagged criterion, machine result preserved, single-shot 409 conflicts, append-only history |
| Knowledge-to-assessment UI | ✅ working | `/knowledge/:id` → `/questions` → `/questions/:id`; learner answer key redacted; attempts persisted |
| Question/answer segmentation | ✅ working | Deterministic rule baseline over OCR regions; no accuracy claim |
| Spaced retention | ✅ working | SM-2-style scheduling, due-review queries |
| Portfolios & public profiles | ✅ working | Curated items, public read-only endpoint |
| Audit log | ✅ working | Append-only events with secret redaction |
| Migrations | ✅ working | 7 chained revisions, single head `a8c4e1f70b36`, verified against SQLite and PostgreSQL |
| Web frontend | ✅ working | React SPA with a dark evergreen design system; 59 Vitest component tests; see below |
| Production containers | ✅ built + smoke-tested locally | Non-root API/worker and nginx SPA images; Compose stack with PostgreSQL, migrations, worker, private storage |
| Deployment smoke test | ✅ locally verified | Disposable end-to-end flow; restart-in-flight and two-worker runs passed |
| Overview dashboard | ✅ working | `GET /overview`; real owner/learner-scoped counts, provisional mastery distribution, persisted recent activity |
| OCR / handwriting | ⚠️ provisional | Provider-neutral pipeline implemented; TrOCR is opt-in and **unverified here** |
| Mastery estimation (BKT) | ⚠️ provisional | Bayesian Knowledge Tracing, **uncalibrated** (`provisional-v1`) |
| Code sandbox | ⚠️ off by default | Development only; **not** an isolation boundary, so production refuses to enable it. `code` criteria go to human review instead |
| PostgreSQL | ✅ validated locally + CI | PostgreSQL 16: full suite 387 passed / 1 skipped; PostgreSQL-specific regression tests; CI `postgres` job |
| LLM integration | ❌ not configured | `LLM_PROVIDER=none` default; boundary fails loud by design |
| Document deletion | ✅ working | `DELETE /documents/{id}` → purge job → tombstone + audit; UI confirm modal reports success only on 404 |
| Document OCR trigger (UI) | ✅ working | `POST /documents/{id}/ocr` wired to the detail page; eligibility/conflict/pending states mirror the API |
| CI security scanning | ✅ working | Full-history secret scan (gitleaks), SAST (bandit medium+ gate), dependency audits (`npm audit` prod gate, informational `pip-audit`) |

Per-feature detail with test evidence: [`docs/product/feature-status.md`](docs/product/feature-status.md).

---

## Architecture

Modular monolith with three runtime pieces:

```
Browser ──> React SPA (Vite dev :5173 / nginx :8080)
              │  same-origin /api ──┐
              ▼                     ▼
        FastAPI app (:8000) ──> SQLAlchemy ──> PostgreSQL 16 (production)
              │                              SQLite (dev/test)
              │  enqueues jobs                     ▲
              ▼                                    │ claim + lease
        Background worker (app.workers.runner) ────┘
              │
              └──> Private object store (local volume or S3-compatible)
```

The production-like Compose stack also runs a one-shot `migrate` service before
any API or worker replica starts. See [`docs/deployment.md`](docs/deployment.md).

- **API layer** — FastAPI routers mounted under `/api/v1`, thin; authorization
  is a dependency, not an afterthought.
- **Service layer** — business logic (ingestion, extraction, graph, grading,
  mastery, retention, documents) lives in `backend/app/services/`.
- **Worker** — polls a durable DB-backed queue and runs `document.process`,
  `document.ocr`, `document.segment`, and `graph.build` with lease, retry, and
  cancellation semantics.
- **Storage** — originals and derived page images under `data/storage/`, never
  exposed through the API (no storage key or path is ever returned).

Component map: [`docs/architecture.md`](docs/architecture.md). Requirement →
code → test mapping: [`docs/requirements-traceability.md`](docs/requirements-traceability.md).

---

## Technology stack

**Backend**

| Layer | Choice |
| --- | --- |
| Language | Python 3.10+ |
| Web framework | FastAPI 0.144 / Starlette 1.3 |
| Validation | Pydantic 2.12 |
| ORM | SQLAlchemy 2.0 |
| Migrations | Alembic 1.11 |
| Database | SQLite (dev/test), PostgreSQL 16 (validated for production use locally and in CI) |
| Passwords | Argon2id via `argon2-cffi` |
| Tokens | HS256 JWT (`python-jose`) + opaque rotating refresh tokens |
| HTTP client | `httpx` (SSRF-guarded retrieval) |
| Documents | Pillow (images), PyPDF2 (validation), optional `pypdfium2` (PDF rasterization) |
| OCR (optional) | `torch` + `transformers` (TrOCR), CPU-capable |
| Server | uvicorn |

**Frontend** (`frontend/`)

| Layer | Choice |
| --- | --- |
| Framework | React 18 + TypeScript 5.6 |
| Build | Vite 5 |
| Routing | react-router-dom 6 |
| Icons | lucide-react |
| Styling | Plain CSS with centralized design tokens — dark-first evergreen forest, no UI framework |

**Tooling**: flake8, isort, mypy, pytest, pytest-cov.

---

## Repository structure

```
.
├── backend/
│   ├── app/
│   │   ├── api/v1/          # routers: auth, orgs, knowledge, learning, profiles, documents
│   │   ├── models/          # SQLAlchemy models (34 tables)
│   │   ├── schemas/         # Pydantic request/response contracts
│   │   ├── security/        # passwords, tokens, RBAC
│   │   ├── services/        # business logic
│   │   │   ├── documents/   # ingestion, preprocess, ocr/, segmentation/
│   │   │   ├── knowledge/   # extraction, graph, retrieval, sources
│   │   │   ├── learning/    # grading, mastery, diagnosis, sandbox
│   │   │   ├── evaluation/  # CER / WER reports
│   │   │   └── retention/   # spaced scheduling
│   │   └── workers/         # queue runner + job handlers
│   └── tests/               # 29 test modules
├── frontend/                # React + Vite SPA (own README, .gitignore)
├── migrations/              # Alembic revisions (7, head a8c4e1f70b36)
├── docker/                  # production API/frontend images, entrypoints, nginx
├── scripts/                 # smoke/verify/migration download and evaluation helpers
├── docs/                    # architecture, deployment, database, storage, security, testing
├── compose.yaml             # production-like stack (API, SPA, PG, worker)
├── compose.s3.yaml          # S3-compatible override (local test double)
├── compose.smoke.yaml       # disposable smoke-test override
├── .env.example             # development configuration reference
├── .env.production.example  # production Compose template (no real secrets)
├── requirements.txt         # pinned runtime dependencies
└── requirements-dev.txt     # test/lint/CI-only dependencies
```

---

## Data flow & API surface

All routes are mounted under `/api/v1`. Interactive OpenAPI docs are served at
`/docs` when the server runs.

**Auth** — `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`,
`POST /auth/logout`, `POST /auth/change-password`, `GET /auth/me`

**Organizations** — `POST /orgs`, `GET /orgs/{id}`, `GET /orgs/{id}/members`,
`POST /orgs/{id}/members`, `PATCH /orgs/{id}/members/{user_id}`,
`DELETE /orgs/{id}/members/{user_id}`

**Knowledge** — `POST /topics`, `GET /topics`, `GET /topics/{id}`,
`POST /topics/{id}/builds`, `GET /topics/{id}/builds/{build_id}`,
`GET /topics/{id}/graphs`, `POST /topics/{id}/graphs/rollback`,
`GET /graph`

**Overview** — `GET /overview`

**Learning** — `POST /questions`, `GET /questions` (`search`, `question_type`,
`topic_id`, pagination), `GET /questions/{id}`, `PATCH /questions/{id}`,
`POST /questions/{id}/rubrics`, `GET /questions/{id}/rubrics`,
`GET /rubrics`, `GET /rubrics/{id}`,
`PATCH /questions/{id}/rubrics/{rubric_id}` (creates a new version),
`POST /assessments`, `POST /assessments/{id}/submit`, `GET /assessments/{id}`,
`GET /reviews`, `GET /reviews/{id}`, `POST /reviews/{id}/resolve`,
`GET /learners/me/mastery`, `POST /learners/me/diagnoses`,
`GET /learners/me/reviews/due`

**Profiles** — `GET /me/profile`, `GET|PATCH /me/portfolio/settings`,
`GET|POST /me/portfolio/items`, `GET /portfolios/{public_id}`

**Documents** — `POST /documents/uploads`, `GET /documents`,
`GET /documents/{id}`, `DELETE /documents/{id}`,
`GET /documents/{id}/processing`, `POST /documents/{id}/ocr`,
`GET /documents/{id}/regions`, `POST /documents/{id}/segment`,
`GET /documents/{id}/segmentation`, `GET /documents/{id}/segments`,
`POST /documents/{id}/segments/{sid}/review`

**System** — `GET /api/v1/health`, `GET /healthz`

### Document lifecycle (actual behaviour)

```
upload ──> queued ──> preprocessed ──> ocr_processing ──> segmentation
              │            │                 │                 │
              └ worker     └ page images     └ POST /ocr       └ POST /segment
                                            (recognized content, not verified truth)

DELETE /documents/{id} ──> deletion_pending ──> document.purge job ──> deleted
                            (pipelines skip)    (storage + rows purged,   (tombstone:
                                                 lease-checked)            reads 404)
```

Upload enqueues `document.process`; the worker validates, stores privately, and
preprocesses to page images. `POST /documents/{id}/ocr` schedules recognition
(eligibility-checked: 409 before preprocessing; audited; idempotent while a run
is in flight), and `POST /documents/{id}/segment` schedules segmentation on its
own status axis. `DELETE /documents/{id}` begins a one-way, asynchronous purge:
the document's private storage objects and derived rows are destroyed by the
`document.purge` job, and only then does it become `deleted`.

### Knowledge graph & overview (Phase E Batch B)

`GET /api/v1/graph` is a bounded, read-only projection of the **stored**
`Concept` and `ConceptRelationship` rows — not the immutable graph-version
snapshot, so every node carries a real concept id that can navigate to
`/knowledge/:topicId`. It accepts an optional `topic_id` (authorized with the
same `authorize_topic_access` rule as every other topic read) and a bounded
`limit` (1–2000, default 500). Scope is always `visible_topic_ids(caller)`;
there is no graph write API.

Relationship semantics are explicit:

- Every stored edge is **rule-derived** by the deterministic extractor. The
  default status is `unverified`; `verified` means a human confirmed it.
- `confidence` is the extractor's recorded value (for example
  `prerequisite_of` 0.3, `part_of` 0.5, `related_to` 0.2), not a calibrated
  probability.
- `evidence` records `{passage_id, kind}`; `kind` is `text` (explicit wording) or
  `co_occurrence` (inferred from proximity). The UI distinguishes these and never
  presents an inferred or unverified edge as verified.
- Mastery is the caller's own provisional BKT estimate (`bkt-provisional-v1`),
  joined per concept; it is labelled provisional and uncalibrated.

The canvas uses one maintained library (`cytoscape`) and always renders an
accessible list/table fallback from the same data. Search, relationship-type,
review-status and mastery filters run on the bounded response; only the topic
filter is server-side.

`GET /api/v1/overview` computes aggregates server-side: documents are
owner-scoped (and tenant-scoped when `org_id` is supplied), topics and questions
follow the visible-topic rule, and assessments, retention and mastery are
learner-scoped. Mastery distribution and strong/attention topic comparisons are
explicitly provisional. Recent activity is a bounded list of persisted events,
not a synthetic trend, and next actions link only to existing routes.

---

## Machine-learning / NLP components

Only these are genuinely implemented; each is scoped honestly.

| Component | What it actually does | Status |
| --- | --- | --- |
| **TrOCR handwriting OCR** (`services/documents/ocr/trocr.py`) | Line-level recognition of individual text lines via `transformers`, CPU-capable, lazy-loaded | ⚠️ opt-in and **unverified in this environment** — the weights were not downloadable, so no inference result is claimed |
| **Line detection** (`ocr/lines.py`) | Projection-profile text-line extraction using Pillow only | ✅ tested |
| **Text normalization** (`ocr/normalization.py`) | Explicit, versioned whitespace/sign normalization; keeps units | ✅ tested |
| **Rule-based segmentation** (`segmentation/rules.py`) | Deterministic English/marker heuristics grouping OCR regions into question/subpart/answer candidates | ✅ tested — **no precision/recall claim, no labeled benchmark** |
| **Deterministic extraction** (`knowledge/extraction.py`) | Sentence/keyword baseline producing claims with passage citations | ✅ tested |
| **Concept extraction** (`knowledge/concept_extraction.py`) | Heuristic concepts and prerequisite edges | ✅ tested |
| **Bayesian Knowledge Tracing** (`learning/mastery.py`) | Mastery update with fixed default parameters | ⚠️ **uncalibrated** (`provisional-v1`) |
| **Diagnosis** (`learning/diagnosis.py`) | Competing hypotheses + information-gain question selection | ✅ tested |
| **SM-2 retention** (`retention/scheduling.py`) | Spaced-repetition scheduling | ✅ tested |
| **CER/WER evaluation** (`evaluation/`) | Reproducible JSON accuracy reports; refuses to score without a stated dataset license | ✅ tested |

**No accuracy figure, benchmark, or competitor-parity claim is made anywhere in
this repository**, because no labeled benchmark with verified training-data
terms has been run.

Not implemented: LLM extraction (`LLM_PROVIDER=none` fails loud), equation
recognition, table/diagram reading, layout reconstruction, handwriting grading.

---

## Database & external services

- **Database**: SQLite by default for local development and the default test
  suite (`./data/unmist.db`); **PostgreSQL 16** via `DATABASE_URL` for
  staging/production. Production refuses a SQLite URL and refuses to start
  without a database URL. The full backend suite and migration chain have been
  run against real PostgreSQL 16 — see [`docs/database.md`](docs/database.md).
- **Object storage**: private local filesystem backend (`./data/storage`) or an
  S3-compatible backend selected with `STORAGE_BACKEND=s3`. The S3 adapter was
  validated against an S3-compatible test double, not against real AWS — see
  [`docs/storage.md`](docs/storage.md).
- **External services**: none required to run. Outbound retrieval is
  **disabled unless `RETRIEVAL_ALLOWED_HOSTS` is set** (empty = deny all).
- **Email**: no transactional email is wired up.

---

## Getting started

### Prerequisites

- Python 3.10+
- Node.js 18+ and npm

### 1. Backend

```powershell
# PowerShell (Windows)
pip install -r requirements.txt
$env:PYTHONPATH = "backend"
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --app-dir backend
```

```bash
# Bash (macOS/Linux)
pip install -r requirements.txt
export PYTHONPATH=backend
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --app-dir backend
```

API is at <http://127.0.0.1:8000>, OpenAPI UI at <http://127.0.0.1:8000/docs>,
health at <http://127.0.0.1:8000/api/v1/health>.

Out of the box this uses SQLite, creates `./data/unmist.db`, and applies a
development-only fallback signing key. **That fallback is refused when
`ENVIRONMENT=production`** — see below.

### 2. Worker

The API enqueues jobs but does not execute them. Run the worker in a second
terminal:

```powershell
$env:PYTHONPATH = "backend"
python -m app.workers.runner
```

Useful flags: `--once` (process one job and exit), `--list` (list job types),
`--type <job>` (filter to one job type).

### 3. Frontend

```powershell
cd frontend
npm install
npm run dev
```

Opens at <http://localhost:5173>. The Vite dev server proxies `/api` to
`http://localhost:8000`, so no backend CORS configuration is needed.

### 4. Optional extras

```powershell
pip install -r requirements.txt            # runtime dependencies
pip install -r requirements-dev.txt        # tests, lint, type-check (CI)
pip install -e ".[pdf]"                    # + pypdfium2 for PDF rasterization
pip install -e ".[ocr]"                    # + torch/transformers for TrOCR
```

Without the `pdf` extra, PDFs needing rasterization fail with an explicit
`pdf_renderer_unavailable` error. Without the `ocr` extra,
`OCR_PROVIDER=trocr` fails with `ocr_unavailable` — both fail loudly rather
than returning a wrong result.

### 5. Production-like stack (Docker Compose)

The repository ships a reproducible single-host stack: PostgreSQL 16, a one-shot
migration job, the API, the background worker, the production SPA behind nginx,
and private object storage on a persistent volume.

```powershell
Copy-Item .env.production.example .env
# edit .env: set SECRET_KEY and POSTGRES_PASSWORD (and PUBLIC_ORIGIN, etc.)

docker compose build
docker compose up -d
docker compose ps
curl.exe -fsS http://localhost:8080/api/v1/health

# disposable end-to-end smoke test (fresh user + synthetic image)
python scripts/smoke_deployment.py --base-url http://localhost:8080
```

Only the frontend publishes a port; PostgreSQL and the worker are internal.
Migrations run once in the `migrate` service before any API/worker replica
starts. See [`docs/deployment.md`](docs/deployment.md) for worker scaling,
health endpoints, S3 override, upgrades, and the real production limitations.

---

## Configuration

All configuration is read from **process environment variables**, validated at
import time, and documented in [`.env.example`](.env.example) (development) and
[`.env.production.example`](.env.production.example) (Compose stack).

> **Note:** the application does **not** auto-load a `.env` file — `python-dotenv`
> is a dependency but no code calls `load_dotenv()`. Docker Compose reads `.env`
> and injects the values. For a bare process, set variables in your shell (as
> shown above) or through your process manager.

Invalid or unsafe configuration causes the app to **refuse to start** rather
than run insecurely. Highlights:

| Variable | Default | Notes |
| --- | --- | --- |
| `ENVIRONMENT` | `development` | One of `development`, `test`, `staging`, `production` |
| `SECRET_KEY` | dev fallback | In production, a placeholder (including the values in the `.env*.example` templates) or a value under 32 chars causes startup to fail |
| `CODE_EXECUTION_ENABLED` | `false` | Runs submissions for `code` checks on the API host. Development only; refused in production |
| `DATABASE_URL` | `sqlite:///./data/unmist.db` | Required in production; SQLite is rejected there. PostgreSQL 16 is the supported production target |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `5` / `10` | PostgreSQL pool per process |
| `DB_CONNECT_TIMEOUT_SECONDS` | `5` | Fail fast instead of hanging on a dead database |
| `CORS_ALLOWED_ORIGINS` | empty | Required explicit allowlist in production; `*` is refused |
| `TRUSTED_HOSTS` | empty | Required explicit host allowlist in production |
| `STORAGE_BACKEND` | `local` | `local` or `s3` |
| `STORAGE_LOCAL_DIR` | `./data/storage` | Private local object store |
| `STORAGE_S3_BUCKET` / `STORAGE_S3_REGION` | empty | Required for `STORAGE_BACKEND=s3` |
| `STORAGE_S3_ENDPOINT_URL` / `_USE_SSL` / `_ADDRESSING_STYLE` | empty / `true` / `auto` | S3-compatible endpoint (empty = AWS) |
| `STORAGE_S3_ACCESS_KEY_ID` / `_SECRET_ACCESS_KEY` | empty | Must be supplied together via secrets |
| `STORAGE_S3_SERVER_SIDE_ENCRYPTION` / `_KMS_KEY_ID` | empty | `AES256` or `aws:kms`; encryption guarantee is the provider's |
| `STORAGE_S3_PRESIGN_EXPIRY_SECONDS` | `300` | 1–604800 if presigned URLs are ever used |
| `READINESS_TIMEOUT_SECONDS` | `5` | Wall-clock bound for `/readyz` dependency checks |
| `WORKER_HEALTH_FILE` / `WORKER_HEALTH_STALE_SECONDS` | `/tmp/worker-health.json` / `120` | Worker heartbeat and staleness |
| `WEB_CONCURRENCY` | `2` | uvicorn workers in the API container |
| `OCR_PROVIDER` | `none` | `fake` is a test double and is **refused in production** |
| `OCR_MODEL_ID` / `OCR_MODEL_REVISION` | `microsoft/trocr-base-handwritten` / pinned commit | The default checkpoint is pinned to an immutable SHA; a custom model ID must supply its own revision |
| `LLM_PROVIDER` | `none` | Fail-loud boundary; no LLM is called unless configured |
| `RETRIEVAL_ALLOWED_HOSTS` | *(empty)* | **Empty disables all outbound retrieval** (SSRF-safe default) |
| `UPLOAD_MAX_BYTES` | 20 MB | Enforced before bytes are accepted |
| `UPLOAD_ALLOWED_FORMATS` | `pdf,jpg,jpeg,png,tiff` | Plus magic-byte verification |
| `ACCESS_TOKEN_TTL_SECONDS` | 900 | |

Generate a production key with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

---

## Commands

```powershell
# --- Backend ---
pip install -r requirements.txt            # runtime dependencies
pip install -r requirements-dev.txt        # tests/lint/types
$env:PYTHONPATH="backend"
python -m alembic upgrade head             # apply migrations
python -m uvicorn app.main:app --reload --app-dir backend   # API on :8000
python -m app.workers.runner               # background worker

# --- Quality gates (same as CI) ---
python -m flake8 backend scripts                                     # lint
python -m isort --profile black --line-length 100 --check-only backend/app backend/tests scripts
python -m mypy backend/app --ignore-missing-imports                  # types
python -m pytest backend/tests -q                                    # tests (SQLite)
python scripts/verify_migration.py data/unmist.db                    # migration drift

# --- PostgreSQL verification (real server) ---
$env:DATABASE_URL="postgresql+psycopg2://unmist:...@localhost:5432/unmist"
python -m alembic upgrade head
python scripts/verify_migration.py $env:DATABASE_URL
$env:TEST_DATABASE_URL=$env:DATABASE_URL
python -m pytest backend/tests -q

# --- Containers ---
docker build -f docker/backend.Dockerfile -t unmist-backend .
docker build -f docker/frontend.Dockerfile -t unmist-frontend .
docker compose config --quiet
docker compose build
docker compose up -d
python scripts/smoke_deployment.py --base-url http://localhost:8080
docker compose down

# --- Frontend ---
cd frontend
npm install
npm run dev                                    # dev server on :5173
npm run typecheck                              # tsc -b
npm run test                                   # vitest run
npm run build                                  # production build to dist/
```

**Deployment:** a reproducible production-like Compose stack is included
(`compose.yaml`): PostgreSQL 16, a one-shot migration job, the API, the worker,
the production SPA behind unprivileged nginx, private storage, healthchecks,
restart policies, and internal-only service networks. It has been built,
started, smoke-tested, restarted mid-job, and run with two workers on a single
host. **No cloud/production deployment has been performed or verified**, and
there is no bundled TLS edge, backup automation, or autoscaling. Read
[`docs/deployment.md`](docs/deployment.md),
[`docs/database.md`](docs/database.md),
[`docs/storage.md`](docs/storage.md), and
[`docs/production-checklist.md`](docs/production-checklist.md) before treating
any environment as production.

---

## Testing

```powershell
$env:PYTHONPATH="backend"
python -m pytest backend/tests -q
```

Last verified runs on Python 3.10:

| Target | Result |
| --- | --- |
| SQLite (default suite) | **420 passed, 12 skipped** |
| PostgreSQL 16 (full suite, no S3 service) | **430 passed, 2 skipped** |
| S3 adapter vs S3-compatible service | **18 passed** (opt-in) |

The PostgreSQL-run skips are `test_documents_ocr_smoke.py`, an opt-in real-model
test gated behind `UNMIST_OCR_SMOKE=1` and `OCR_REAL_MODEL_SMOKE_ENABLED=1`
(ordinary CI never loads a model), and the S3-service test, which runs in CI. The
12 SQLite skips are the PostgreSQL-specific and S3-service tests, which require
the corresponding service.

CI (`.github/workflows/ci.yml`) runs on pushes to `main` and on pull requests:

- **`checks` (Python 3.10)** — flake8, isort, mypy, `alembic upgrade head` +
  `scripts/verify_migration.py`, the full pytest suite on SQLite (installs the
  documented `pdf` extra so real PDF rasterization stays covered), a gating
  bandit SAST run at medium severity and above, an informational all-severity
  bandit run, and an informational `pip-audit`.
- **`postgres` (Python 3.10 + PostgreSQL 16)** — starts PostgreSQL 16 and an
  S3-compatible test service, applies the full migration chain, runs
  `scripts/verify_migration.py` against PostgreSQL, and runs the **full backend
  suite** with `DATABASE_URL` pointing at PostgreSQL. SQLite coverage is
  preserved in the `checks` job.
- **`containers`** — builds both production images, validates all three Compose
  configurations, checks that the runtime images are non-root and exclude
  dev/test tooling, then starts the disposable Compose smoke stack and runs
  `scripts/smoke_deployment.py`.
- **`security`** — a gitleaks scan of the full git history (a secret removed
  from the current tree is still a leak if it remains in history).
- **`frontend` (Node 24)** — `npm ci`, `npm run typecheck`, `npm run test`, `npm run build`, a
  **gating** `npm audit --omit=dev --audit-level=high`, and an informational
  full `npm audit`.

**Known testing gaps:**

- **Frontend tests are component-level only.** 59 Vitest + Testing Library
  tests cover route protection, catalogue empty/error/retry, answer-key
  redaction, attempt submission and persisted results, document stage
  attribution, deletion honesty, segment review, question/rubric authoring and
  validation, the human review queue/detail/decision flow, the Phase E shell
  (navigation state, breadcrumbs, account menu, collapse persistence, mobile
  drawer), the knowledge-graph workspace (rendering, selection/details,
  search/status filters, empty and failure states), and the overview dashboard
  (real metrics, provisional-mastery labelling, persisted activity, next
  actions, empty and failure states). They mock the API client; there is no
  browser end-to-end suite in CI, so real auth refresh, network failure modes,
  and cross-tenant behaviour remain covered by backend tests and manual live
  runs only.
- **No fuzz testing** in CI. SAST (bandit medium+ gate) and a full-history
  secret scan (gitleaks) now run, alongside the dependency audits.
- **PostgreSQL is validated on 16 only.** The full suite and migration chain run
  against PostgreSQL 16 locally and in CI; other major versions, real AWS
  S3/KMS/IAM behaviour, and backup/restore are not exercised.
- **No load/performance or browser end-to-end suite.** The deployment smoke test
  is an HTTP-level flow, not a load test.
- **No real-document segmentation accuracy measurement** — no labeled benchmark
  exists.

Test catalogue: [`docs/testing.md`](docs/testing.md).

---

## Security

See [`docs/security.md`](docs/security.md) for the threat model and full detail.

**What is implemented:**

- Argon2id password hashing; HS256 access tokens with short TTL; opaque refresh
  tokens stored hashed, with rotation and reuse detection.
- Server-side authorization on every tenant-scoped route (document and topic
  access are owner-scoped; a non-owner gets 404 with no ID disclosure).
- SSRF-guarded retrieval: host allowlist, private/loopback/link-local IP
  blocking, redirect limits, robots.txt, response size caps.
- Upload validation by magic bytes and real parsers, with size/type/page limits
  enforced before bytes are accepted.
- Startup configuration validation — placeholder secrets and test doubles are
  refused in production.
- Audit log with secret redaction; storage keys and filesystem paths are never
  returned by the API.
- Cross-tenant authorization defects found by audit are fixed and covered by
  `backend/tests/test_cross_tenant_authorization.py`.

**Read before trusting it:**

- **Not production-secure.** Controls exist; that is not the same as being
  production-ready. There is no MFA, no password reset, no account lockout, and
  **no rate limiting** at the application layer — deploy behind a rate-limiting
  proxy.
- **Submitted code is not executed by default.** The code sandbox is not an
  isolation boundary, so it is opt-in for local development and refused in
  production. `code` criteria go to human review.
- DNS-rebinding defense is mitigated, not eliminated.
- PostgreSQL 16 is validated for schema, authorization-adjacent queries, and
  multi-worker queue claiming (local and CI). That is not a substitute for
  environment-specific hardening such as row-level security, least-privilege
  database roles, or network controls.
- **Production startup fails closed** on a missing/placeholder secret, a SQLite
  database URL, a wildcard/missing CORS allowlist, or missing trusted hosts.
  Containers run non-root on read-only roots, with internal-only database and
  worker networks. See [`docs/deployment.md`](docs/deployment.md) and
  [`docs/production-checklist.md`](docs/production-checklist.md).
- **Storage encryption is provider-enforced.** The S3 adapter can request
  `AES256`/`aws:kms`, but no encryption guarantee is claimed unless the bucket
  or volume actually enforces it.
- **Dependency advisories:** `npm audit` reports 2 moderate advisories in
  `react-router` 6.x (open redirect via `<Link>`/`useNavigate`, and an SSR
  hydration issue). This app is a pure SPA with no SSR and does not consume
  return-to URLs from query parameters, so neither is reachable through current
  code paths — but the fix requires a major upgrade to react-router 7 and has
  **not** been applied or validated.
- **SAST and secret scanning run in CI.** Bandit gates on medium/high findings
  (the all-severity run is informational and prints the reviewed low-severity
  findings); gitleaks scans the full git history. The frontend job gates on
  `npm audit --omit=dev --audit-level=high` and reports a full `npm audit`
  informationally; the backend job reports `pip-audit` informationally (it
  cannot gate on pinned, hash-verified requirements without false positives).
  There is no fuzzing in CI.

---

## Known limitations

These are real and deliberately visible:

1. **Document deletion has no retention schedule.** `DELETE /documents/{id}`
   purges a document immediately (storage + derived rows + tombstone);
   `Org.data_retention_days` is stored but not enforced.
2. **Mastery and progress are not recomputed after human review.** A reviewer
   can correct a criterion score and the attempt's final score is recomputed,
   but the BKT mastery estimate and progress signals are not re-run. Treat a
   review correction as an assessment-score change, not a mastery update.
3. **Retention schedules cannot be mutated** via the API.
4. **Graph relationships are read-only and rule-derived.** `GET /graph` exposes
   stored concepts and relationships, but there is no graph write/authoring API,
   and every stored edge is produced by the deterministic extractor. `verified`
   is a recorded human status; the default is `unverified`. The UI never presents
   an inferred or unverified edge as a fact.
5. **No account rename, delete, or data export.**
6. **No server-side document search** — filtering runs over loaded records.
7. **TrOCR inference is unverified** — weights were not obtainable in this
   environment; no OCR output has been produced or reviewed.
8. **Training-data terms for TrOCR's IAM fine-tuning corpus were not
   re-verified** (host unreachable). Confirm them before any commercial use.
9. **Mastery (BKT) is uncalibrated**, marked `provisional-v1`.
10. **Segmentation accuracy on real documents is unestablished** — heuristic
    rules, no labeled benchmark.
11. **Backup/restore and cloud deployment are not implemented/verified.** The
    Compose stack is production-like and locally verified, but has not been
    deployed to a real environment; there is no automated backup, TLS edge, or
    autoscaling. Local object storage is not shared across hosts (use
    S3-compatible storage for multi-host).
12. **Frontend tests are component-level only** — 59 Vitest tests cover the main
    UI state paths with a mocked API client; there is no browser end-to-end
    suite in CI.
13. **Live recognition in this environment was exercised with the sanctioned
    `fake` test double** (refused in production). The UI shows each region's
    real provider/model label — e.g. `fake/fake://fixture` — so a test double is
    never presented as TrOCR, and TrOCR itself remains unverified (item 7).
14. **Purge removes every stored object but leaves the empty per-document
    directory shell** on disk (`storage/documents/<id>/` contains no files
    afterwards). No content, storage key, or path is exposed by the API.

---

## Contributing

1. Fork and create a feature branch from `main`.
2. Keep changes scoped and covered by tests where behaviour changes.
3. Run the quality gates before opening a PR:
   `flake8`, `isort --check-only`, `mypy`, `pytest`.
4. Open a PR describing the change and how it was verified.

Report bugs and request features through **GitHub Issues** on this repository.
Please include the environment (OS, Python version), the command you ran, and
the observed vs. expected behaviour. Do not paste secrets, tokens, private
documents, or personal data into issues.
