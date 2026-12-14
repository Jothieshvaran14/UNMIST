# Object storage

Document originals and derived page images live in a private object store. The
application talks only to the `ObjectStore` abstraction in
`backend/app/services/storage.py`; no route, schema, or service calls S3 (or any
vendor SDK) directly. Storage keys are opaque and are never returned by the API.

## Backends

| Backend | Selected by | Durability | Use |
| --- | --- | --- | --- |
| Local filesystem (`LocalObjectStore`) | `STORAGE_BACKEND=local` | Single host / persistent volume | Default Compose stack, local development |
| S3-compatible (`S3ObjectStore`) | `STORAGE_BACKEND=s3` | Depends on the provider; required for multi-host or multi-replica | Production at scale, managed object storage |

Both implementations honour the same contract:

- `put` writes an immutable, content-addressed object and returns a relative
  key. Overwriting a key with different bytes is rejected.
- `get` reads bytes by key.
- `delete` removes an object; deleting a missing key is safe.
- `healthcheck` proves the backend is reachable (readiness only).
- Optional presigned URLs (S3 only) use a short expiry.

### Local backend

Files are written under `STORAGE_LOCAL_DIR` (default `./data/storage`) with
private permissions and a content-hash key. In Compose this is the `app_data`
volume mounted read-write while the container root filesystem is read-only.

Limitations:

- Not shared between hosts or replicas. A Compose deployment with
  `--scale worker=2` on one host is fine because both containers mount the same
  volume; multiple **hosts** are not.
- Durability is the volume's durability. No replication.
- Readiness uses a create/delete probe in the configured directory.

### S3-compatible backend

`S3ObjectStore` uses `boto3` with:

- **Private objects by default.** No ACL grants public read; the bucket is
  expected to block public access.
- **Opaque, content-derived keys** validated before use (no traversal, no
  absolute paths, no bucket-qualified keys).
- **Immutable writes** via conditional `If-None-Match: *`; a conflicting object
  with different bytes is an error, not a silent overwrite.
- **Integrity metadata** recorded with the object, and read-back verification
  where configured.
- **Optional server-side encryption**: `AES256` or `aws:kms` with a KMS key ID.
  The application does not claim encryption unless you configure it and the
  provider enforces it.
- **Bounded timeouts and retries** (`STORAGE_S3_CONNECT_TIMEOUT_SECONDS`,
  `STORAGE_S3_READ_TIMEOUT_SECONDS`, `STORAGE_S3_MAX_ATTEMPTS`).
- **Readiness** uses a read-only `HeadBucket` so a readiness probe does not write
  an object on every check.

Presigned URLs, if ever used, expire after
`STORAGE_S3_PRESIGN_EXPIRY_SECONDS` (default 300s, capped at 7 days). The current
document APIs stream through the backend and do **not** expose presigned URLs or
storage keys.

## Configuration

| Variable | Default | Notes |
| --- | --- | --- |
| `STORAGE_BACKEND` | `local` | `local` or `s3` |
| `STORAGE_LOCAL_DIR` | `./data/storage` | Local backend root |
| `STORAGE_S3_BUCKET` | — | Required for `s3` |
| `STORAGE_S3_REGION` | — | Required for `s3` |
| `STORAGE_S3_ENDPOINT_URL` | empty | Empty = AWS; set for S3-compatible services |
| `STORAGE_S3_USE_SSL` | `true` | Keep true outside local testing |
| `STORAGE_S3_ADDRESSING_STYLE` | `auto` | `auto`, `path`, or `virtual` |
| `STORAGE_S3_ACCESS_KEY_ID` / `STORAGE_S3_SECRET_ACCESS_KEY` | empty | Must be set together |
| `STORAGE_S3_ALLOW_AMBIENT_CREDENTIALS` | `false` | Opt in to instance/profile credentials |
| `STORAGE_S3_SERVER_SIDE_ENCRYPTION` | empty | `AES256` or `aws:kms` |
| `STORAGE_S3_KMS_KEY_ID` | empty | Required when SSE is `aws:kms` |
| `STORAGE_S3_PRESIGN_EXPIRY_SECONDS` | `300` | 1–604800 |
| `STORAGE_S3_CONNECT_TIMEOUT_SECONDS` | `5` | |
| `STORAGE_S3_READ_TIMEOUT_SECONDS` | `30` | |
| `STORAGE_S3_MAX_ATTEMPTS` | `3` | |

Invalid combinations fail startup: for example `STORAGE_BACKEND=s3` without a
bucket/region, only one of the key pair, `aws:kms` without a key ID, or an
encryption mode other than `AES256`/`aws:kms`. Credentials are supplied through
secrets and are never logged or embedded in the frontend.

### Choosing a backend

- **Single host (default Compose):** local storage on the `app_data` volume is
  durable and simple.
- **Multiple hosts or replicas:** S3-compatible storage is required. A shared
  local volume across hosts is not a supported configuration.
- **AWS:** leave `STORAGE_S3_ENDPOINT_URL` empty, set `USE_SSL=true`,
  `ADDRESSING_STYLE=virtual`, and supply an IAM-scoped key (or explicitly opt in
  to ambient credentials). Use a bucket with public access blocked and default
  encryption enabled.

## Security properties

- Private by default; no public bucket or public object ACL is created.
- The API never returns a storage key, bucket name, endpoint, or filesystem
  path. Downloads go through authorized, owner-scoped routes.
- Keys are generated server-side from content hashes/UUIDs; client-supplied keys
  are not trusted.
- Upload size, type, magic-byte, page, and pixel limits are enforced **before**
  an object is written.
- Ownership is checked against the database row before read or delete; a
  non-owner gets `404`.
- Deletion purges this document's objects before row deletion, so a retried
  purge still finds the keys and stays idempotent.
- Storage errors surface as retryable job failures or explicit API errors; they
  are not swallowed.

## Verification scope (actual)

| Check | Environment | Result |
| --- | --- | --- |
| Local backend behaviour | SQLite/PostgreSQL test suite | Passed |
| S3 adapter unit tests | Moto-free unit tests with a stubbed client | Passed |
| S3 real round-trip | `adobe/s3mock:3.5.0` (S3-compatible test double), opt-in | 18 passed |
| S3 against real AWS / MinIO / Ceph | **Not tested here** | Unverified |

MinIO images were not obtainable from the registries reachable from this
environment; S3Mock was used only as a local S3-compatible test service. S3Mock
is **not** a production storage system, and passing against it does not prove
AWS-specific behaviour such as IAM policy, bucket policy, lifecycle rules, KMS
key policy, or cross-region replication.

## Operational notes

- Enable **bucket versioning** or provider backups so a deletion can be
  recovered, and keep object backup consistent with database backups.
- Configure **lifecycle rules** for abandoned/derived objects; the application
  does not garbage-collect objects outside the document purge flow.
- Configure **encryption at rest** at the bucket/volume level. The application
  can request SSE, but the guarantee comes from the provider.
- Monitor storage errors and retry/dead-letter jobs; the worker records job
  attempts and failures in the database for operational visibility.

## Known limitations

- No presigned direct-to-storage upload path; uploads are proxied through the
  API.
- No cross-region replication, object lock, or legal hold managed by the app.
- No built-in backup/restore for either backend.
- S3 support is validated against an S3-compatible test double only; real
  provider parity (IAM, KMS, lifecycle, bucket policies) requires an
  infrastructure test before claiming production readiness.
