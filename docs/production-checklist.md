# Production engineering checklist (Unmist)

A project-specific checklist, not a generic maturity essay. It records what is
implemented, what was actually exercised, and what still blocks a real
production launch. For the broad engineering reference, see
[`engineering/production_grade_software_engineering_master_checklist.md`](engineering/production_grade_software_engineering_master_checklist.md).

Legend: **Done** = implemented and locally verified · **CI** = also gated in CI ·
**Operator** = must be provided by the deployment environment · **Open** = not
done.

## 1. Database

| Item | State | Evidence / next step |
| --- | --- | --- |
| PostgreSQL 16 as a supported target | Done + CI | Full suite and migrations run on `postgres:16-alpine`; CI `postgres` job |
| Fresh install from empty database | Done | Alembic chain to head `b5d2f8a91c47` |
| Schema matches ORM metadata | Done + CI | `scripts/verify_migration.py` checks tables, columns, head |
| Production rejects SQLite / missing URL | Done | Startup validation raises `ConfigurationError` |
| Connection pooling, pre-ping, timeouts | Done | `backend/app/db.py`; pool settings exercised on PostgreSQL |
| `SKIP LOCKED` multi-worker claim | Done + CI | PostgreSQL regression test |
| Lease recovery after crash | Done | `test_jobs_queue.py`, PostgreSQL run |
| FK cascade / unique / JSON / timestamps | Done | PostgreSQL integration tests |
| One-shot migration procedure | Done | Compose `migrate` service; API/worker never migrate |
| Backup + PITR | Operator | Not implemented; document and drill before launch |
| Restore drill | Open | Must be performed per environment |

## 2. Containers and Compose

| Item | State | Evidence / next step |
| --- | --- | --- |
| Backend image, pinned deps, non-root | Done | `docker/backend.Dockerfile`, UID 10001 |
| Runtime image excludes dev/test deps | Done + CI | Container check refuses `pytest` in runtime |
| Frontend production build, SPA fallback | Done | `docker/frontend.Dockerfile`, `docker/nginx.conf` |
| No dev server in production | Done | nginx static host |
| Signal handling / graceful shutdown | Done | `init`, stop grace periods, worker SIGTERM |
| Healthchecks and dependency readiness | Done | `/healthz`, `/readyz`, worker heartbeat |
| Compose validates | Done + CI | three Compose combinations checked |
| Reproducible stack (API/worker/PG/frontend/storage) | Done | `compose.yaml` |
| Persistent volumes + restart policies | Done | `postgres_data`, `app_data` |
| Internal services not published | Done | edge/internal networks |
| Dev config separate from production | Done | `.env.example` vs `.env.production.example` |
| Image registry, signing, scanning | Open | Build locally today; add registry + supply-chain gates |

## 3. Storage

| Item | State | Evidence / next step |
| --- | --- | --- |
| `ObjectStore` abstraction preserved | Done | `services/storage.py` |
| Local private storage + readiness probe | Done | Round-trip + write/delete probe |
| S3-compatible adapter (private, immutable writes) | Done | 18 S3 tests incl. S3Mock round-trip |
| Opaque keys, server-side authz, ownership checks | Done | API never returns keys; owner-scoped routes |
| Size/type/content validation before write | Done | Upload validation tests |
| Encryption at rest | Operator + config | SSE configurable; guarantee is provider's |
| Retry-safe delete/purge | Done | Purge removes objects before rows |
| S3 against real AWS/KMS/IAM | Open | Only a test double was available here |
| Object backup / lifecycle rules | Operator | Configure versioning and lifecycle |
| Presigned URL expiry | Done | Configurable, not used by current APIs |

## 4. Configuration and secrets

| Item | State | Evidence / next step |
| --- | --- | --- |
| Environment separation | Done | `development`/`test`/`staging`/`production` |
| Strong production secret enforcement | Done | Placeholder/short secrets refused, including the template values |
| No learner code on the API host | Done | `CODE_EXECUTION_ENABLED` is off by default and refused in production |
| No production debug | Done | `DEBUG` refused; docs/OpenAPI disabled |
| Explicit CORS allowlist | Done | Wildcard refused in production |
| Trusted hosts allowlist | Done | Required in production |
| Credentials via secrets, not image layers | Done | Compose env/secret injection; no secrets copied |
| No secrets in logs / frontend bundle | Done | Redaction + build from public Vite vars only |
| Secret rotation procedure | Operator | Rotating `SECRET_KEY` invalidates tokens; rotate DB/S3 credentials at the provider |

## 5. Health and deployment verification

| Item | State | Evidence / next step |
| --- | --- | --- |
| Liveness independent of dependencies | Done | `/healthz` |
| Readiness checks DB + storage, wall-clock bounded | Done | `/readyz` |
| Worker health exposed separately | Done | heartbeat + `--health-check` |
| Disposable deployment smoke test | Done | `scripts/smoke_deployment.py` |
| Smoke covers auth, upload, OCR, segmentation, graph, assessment, review, delete | Done | 30-pass live run |
| Restart during in-flight job | Done | API + worker restart; job completed |
| Two-worker concurrent smoke | Done | Two parallel flows passed |
| CI runs the smoke test | CI | `containers` job |

## 6. CI quality gates

| Gate | State |
| --- | --- |
| flake8, isort, mypy | Done + CI |
| Alembic upgrade + `verify_migration.py` (SQLite) | Done + CI |
| Full pytest suite on SQLite | Done + CI |
| Full pytest suite on PostgreSQL 16 | Done + CI |
| bandit (medium+ gate), informational all-severity | Done + CI |
| gitleaks full history | Done + CI |
| pip-audit (informational) | Done + CI |
| Frontend typecheck, Vitest, production build | Done + CI |
| `npm audit` production gate | Done + CI |
| Docker build + non-root/dev-deps checks | Done + CI |
| Compose configuration validation | Done + CI |
| Deployment smoke test | Done + CI |
| Fuzzing, browser E2E, load/performance | Open |

## 7. Release blockers before a real production claim

1. **Actually deploy** to the target environment and verify it there (DNS, TLS,
   load balancer, firewall, monitoring, alerting).
2. **Backups and restore drill** for PostgreSQL and object storage, including a
   point-in-time consistency check.
3. **Observability**: metrics for queue depth, worker errors, readiness flaps,
   storage errors, latency and error budgets; log shipping with retention.
4. **Rate limiting / WAF** in front of auth and upload endpoints.
5. **Secret manager integration and rotation** (not `.env` files on disk).
6. **Real storage validation** against the chosen provider (IAM, KMS, lifecycle,
   replication).
7. **Load test** the API and worker at expected concurrency; size pools and
   replicas from evidence.
8. **TLS edge** with HSTS enabled; verify CSP against the real origin.
9. **Incident procedures**: on-call, rollback/forward-fix, status communication.
10. **Legal/retention review** for uploaded content, OCR outputs, and audit data.
