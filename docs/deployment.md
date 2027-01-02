# Deployment

This document describes the reproducible, production-like deployment that ships
with the repository: container images for the API and SPA, a PostgreSQL
database, a background worker, and a private object store, wired together in
Docker Compose.

> **Status: implemented and locally verified, not cloud-deployed.**
> The Compose stack has been built, started, smoked-tested, restarted mid-job,
> and run with two workers on a single host. No public/cloud environment has been
> provisioned from this repository, and no TLS-terminating edge is included. Do
> not describe a deployment as "production" until it has actually been deployed,
> monitored, backed up, and verified in that environment.

## What runs

```
                    ┌─────────────────────────────┐
  browser ──:8080──▶│ frontend (nginx, non-root)  │
                    │  static SPA + /api proxy    │
                    └──────────────┬──────────────┘
                                   │ edge network
                    ┌──────────────▼──────────────┐
                    │ backend (uvicorn, non-root) │
                    │  /healthz  /readyz          │
                    └───────┬──────────────┬──────┘
                            │ internal     │
              ┌─────────────▼────┐   ┌─────▼──────────────┐
              │ postgres:16      │   │ worker (same image)│
              │ (not published)  │   │  queue + heartbeat │
              └──────────────────┘   └─────┬──────────────┘
                                           │
                              private object storage
                              local volume (default) / S3
```

Only the frontend publishes a host port. PostgreSQL and the worker are on an
internal-only network and are not reachable from the host.

## Services

| Service | Image | Purpose | Health | Networking |
| --- | --- | --- | --- | --- |
| `postgres` | `postgres:16-alpine` | Durable database | `pg_isready` | internal only |
| `migrate` | `unmist-backend:local` | One-shot `alembic upgrade head` | exit status | internal |
| `backend` | `unmist-backend:local` | API | `GET /healthz` | edge + internal |
| `worker` | `unmist-backend:local` | Job processing | heartbeat file check | internal |
| `frontend` | `unmist-frontend:local` | Static SPA + `/api` proxy | `GET /` | edge (published) |

Persistent volumes: `postgres_data` (database) and `app_data` (local object
storage). Restart policy is `unless-stopped` for long-running services; the
migration job is `restart: "no"`.

## Prerequisites

- Docker Engine 24+ with Compose v2.
- Outbound access for image pulls (`postgres:16-alpine`,
  `python:3.10-slim`, `node:24-alpine`, `nginxinc/nginx-unprivileged:1.27-alpine`).
- A host with enough disk for the images, PostgreSQL data, and uploaded
  documents.

## Build and start

```bash
# 1. Configuration (never commit the resulting .env)
cp .env.production.example .env
#    Edit .env: set SECRET_KEY and POSTGRES_PASSWORD, then PUBLIC_ORIGIN,
#    TRUSTED_HOSTS, FRONTEND_PORT, and any storage/OCR options.

# 2. Build both images
docker compose build

# 3. Start. `migrate` runs once and must succeed before API/worker start.
docker compose up -d

# 4. Confirm state
docker compose ps
curl -fsS http://localhost:8080/api/v1/health
```

Generate secrets with:

```bash
openssl rand -hex 32
# or
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

The application validates configuration at startup. A missing/placeholder
`SECRET_KEY`, a SQLite `DATABASE_URL`, a wildcard CORS entry, missing
`TRUSTED_HOSTS`, or incomplete S3 settings make the container **exit**, rather
than run insecurely.

### Images

```bash
# Backend (API + worker share this image)
docker build -f docker/backend.Dockerfile -t unmist-backend .

# Backend with the optional TrOCR runtime (large; CPU-only torch wheels)
docker build -f docker/backend.Dockerfile --build-arg INSTALL_OCR=true -t unmist-backend .

# Frontend (production static build served by unprivileged nginx)
docker build -f docker/frontend.Dockerfile -t unmist-frontend .
```

Both images run as non-root users. The backend runtime image installs only
`requirements.txt` plus the PDF rasterizer; test/dev tools live in
`requirements-dev.txt` and are not present. The frontend image contains only the
built `dist/` output and nginx configuration; no Node runtime or dev server.

### Frontend/API origin

By default the SPA calls `/api` on its own origin and nginx proxies it to
`backend:8000`. That avoids CORS and keeps the access token on one origin. If
you serve the API from a different origin, set `VITE_API_BASE_URL` at build
time, extend `connect-src` in `docker/nginx.conf`, and set
`CORS_ALLOWED_ORIGINS` on the backend to that explicit origin.

## Migrations

The one-shot `migrate` service runs `/app/docker/migrate.sh`, which executes
`alembic upgrade head`. `backend` and `worker` declare
`depends_on: migrate: condition: service_completed_successfully`, so:

- migrations run once per `up`, before any replica starts;
- a failed migration stops the deployment;
- API/worker replicas never run migrations.

For an orchestrator without Compose, run the same command as a pre-deploy
Job/task using the backend image. See [`database.md`](database.md) for the
migration chain, verification script, and schema-change policy.

## Worker

The worker runs independently of the API and can be scaled horizontally:

```bash
# Run more workers on one host (shared database + shared storage volume)
docker compose up -d --scale worker=2

# Inspect worker health from inside the container
docker compose exec worker python -m app.workers.runner --health-check
```

Behaviour:

- Fails fast at startup if the database is unreachable.
- Claims jobs with `FOR UPDATE SKIP LOCKED` on PostgreSQL, so replicas do not
  double-claim.
- Recovers expired leases after a crash.
- Handles `SIGTERM`/`SIGINT`: stops polling, finishes the in-flight job up to the
  container grace period, writes a `stopped` heartbeat, and exits.
- Publishes an atomic heartbeat file (`WORKER_HEALTH_FILE`) that the container
  healthcheck reads; a stale heartbeat marks the container unhealthy.
- Job failures/retries are recorded in the database (`attempts`, `dead`, error
  code), so failures are visible even when logs rotate.

Concurrency guidance:

- **API concurrency:** `WEB_CONCURRENCY` (uvicorn workers, default 2).
- **Worker concurrency:** one job at a time per worker process. Scale with
  replicas (`--scale worker=N`) rather than threads. Keep total
  `workers × DB_POOL_SIZE` within PostgreSQL's connection budget.
- **Lease/poll:** `JOB_LEASE_SECONDS` (default 300) is how long a crashed worker's
  job waits before another worker takes it. Running jobs renew their lease, so
  it does not need to exceed the longest job. `JOB_POLL_INTERVAL_SECONDS`
  (default 1.0) trades latency for database load.

Multi-host deployment requires shared S3-compatible storage; the default local
volume is only shared within a single host.

## Health, readiness, and shutdown

| Endpoint | Meaning | Used by |
| --- | --- | --- |
| `GET /healthz` | Process liveness only; never depends on an external service | Container/orchestrator liveness |
| `GET /readyz` | Database and object-storage reachability (bounded by `READINESS_TIMEOUT_SECONDS`) | Orchestrator readiness / load balancer |
| `worker --health-check` | Fresh heartbeat file + `status=ok` | Worker container health |
| `GET /api/v1/health` | Public application health payload | Uptime checks / smoke test |

Liveness does not fail when PostgreSQL or storage is briefly unavailable;
readiness does. Readiness responses use stable reason codes
(`database_unavailable`, `storage_unavailable`, `timeout`) and do not leak
credentials or connection strings. The API container's Docker `HEALTHCHECK`
uses `/healthz`, so a dependency outage does not trigger a restart loop.

API and worker run with `init: true`, `stop_grace_period` set (30s API, 60s
worker), and read-only root filesystems with `tmpfs` for `/tmp` and nginx
caches. Uploaded data is written only to the `app_data` volume.

## Smoke test

`scripts/smoke_deployment.py` exercises a disposable end-to-end flow against a
running stack. It creates a fresh user and synthetic image; never point it at
real user data.

```bash
# Against the default Compose frontend origin
python scripts/smoke_deployment.py --base-url http://localhost:8080

# Also probe readiness through the backend container
docker compose exec backend python -c \
  "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8000/readyz').read().decode())"
```

Covered: health, unauthenticated rejection, registration/login, overview,
graph retrieval, upload, preprocessing, OCR enqueue/completion, OCR regions,
segmentation, segments, topic/question/rubric creation, assessment
submission, review resolution, document deletion and 404 afterwards.

### Disposable test stack

`compose.smoke.yaml` overrides the stack to `ENVIRONMENT=staging`,
`OCR_PROVIDER=fake`, and `OCR_LOCAL_FILES_ONLY=true` so the full pipeline can run
without a real OCR model. The `fake` provider is refused in production. Use a
separate project name and port, and always tear it down:

```bash
SECRET_KEY=... POSTGRES_PASSWORD=... FRONTEND_PORT=18082 \
  PUBLIC_ORIGIN=http://localhost:18082 TRUSTED_HOSTS=localhost,127.0.0.1 \
  docker compose -f compose.yaml -f compose.smoke.yaml -p unmist-smoke up -d

python scripts/smoke_deployment.py --base-url http://localhost:18082

docker compose -f compose.yaml -f compose.smoke.yaml -p unmist-smoke down -v
```

## S3-compatible storage

The default stack uses **private local storage on the `app_data` volume**:
durable on one host, not shared across hosts.

For S3-compatible storage, either:

- use the local validation override (`compose.s3.yaml`, which adds an
  `adobe/s3mock` service — a test double, not production storage):

  ```bash
  docker compose -f compose.yaml -f compose.s3.yaml up -d
  ```

- or point the production stack at a real provider by setting
  `STORAGE_BACKEND=s3` and the `STORAGE_S3_*` variables, and removing the local
  directory assumption. See [`storage.md`](storage.md).

S3-compatible storage is required for multi-host or multi-replica deployments.
The S3 adapter has been validated against an S3-compatible test double, not
against AWS/KMS/IAM policies.

## Upgrades

1. Back up the database and object storage.
2. Pull/build the new images.
3. Run the migration job (`docker compose run --rm migrate` or `up -d`, which
   runs it before replicas).
4. Start the new API/worker replicas; Compose recreates them.
5. Run the smoke test.
6. Roll back by redeploying the previous image **only** if the migration is
   backward compatible. Prefer forward fixes; there is no automated downgrade
   procedure.

## Operations

```bash
docker compose ps
docker compose logs -f backend
docker compose logs -f worker
docker compose exec postgres psql -U unmist -d unmist -c '\dt'
docker compose stop worker          # drain: in-flight job finishes
docker compose up -d --scale worker=3
docker compose down                 # keep volumes
docker compose down -v              # DESTROYS database + documents
```

Do not run `down -v` against a real deployment.

## Security posture of the stack

- Only the frontend port is published; PostgreSQL and the worker are internal.
- Backend and worker are on `internal: true`; the backend is additionally on the
  edge network to serve the proxy.
- Non-root users, `no-new-privileges`, read-only roots, dedicated tmpfs, image
  logging caps.
- Private object storage by default; no public bucket.
- Explicit CORS/trusted-host allowlists; production disables `/api/docs` and
  `/api/openapi.json`.
- Secrets come from `.env`/secret injection, never from image layers.
- TLS is **not** included. Terminate TLS at a load balancer or reverse proxy in
  front of the frontend, and enable HSTS in `docker/nginx.conf` once TLS is in
  place.

See [`security.md`](security.md) for the application threat model.

## Known deployment limitations

- Single-host Compose only; no Kubernetes manifests, autoscaling, or cloud IaC.
- No built-in TLS, WAF, rate limiting, or CDN configuration.
- No automated backup/restore or disaster-recovery drill.
- Local storage is not shared across hosts; use S3-compatible storage to scale
  beyond one host.
- OCR defaults to `none`; a real model requires the `ocr` extra
  (`INSTALL_OCR=true`) and has not been verified with local inference here.
- S3 is validated against an S3-compatible test double only.
- Images are built locally; no registry publishing or image signing.
- No production deployment has been performed and verified from this
  repository, so "production-ready" remains an evidence-based claim that must be
  earned per environment.
