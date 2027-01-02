# Security

This document describes the security posture of the Unmist backend: what is
implemented, what is a documented limitation, and what is deliberately not
claimed. It is written to be verifiable — every "implemented" control has code
and, where applicable, a test.

## Threat model (what we defend against)

- **Credential theft** — passwords and refresh tokens must not leak from the DB.
- **Token forgery / replay** — access tokens must be verifiable and short-lived;
  refresh tokens must be revocable and single-use.
- **Broken object-level authorization (BOLA/IDOR)** — a valid user must not read
  or mutate another tenant's data by guessing IDs.
- **SSRF** — the retrieval feature must not be usable to reach internal
  networks, cloud metadata endpoints, or loopback services.
- **Data fabrication** — the system must not present invented content as
  verified knowledge or evidence.
- **Unbounded resource use** — retrieval and sandbox execution must be bounded
  in size and time.

## Authentication

Implemented in `security/passwords.py`, `security/tokens.py`,
`services/auth.py`:

- **Argon2id** password hashing (memory-hard KDF; cost parameters are
  configurable and validated at startup).
- **Access tokens** are short-lived HS256 JWTs with `sub`, `iat`, `nbf`, `exp`,
  `aud`, `typ`, and `jti` claims. `typ` is checked on decode so a refresh token
  can never be used as an access token.
- **Refresh tokens** are opaque, high-entropy values. **Only their SHA-256
  hash is stored**, so a DB leak does not expose usable tokens.
- **Refresh rotation**: each use issues a new refresh token and revokes the old
  one. Reuse of an already-rotated token is treated as theft: every token
  descended from it is revoked and an `auth.refresh.reuse_detected` audit event
  is stored. Other sessions of the same user are unaffected. Rows are locked, so
  concurrent uses of one token cannot both succeed. A token revoked by logout is
  rejected without triggering this.

### Limitations

- **HS256 with a shared secret.** This is symmetric; every verifier must hold
  the secret. For multi-service or zero-trust deployments, migrate to asymmetric
  signing (RS256/ES256) or an internal token service. Not implemented here.
- **No MFA, no password reset, no account lockout/rate limiting** at the app
  layer. Deploy behind a rate-limiting proxy and add these before production
  exposure. Not implemented here.
- **Token revocation is refresh-only.** Access tokens are stateless and remain
  valid until expiry (default 15 min). There is no access-token denylist.

## Authorization (multi-tenant isolation)

Implemented in `security/dependencies.py`, `security/rbac.py`,
`services/orgs.py`:

- Roles: **owner / admin / faculty / member / student**, resolved
  **server-side** on every org-scoped route via an `OrgRole` dependency.
- **Nobody acts above their own rank.** Adding, changing or removing a member
  requires a role at least as high as both the member's current role and the new
  one, so an admin cannot create, demote or remove an owner.
- **Reading and changing a topic are separate rules.** Members may read an
  organization topic; ingesting sources, building or rolling back its graph, and
  authoring questions require `faculty` or higher.
- **A caller-supplied `org_id` is never trusted.** On attempts, diagnoses,
  questions and rubrics it must be the topic's organization or, for a personal
  topic, one the caller belongs to.
- **Diagnosis follows topic visibility**, because its result names the topic's
  concepts and one of its questions.
- Resource access is always scoped by the caller's tenant; IDs alone never grant
  access.

### Document endpoints (processing, OCR regions, segmentation)

`api/v1/documents.py` applies the same rule to every document-scoped route,
including the Checkpoint E segmentation endpoints
(`POST /documents/{id}/segment`, `GET .../segmentation`,
`GET .../segments`, `POST .../segments/{sid}/review`):

- **Ownership is checked server-side on every request**, including the segment
  review mutation. The document is resolved against the caller's
  `owner_user_id` first, and the segment is then matched to that document —
  so a segment id alone never grants access.
- **Cross-tenant access returns `404`, not `403`.** A `403` would confirm that
  a guessed id exists; `404` gives no existence signal. Verified in
  `test_documents_segmentation.py` S22 and `test_documents_ocr_pipeline.py`.
- **Review mutations are audited** (`document.segment_review`) with the actor,
  resource id, review action, resulting revision, and the segment's
  type/uncertainty, through the same redacting `services/audit.py` used
  everywhere else.
- **Review is append-only.** Corrections write a new `segment_reviews` row and
  bump `revision`; the segment row records the current value and reviewer.
  Segmentation runs can never delete or overwrite a reviewed segment, so a
  reprocess cannot launder away a human correction.
- **Responses carry no storage keys, filesystem paths, or stack traces.**
  Failures surface a bounded category plus a short, sanitized detail string.

### Limitations

- Authorization is enforced in the service layer by convention. There is no
  centralized query-level row-filtering middleware, so a future route that
  forgets the dependency would be a BOLA risk. Mitigated by review + tests, not
  by a hard framework guarantee.

### Cross-tenant defects found and fixed (Checkpoint F)

The Checkpoint F integration audit reviewed the *non-document* read surfaces
against the same standard. Two broke it. Both were reproduced against the live
app before the fix and re-verified as closed afterwards, and both are now
guarded by `backend/tests/test_cross_tenant_authorization.py`.

**1. `GET /api/v1/topics` leaked every user's personal topics.**
`graph_service.list_topics` filtered only on `org_id IS NULL`, while
`create_topic` hardcodes `org_id=None` — so that predicate matched every
personal topic in the database regardless of owner. *Before:* a second user's
listing returned the first user's private topic. *After:* listing goes through
the same `authorize_topic_access` rule as single-topic reads — personal topics
to their creator, org topics to members — and the pagination total is scoped
with them.

**2. Question/assessment routes had no object-level authorization.**
`GET /api/v1/questions/{id}` was a bare `session.get`, returning another
tenant's question **including `reference_answer`, the grading key**. The same
hole existed on `GET`/`POST /questions/{id}/rubrics` and `POST /assessments`.
*After:* every question route resolves through its topic via a single shared
`graph_service.authorize_topic_access`, and `POST /questions` additionally
refuses to attach a question to a topic the caller cannot write to.

This is the concrete form of the BOLA risk described under Limitations above:
the rule existed and was applied on documents and single-topic reads, but had
simply not been applied to these routes. The fix moves the decision into the
service layer so the knowledge and learning routes cannot drift apart again.

### Graph and overview read authorization (Phase E Batch B)

The two new read-only endpoints reuse the canonical rules rather than adding a
second authorization path:

- **`GET /api/v1/graph`** scopes every query through
  `graph_service.visible_topic_ids(caller)`. An optional `topic_id` is resolved
  with `authorize_topic_access` first, so a caller cannot request another user's
  personal topic or a non-member org topic by guessing an id. The response is
  bounded (`limit` 1–2000, default 500) and reports `truncated`; there is **no
  graph write API**. Only the caller's own `MasteryEstimate` rows are joined.
- **`GET /api/v1/overview`** computes document counts against
  `SourceDocument.owner_user_id` (plus `org_id` when supplied), topic/question
  counts through the visible-topic rule, and assessment/retention/mastery
  counts against the caller's learner id. It returns aggregates only — no
  document contents, storage keys, or other users' rows.
- **`/me/profile` regression.** `build_profile` previously filtered
  `Topic.org_id == org_id`; with `org_id=None` that matched *every* personal
  topic in the database. It now scopes through
  `visible_topic_ids(learner_id)`, and `test_graph_and_overview.py` asserts a
  user sees only their own personal topic. This is the same class of defect as
  the Checkpoint F topic-listing leak, fixed at the same shared boundary.

### Question/rubric authoring and human review (Phase E Batch C)

Authoring and review reuse the canonical topic-authorization rule; no second
authorization path was added:

- **Authoring is topic-scoped.** `POST /questions`, `PATCH /questions/{id}`,
  `POST /questions/{id}/rubrics` and
  `PATCH /questions/{id}/rubrics/{rubric_id}` resolve the question's topic with
  `authorize_topic_access` and require write authority: a personal topic is
  writable by its creator, an org topic requires `faculty` or higher. A caller
  cannot attach a question to, or edit a rubric under, a topic they cannot write.
- **The answer key is author-only.** The catalogue and learner detail responses
  never carry `reference_answer` or grading `checks`; learners receive
  `reference_visible=false` and redacted rubric checks. The authoring pages
  refuse to render their forms when the server withholds that material, rather
  than showing an empty editor.
- **Review is author-scoped.** `GET /reviews`, `GET /reviews/{id}` and
  `POST /reviews/{id}/resolve` are limited to topics the caller may author. The
  queue returns `200` empty for a caller with no authorable topics (no existence
  signal); detail and resolution return `403` for an unauthorized reviewer.
  Cross-tenant question/rubric/review access, unauthorized modification and
  answer-key/evidence leakage all have negative tests in
  `test_learning_authoring_review.py`.
- **The machine result is immutable.** Resolution writes the human decision to
  separate `final_points` / `review_*` columns and appends a `criterion_reviews`
  row; the machine `points`, `explanation` and `evidence_spans` are never
  overwritten. The attempt's `score` becomes the recomputed final score while
  `machine_score` preserves the deterministic total.
- **Resolution is single-shot and conflict-safe.** `review_revision` plus a
  unique `criterion_result_id` mean a duplicate or stale resolution returns
  `409` instead of silently overwriting another reviewer's decision. The
  reviewer id, timestamp and decision are recorded and audited.
- **No impersonation of the learner.** A review never rewrites the learner's
  stored response; it only records a criterion-level human judgment with the
  reviewer's identity.

**Limitation:** mastery and progress are **not** recomputed after a review
correction. A human score change updates the attempt score, not the BKT estimate
or retention schedule.

## SSRF defense (retrieval)

Implemented in `services/knowledge/retrieval.py`, tested in
`backend/tests/test_retrieval.py`:

- **Deny by default.** An empty `RETRIEVAL_ALLOWED_HOSTS` allowlist blocks all
  outbound retrieval.
- **Scheme allowlist**: only `http`/`https`.
- **Host allowlist**: exact host match against the configured set.
- **IP validation after DNS resolution**: the resolved addresses are checked
  with `ipaddress.is_global`; private, loopback, link-local, reserved,
  multicast, and otherwise non-global addresses are rejected. A literal
  non-global IP in the URL is rejected before resolution.
- **Redirect re-validation**: every redirect hop is re-checked for scheme, host,
  and IP, and the redirect count is bounded.
- **robots.txt** is respected (self-contained parser; the stdlib parser is
  unavailable in this Python build).
- **Bounded responses**: connection/read timeouts and a streaming max-size cap
  prevent unbounded reads.
- **No credentials forwarded**: no cookies, auth headers, or proxies are attached
  to outbound requests; the User-Agent is explicit, not disguised.

### Limitations

- **DNS rebinding is mitigated, not eliminated.** We resolve and then let
  `httpx` resolve again for the actual connection. A fully hardened client pins
  the resolved IP for the connection. Not implemented here.
- **robots.txt failures fail open** (an unreachable robots.txt is treated as
  "no rules"). This favors availability; strict deployments may want fail-closed.

## Data-handling & privacy

- **Audit trail** (`services/audit.py`): append-only `audit_events` with
  **secret redaction** before persistence.
- **Secrets** are read from environment variables; `.env` is git-ignored,
  `.env.example` and `.env.production.example` carry placeholders only, and no
  secret is copied into an image layer or the frontend build. The production
  template requires `SECRET_KEY` and the database password to be replaced.
- **Production startup checks** (`config.py`): a placeholder or short
  `SECRET_KEY`, a SQLite `DATABASE_URL`, a wildcard/missing CORS allowlist,
  missing `TRUSTED_HOSTS`, `DEBUG=true`, the `fake` OCR provider, or incomplete
  S3 credentials in production **abort startup** instead of running insecurely.
- **No fabricated data**: extraction and diagnosis return `insufficient_evidence`
  rather than guessing; model-generated content is kept separate from verified
  graph content and labeled.
- **Private document storage** (`services/storage.py`): uploaded originals and
  derived page artifacts are stored under app-generated opaque keys — never the
  user's filename. The local backend uses a private root; the S3 backend writes
  private objects with conditional immutable puts. Neither has public URLs or
  listing. Originals are immutable (`put` refuses overwrite) and reads verify
  the content hash.
- **Untrusted uploads**: format is decided by magic bytes and confirmed by a
  real parser, never by the client's MIME type or filename; the extension must
  agree or the upload is rejected. Oversized bodies are rejected while
  streaming. PDFs are rasterized by a licensed backend that does not execute
  embedded content or fetch external resources.
- **Processing state is bounded**: failures persist only a coarse error
  category plus a sanitized detail — never raw exception text, file contents,
  storage keys, or stack traces — and the processing-status API exposes only
  lifecycle facts.
- **OCR results are traceable and owner-scoped** (`ocr_pipeline.py`,
  `api/v1/documents.py`): recognized regions carry model provenance (provider,
  model id, processing version) and are served only through an owner-authorized
  endpoint that never returns storage keys or paths. TrOCR reports no calibrated
  confidence, so regions store `NULL` rather than a token score mislabelled as
  correctness. Line crops are processed in-process; no page image or crop is
  sent to a third-party API, and the model runs locally. Recognition output is
  stored as *unverified* machine text, separate from any human-confirmed
  correction (a reviewed region is never overwritten by a re-run).

### Limitations

- **No application-level encryption at rest or field-level encryption.** Local
  storage relies on volume/disk encryption; the S3 adapter can request
  `AES256`/`aws:kms`, but the guarantee is the provider's. TLS in transit is
  expected to be terminated at the proxy/load balancer; the Compose stack does
  not include a TLS edge. Not implemented in-app.
- **No PII export/erasure (GDPR) endpoints.** Not implemented.
- **Document deletion exists but is immediate — there is no retention
  schedule.** `DELETE /documents/{id}` now drives an idempotent purge
  (`document.purge` handler): the document's own storage objects are removed
  before its derived rows, then a `deleted` tombstone is written under a lease
  check; reads of a purged document return 404 and the library list excludes
  it. Covered by `test_documents_ocr_trigger_and_deletion.py`, including on
  PostgreSQL. Still missing: `Org.data_retention_days` is a stored column
  nothing reads, so there is no *scheduled* retention enforcement, and no PII
  export/erasure endpoint (see above).

## Frontend / UI (Phase E Batch A)

The Batch A change is presentation and shell behaviour; it adds no API surface
and no new data exposure. The security-relevant properties are:

- **Tokens stay in memory for the session.** The sign-in page states this
  explicitly, and the shell never writes an access or refresh token to
  `localStorage`. The only persisted browser value is the non-sensitive sidebar
  collapse preference (`unmist.sidebar.collapsed`), which is read inside a
  `try/catch` so a blocked storage API cannot break navigation.
- **The account menu is not a privilege boundary.** Settings, Portfolio, and
  Sign out are ordinary links/actions; every route and every API call is still
  authorized server-side. Hiding a control is never used as an access control.
- **No secrets or internals in the UI.** The shell renders the signed-in user's
  own name/email and their first organization membership only; it does not
  display storage keys, tokens, stack traces, or another tenant's data.
- **Honest failure states.** The connectivity indicator calls the real
  `GET /v1/health` and shows `API unreachable` / `API error` with a manual retry
  rather than claiming connectivity it has not verified.
- **Keyboard and focus handling.** The mobile drawer and account menu close on
  Escape and return focus to their trigger; the shell exposes a skip link and
  labelled navigation/breadcrumb landmarks.

**Limitations:** there is no automated accessibility or cross-browser suite, and
the dark theme was checked through the accessibility tree and computed styles,
not a pixel-level visual regression suite. CSP and security headers are now
configured for the container deployment (`docker/nginx.conf`): SPA fallback,
`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`,
`Permissions-Policy`, and a same-origin CSP. HSTS is present but commented out
until TLS terminates in front of the container; CDN/WAF configuration and
cross-browser header verification remain deployment concerns.

## Production configuration, secrets, and containers

- **Environment separation.** `development`, `test`, `staging`, and
  `production` are explicit. Development defaults (dev fallback secret, SQLite)
  are refused in production. Docker Compose runs the app as `production`; the
  disposable smoke override deliberately runs as `staging` with the `fake` OCR
  provider, which production refuses.
- **Fail-closed configuration.** Missing/invalid `DATABASE_URL`, a SQLite URL,
  a placeholder or short `SECRET_KEY`, missing/`*` CORS origins, missing trusted
  hosts, debug mode, the fake OCR provider, or incomplete/inconsistent S3
  settings raise `ConfigurationError` at import time.
- **Secrets handling.** Secrets arrive via environment/secret injection at
  runtime; they are not in image layers, the repository, logs, or the frontend
  bundle. The frontend only receives public `VITE_*` build values. Audit logging
  redacts secret-shaped fields.
- **Network boundaries.** Only the frontend publishes a port. PostgreSQL and the
  worker sit on an `internal: true` network; the API is additionally on the edge
  network to serve nginx's proxy. The browser talks to the API on the same
  origin, so the access token is not sent cross-origin.
- **Container hardening.** Both images run as non-root (backend UID 10001,
  nginx UID 101), with `no-new-privileges`, read-only root filesystems, and
  dedicated tmpfs mounts. The backend runtime image excludes
  `requirements-dev.txt` tooling; CI asserts `pytest` is not importable.
- **Health separation.** `/healthz` is liveness only and does not fail on a
  transient database/storage outage. `/readyz` checks dependencies with a
  wall-clock bound and returns stable reason codes without leaking credentials
  or connection strings. The worker exposes health through a heartbeat file, not
  the API.
- **Startup ordering.** A one-shot migration service runs before replicas;
  replicas never migrate. Restart policies and stop grace periods let in-flight
  jobs finish.

**Limitations:** the stack does not include TLS termination, rate limiting, a
WAF, a secret manager integration, or automated backup. Those remain
operator-supplied controls. A cloud deployment has not been performed or
verified. See [`deployment.md`](deployment.md) and
[`production-checklist.md`](production-checklist.md).

## Code execution and author-supplied patterns

**Submitted code does not run by default.** `services/learning/sandbox.py`
refuses to start a process unless `CODE_EXECUTION_ENABLED=true`, and
`config.py` refuses that setting in production. A `code` criterion is sent to
human review instead of being graded automatically.

The reason is that the sandbox is not an isolation boundary. It is a subprocess
with resource limits and a construct deny-list, running as the API's own user:
submitted code can read the API's environment, including `SECRET_KEY` and
`DATABASE_URL`, and the deny-list is easy to bypass. Any registered user can
author a rubric on a personal topic, so enabling it gives every user code
execution on the host. Use it only for local development with trusted code.
Offering it in production needs a container or gVisor/Firecracker-style sandbox
with its own user, no network, and none of the API's secrets. Not implemented
here.

**Regex checks are time-limited** (`services/learning/safe_regex.py`). Python's
`re` cannot be interrupted and blocks the whole process while it matches, so
patterns run in a short-lived child process limited to one second of CPU time. A
pattern that exceeds it is sent to human review.

## Public portfolio claims

Entries a learner adds are always stored and published as self-reported; the API
has no way to mark one as assessed. Revision `a8c4e1f70b36` relabels entries
created before this rule. No code path creates assessed entries yet.

## Dependency & supply-chain posture

- Backend dependencies are **pinned** in `requirements.txt` (runtime only);
  test/lint/CI tooling is split into `requirements-dev.txt`, so the production
  image does not carry it. Frontend dependencies are pinned by
  `package-lock.json`, which CI installs from with `npm ci`.
- **Production images** are multi-stage, non-root, and built from pinned base
  images; the runtime image is verified in CI to exclude dev/test tools.
- **CI dependency scanning is configured:** the frontend job *gates* on
  `npm audit --omit=dev --audit-level=high` and reports a full `npm audit`
  informationally; the backend job reports `pip-audit` informationally
  (`continue-on-error`) because the requirements are pinned without hashes.
- **SAST and secret scanning are configured:** bandit gates on medium/high
  findings (the all-severity run is informational and prints reviewed
  low-severity findings), and gitleaks scans the full git history. The one
  audited false positive (a deterministic test-only `SECRET_KEY`) is recorded
  in `.gitleaksignore`.
- **No hash-pinning** (`--require-hashes` / lockfile integrity for the Python
  tree) is configured. Not implemented here.

## Known gaps (explicitly not implemented)

| Gap | Risk | Recommendation |
| --- | --- | --- |
| No rate limiting / lockout | Brute force, credential stuffing, repeated expensive requests | Add at proxy + app layer |
| No MFA | Account takeover | Add TOTP/WebAuthn |
| No access-token denylist | Stolen access token valid until expiry | Keep TTL short; add denylist if needed |
| HS256 shared secret | Secret sprawl | Migrate to RS256/ES256 |
| No isolated code runner | `code` criteria need human review | Add container/VM isolation, then allow execution |
| DNS rebinding not fully pinned | SSRF via rebind | Pin resolved IP per connection |
| No encryption at rest in-app | Data exposure on disk/bucket leak | Use volume/bucket encryption; optionally set `STORAGE_S3_SERVER_SIDE_ENCRYPTION` |
| No GDPR export/erasure | Compliance | Add subject-access/erasure endpoints |
| No fuzzing in CI | Parser/input edge cases may be missed | Add coverage-guided fuzzing for retrieval/extraction parsers |

## Reporting

This is a pre-release foundation. If you find a vulnerability, please open a
private security advisory rather than a public issue.
