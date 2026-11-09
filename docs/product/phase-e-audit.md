# Phase E — Repository Audit & Gap Matrix

Audited from `554ad0edc67f81715ceac90c4a81fd9a7b6668a2` (branch `main`, clean,
in sync with `origin/main`) before any Phase E code changes.

This is a working record, not a completion claim. Each row states what the
repository actually contains and what remains unverified.

## Frontend

| Area | Current state | Phase E implication |
| --- | --- | --- |
| Framework | React 18 + Vite 5 + React Router 6, TypeScript strict build | Keep; no rebuild |
| Styling | Four CSS files: `tokens.css`, `base.css`, `components.css`, `layout.css` | Replace the light paper palette with dark evergreen tokens; keep the class contracts |
| Theme | Light paper workspace with graphite shell; single viridian accent | Invert to dark-first evergreen forest |
| Shell | Persistent sidebar below 900px becomes a focus-trapped drawer; active nav; connection indicator | Add collapsible desktop sidebar, account menu, breadcrumbs, consistent page titles |
| Routes | Overview, Documents, Document detail, Segments, Knowledge, Topic detail, Questions, Question detail, LearnTrace, Assessments, Retention, Portfolio, Public portfolio, Settings, Login, 404 | No placeholder destinations; graph route is added in Batch B only with real data |
| Knowledge graph | `KnowledgePage` shows topic metadata and graph *version counts* only | API exposes no node/edge list; Batch B must add a real owner-scoped read API before drawing anything |
| Charts | No chart or graph dependency installed | Select a maintained library in Batch B after the graph API exists |
| Tests | Vitest 2.1.9 + Testing Library + jsdom; 17 tests in 6 files; all mock `@/services/api` | Add shell/navigation tests; preserve the honest mock boundary |

## Backend

| Area | Current state | Phase E implication |
| --- | --- | --- |
| Framework | FastAPI modular monolith, SQLAlchemy 2, Alembic | Keep contracts |
| Auth | Argon2id, HS256 access tokens, rotating opaque refresh tokens with reuse detection | Harden rate limiting and headers in Batch E |
| Authorization | Owner/tenant scoping on documents, topics, questions, attempts | Preserve; extend tests |
| Knowledge graph | Builds, immutable versions, rollback, validation; **no concept/relationship read endpoint** | Batch B adds the minimum owner-scoped read API |
| Questions/rubrics | `POST /questions`, `POST /questions/{id}/rubrics`, author-only answer key | Backend exists; **no authoring UI** — Batch C |
| Human grading review | Deterministic grading exists; `prose` checks are flagged for review, but **no reviewer queue or resolution endpoint/UI** | Batch C |
| PostgreSQL | SQLite only; migrations and `.with_for_update()` semantics unvalidated on PostgreSQL | Batch D |
| Deployment | No Dockerfile, compose, or production service configuration; `infrastructure/` is empty | Batch D |
| Object storage | Private local-disk `ObjectStore` abstraction | Batch E reviews production-capable storage and retention |
| Observability | Structured JSON logs, correlation IDs, health endpoint | Readiness, worker/queue metrics, redaction review — Batch E |
| Backup/restore | No verified procedure | Batch E |
| OCR | Provider-neutral pipeline; TrOCR weights cannot be downloaded in this environment | Keep provisional; never substitute the fake provider in production |
| CI | Three gating jobs: `checks` (lint/types/migrations/pytest/bandit), `security` (gitleaks), `frontend` (typecheck/vitest/build/npm audit) | Add PostgreSQL and E2E gates in later batches |

## Gap matrix (Phase D limitations still open)

| # | Gap | Confirmed state | Batch |
| --- | --- | --- | --- |
| 1 | Question/rubric authoring UI | Backend endpoints exist; no authoring screen | C |
| 2 | Human grading review | No queue, decision endpoint, or audit trail for criterion-level review | C |
| 3 | PostgreSQL validation | No PostgreSQL run, no CI service container | D |
| 4 | Genuine TrOCR inference | Blocked by model-weight egress; opt-in smoke test skips honestly | Unresolved |
| 5 | Browser E2E | No Playwright/Cypress suite | F |
| 6 | Production deployment configuration | No container/orchestration config; `infrastructure/` empty | D |
| 7 | Backup and restore | Documented nowhere and never exercised | E |
| 8 | Production observability | Logs/health exist; readiness, queue depth, worker health, metrics absent | E |
| 9 | Interactive knowledge graph | No node/edge API; current screen states this explicitly | B |

## Batch A scope (this change)

- Centralized dark evergreen design tokens and typography.
- Dark surfaces, borders, states, provenance chips, forms, tables, dialogs.
- Shell: collapsible desktop sidebar, responsive drawer, active navigation,
  breadcrumbs, account menu with logout, accessible controls.
- Shared component styling only; no API contract changes.
- No new navigation destination is added until its screen and data exist.

**Status:** implemented and locally verified. Behaviour and evidence are
recorded in [`feature-status.md`](feature-status.md) §5g; the shell is covered by
6 new component tests (`AppShell.test.tsx`) and was checked once against a live
authenticated session. Batch A commit `89bfc0abf8f0dff6f2def9f75ef05f471ff83df5`
passed the full CI workflow (run `42575430632`).

## Batch B gap matrix (knowledge graph + overview)

Audited from `1d2826e30139cc3827ac32aac050dc4aa7ab358d` before Batch B edits.

| Capability | Actual state before Batch B | Batch B decision |
| --- | --- | --- |
| Graph nodes | Stored `Concept` rows per topic (`topic_id`, canonical name, definition, aliases, verification) | Return them through a new read-only endpoint |
| Graph edges | Stored `ConceptRelationship` rows (`from_concept_id`, `to_concept_id`, type, evidence, confidence, status) | Return them; do not synthesise or write |
| Relationship provenance | `evidence` JSON holds `{passage_id, kind}`; kinds are `text` and `co_occurrence` | Expose evidence and kinds unchanged |
| Relationship semantics | Deterministic extractor emits `prerequisite_of` (0.3), `part_of` (0.5), `related_to` (0.2); all default `unverified` | Label every edge with status + confidence; never call an unverified edge verified |
| Graph read API | None. `GET /topics/{id}/graphs` returns version counts only | Add bounded `GET /api/v1/graph` |
| Graph scope | `visible_topic_ids(viewer_id)` is the canonical topic rule | Reuse it; authorize `topic_id` with `authorize_topic_access` |
| Mastery per concept | `MasteryEstimate` exists per learner/concept/org | Include the caller's own estimate only; label provisional |
| Topic detail route | `/knowledge/:topicId` exists and reads real sources/passages | Link graph nodes to it; no new detail screen |
| Overview aggregates | No aggregate endpoint; current page counts only the six most recent documents | Add `GET /api/v1/overview` with owner/learner/visible-topic scoping |
| Historical activity | Attempts, review attempts and documents persist timestamps; no fabricated series | Return a bounded recent-activity list, not a synthetic trend |
| Chart dependency | None installed | Use accessible CSS bars for overview; add one maintained graph library for the canvas |
| Profile topic leak | `build_profile` queried `Topic.org_id == org_id`; with `org_id=None` this matched every personal topic | Scope through `visible_topic_ids(learner_id)` and add a regression test |

## Batch B implementation record

**Status:** implemented and locally verified; code commit
`4160ad113f851a926839aef2a7b9e65eddb4bee5` passed all three CI jobs (`checks`,
`security`, `frontend`) in GitHub Actions run `42584800886`.

- **Backend:** `api/v1/graph.py`, `api/v1/overview.py`,
  `services/knowledge/graph_view.py`, `services/overview.py`,
  `schemas/graph.py`, `schemas/overview.py`. Both routers are registered in
  `app/main.py`. `services/profiles/profile.py` now scopes personal topics
  through `visible_topic_ids`.
- **Graph semantics:** nodes are stored `Concept` rows; edges are stored
  `ConceptRelationship` rows. Every edge is rule-derived, defaults to
  `unverified`, and carries the extractor's recorded confidence and
  `{passage_id, kind}` evidence (`text` vs `co_occurrence`). No edge is
  synthesized in the API or UI, and there is no graph write endpoint.
- **Overview semantics:** all counts are computed server-side from rows the
  caller may read. Mastery is the caller's own provisional
  `bkt-provisional-v1` estimate and is explicitly labelled uncalibrated.
  Recent activity is a bounded list of persisted events; no synthetic trend is
  drawn.
- **Frontend:** `KnowledgeGraphCanvas.tsx` (Cytoscape, with an accessible
  list/table fallback and zero-size skip for jsdom), `KnowledgePage.tsx` graph
  workspace, `OverviewPage.tsx` real-data dashboard, shared presentation helpers
  in `graphPresentation.ts` so the overview does not pull Cytoscape into the
  eager bundle, and graph/overview styles.
- **Tests:** `backend/tests/test_graph_and_overview.py` (11),
  `frontend/src/pages/KnowledgePage.test.tsx` (5),
  `frontend/src/pages/OverviewPage.test.tsx` (5). Full suites: backend 307
  passed / 1 skipped; frontend 33 passed in 9 files.
- **Stated limits:** the graph response is bounded (client requests 1000 of a
  2000 maximum); only the topic filter is server-side. Mastery thresholds are
  product heuristics over an uncalibrated model. The canvas is not pixel-tested
  and there is still no browser E2E or automated accessibility suite.
