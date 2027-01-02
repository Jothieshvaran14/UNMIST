# Database

Unmist uses **SQLAlchemy 2.0** over **SQLite** (local development and the default
test suite) or **PostgreSQL** (staging/production). PostgreSQL is now a
first-class, locally validated target. This document records what was actually
run, how migrations are executed, and what is still an operational
responsibility rather than an application guarantee.

## Supported versions

| Target | Version | Use |
| --- | --- | --- |
| PostgreSQL | **16** (`postgres:16-alpine` locally and in CI) | Staging and production |
| SQLite | Bundled with Python 3.10 | Local development and the dialect-independent test suite |

PostgreSQL 15 is expected to work (nothing in the schema or queries is
16-specific), but only **16** has been exercised. Do not extend a support claim
to another major version without running the suite against it.

## Configuration

| Variable | Default | Notes |
| --- | --- | --- |
| `ENVIRONMENT` | `development` | `development`, `test`, `staging`, `production` |
| `DATABASE_URL` | `sqlite:///./data/unmist.db` (development/test only) | Full SQLAlchemy URL |
| `TEST_DATABASE_URL` | empty | Optional override used by tests that opt into a real database |
| `DB_POOL_SIZE` | `5` | PostgreSQL pool size per process |
| `DB_MAX_OVERFLOW` | `10` | PostgreSQL overflow connections |
| `DB_POOL_TIMEOUT_SECONDS` | `30` | Wait for a pooled connection |
| `DB_POOL_RECYCLE_SECONDS` | `1800` | Recycle before typical proxy/idle timeouts |
| `DB_CONNECT_TIMEOUT_SECONDS` | `5` | TCP connect timeout (`psycopg2`) |

Production uses the standard SQLAlchemy URL form:

```
postgresql+psycopg2://USER:PASSWORD@HOST:5432/DATABASE
```

`DATABASE_URL` and the PostgreSQL password come from the environment or a
secret manager. They are never baked into an image layer, logged, or returned by
an API.

### Fail-closed startup rules

`backend/app/config.py` validates configuration at import time. In
`ENVIRONMENT=production`:

- `DATABASE_URL` is **required**; there is no default.
- A `sqlite` scheme is **rejected**. Production never falls back to SQLite.
- The scheme must be one of the supported SQLAlchemy schemes; an unknown scheme
  fails startup.
- `SECRET_KEY`, `CORS_ALLOWED_ORIGINS`, and `TRUSTED_HOSTS` are also required
  and validated (see [`security.md`](security.md)).

A bad configuration makes the process exit at startup instead of serving traffic
against an unintended database.

### Connection lifecycle

- SQLite (development/test) enables foreign-key enforcement and WAL.
- PostgreSQL uses a bounded pool with pre-ping and explicit connect/pool/recycle
  timeouts (`backend/app/db.py`), so a stale connection is discarded rather than
  poisoning a worker.
- Sessions are request/job scoped; services own transactions.
- `jobs.claim_next` uses `SELECT ... FOR UPDATE SKIP LOCKED` on PostgreSQL so
  concurrent workers claim distinct rows. On SQLite the clause is a no-op, which
  is why multi-worker claiming is validated on PostgreSQL instead.

## Migrations

Alembic is the only schema-change mechanism. Current state:

- **7 chained revisions**, single head `a8c4e1f70b36`.
- **34 application tables** (35 including `alembic_version`).
- Fresh upgrade from an empty PostgreSQL database succeeds.

Run migrations with the backend package on the path:

```bash
# Bash / container
PYTHONPATH=backend python -m alembic upgrade head

# PowerShell
$env:PYTHONPATH="backend"; python -m alembic upgrade head
```

Verify the migrated schema actually matches the ORM metadata (table names,
columns, and that the database is at the single head):

```bash
PYTHONPATH=backend python scripts/verify_migration.py \
  "postgresql+psycopg2://unmist:password@localhost:5432/unmist"
```

`scripts/verify_migration.py` accepts either a SQLite path or a full SQLAlchemy
URL. It compares every mapped table and column, and reports any missing table,
missing column, or revision mismatch with a non-zero exit code.

### One-shot migration procedure

Migrations run **exactly once per deployment**, in a dedicated job, before API
or worker replicas start:

- In Compose, the one-shot `migrate` service runs `/app/docker/migrate.sh`
  (`alembic upgrade head`). `backend` and `worker` depend on
  `service_completed_successfully`.
- In another orchestrator, run the same command as a pre-deploy Job/one-shot
  task with the same image; do not put it in the API or worker entrypoint.
- Alembic is idempotent at head, so re-running the job is safe.

Replica processes must never run migrations on startup. Concurrent
`alembic upgrade` from many replicas is a deployment defect, not a supported
pattern.

### Changing the schema

- Add a new revision; do not edit a historical migration to make a test pass.
- Prefer additive changes (`ADD COLUMN` nullable or with a server default, new
  tables, new indexes) for live deployments.
- `op.batch_alter_table(...)` is used for SQLite compatibility. PostgreSQL
  accepts the resulting DDL; the full chain has been applied there.
- Run `scripts/verify_migration.py` against PostgreSQL after adding a revision.

## Verification evidence

What was actually run (local, not cloud-deployed):

| Check | Result |
| --- | --- |
| Fresh PostgreSQL 16 database, full Alembic chain from empty | Passed; head `a8c4e1f70b36` |
| `verify_migration.py` against PostgreSQL | 35 tables (incl. `alembic_version`), all model columns present |
| Full backend suite against PostgreSQL 16 | **430 passed, 2 skipped** (opt-in real-model OCR smoke, S3-service test) |
| Full backend suite against SQLite | **420 passed, 12 skipped** (PostgreSQL-specific and S3-service tests) |
| PostgreSQL-specific regression tests | 10 passed (JSON, timezone-aware timestamps, FK cascade, unique idempotency, `SKIP LOCKED` claiming, lease reclaim, rollback, concurrent refresh-token rotation and reuse) |

The 12 SQLite skips are expected: they require a real PostgreSQL or
S3-compatible service and are opt-in by environment variable.

CI now includes a `postgres` job that starts PostgreSQL 16, applies migrations,
runs `verify_migration.py`, and runs the full backend suite with
`DATABASE_URL` pointing at PostgreSQL. The SQLite `checks` job is preserved.

## Data-model notes that matter on PostgreSQL

- **Timestamps** use a `UTCDateTime` type decorator so values are timezone-aware
  on PostgreSQL and normalized on SQLite.
- **JSON** columns use SQLAlchemy `JSON` and are exercised on both dialects.
- **Foreign keys/cascades** are enforced on PostgreSQL by default and enabled
  explicitly on SQLite; cascade behaviour has a dedicated PostgreSQL regression
  test.
- **Tenant isolation** is enforced in service queries and by ownership checks,
  not by database row-level security. RLS is not implemented.
- **Append-only history** (review history, audit log) is an application
  invariant. The database does not prevent a privileged operator from editing
  rows.

## Backup and restore

Application code does **not** implement backup or restore. Production requires
the operator to provide it. Prerequisites to plan for:

- **PostgreSQL**: managed automated backups with point-in-time recovery, or
  scheduled `pg_dump`/`pg_basebackup` with off-host retention.
- **Object storage**: bucket versioning or provider-level backup for the
  `app_data` volume / S3 bucket, kept consistent with database backups.
- **Restore drill**: restore the database and object storage to the same point
  in time; a database row pointing at an object that no longer exists is a real
  failure mode.
- **Secrets**: back up the secret material separately from the data, and test
  rotation.

Backup/restore has **not** been exercised in this repository; it is a documented
prerequisite, not a verified capability.

## Known limitations

- PostgreSQL 16 only; other versions are untested.
- No row-level security, database-level append-only enforcement, or automatic
  partitioning.
- No built-in backup/restore, failover, or read-replica configuration.
- Migration rollback (`downgrade`) exists in revisions but is not a supported
  production rollback strategy; prefer forward fixes and tested backups.
