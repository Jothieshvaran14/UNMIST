"""Centralized, validated configuration.

Configuration is read from environment variables and validated at import time.
Invalid configuration fails loudly and safely: the application refuses to start
rather than running with unsafe defaults.

Security notes:
  * ``SECRET_KEY`` must be a long random value. In production a placeholder or a
    short value is rejected.
  * Outbound retrieval is disabled by default (empty allowlist).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


class ConfigurationError(RuntimeError):
    """Raised when the environment configuration is invalid."""


# Signs tokens when SECRET_KEY is unset outside production. It is public, so
# production refuses it like any other placeholder.
_DEVELOPMENT_SECRET = "insecure-development-secret-do-not-use-in-production"
_PLACEHOLDER_SECRETS = {
    "changeme",
    "secret",
    "dev-secret",
    "",
    _DEVELOPMENT_SECRET,
}
# Every value shipped in an ``.env*.example`` template starts with this. Matching
# the prefix keeps the check correct when a template's wording changes.
_PLACEHOLDER_PREFIX = "change-me"

_VALID_ENVIRONMENTS = {"development", "test", "staging", "production"}
# Supported database schemes. Production must use PostgreSQL; SQLite remains
# available for lightweight local development and tests.
_VALID_DATABASE_SCHEMES = {"sqlite", "postgresql", "postgresql+psycopg2"}
# Object storage backends. Both implement the same private ``ObjectStore``
# surface; the domain layer never knows which one is configured.
_VALID_STORAGE_BACKENDS = {"local", "s3"}
# PDF rasterization backends. "pypdfium2" is BSD-3-Clause/Apache-2.0 and
# verified to render; "none" disables rasterization and fails PDFs needing it.
_VALID_PDF_RASTERIZERS = {"pypdfium2", "none"}
# OCR providers. "none" fails explicitly when OCR is requested; "trocr" is the
# real local handwriting model; "fake" is a deterministic test double that is
# refused in production (see ``load_settings``).
_VALID_OCR_PROVIDERS = {"none", "fake", "trocr"}

# The default TrOCR checkpoint is pinned to an immutable commit so a moving
# branch or tag cannot silently change the weights that execute. The SHA was
# read from the Hugging Face model API on 2026-11-06. Deployments that override
# OCR_MODEL_ID must also set OCR_MODEL_REVISION to a commit in that repository.
_DEFAULT_OCR_MODEL_ID = "microsoft/trocr-base-handwritten"
_DEFAULT_OCR_MODEL_REVISION = "eaacaf452b06415df8f10bb6fad3a4c11e609406"
# Inference devices. "auto" resolves to CUDA when actually available, else CPU.
_VALID_OCR_DEVICES = {"auto", "cpu", "cuda"}


def _is_placeholder_secret(value: str) -> bool:
    normalized = value.strip().lower()
    return normalized in _PLACEHOLDER_SECRETS or normalized.startswith(_PLACEHOLDER_PREFIX)


def _env(name: str, default: Optional[str] = None) -> Optional[str]:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value


def _env_int(name: str, default: int, minimum: int = 0, maximum: Optional[int] = None) -> int:
    raw = _env(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:  # pragma: no cover - defensive
        raise ConfigurationError(f"{name} must be an integer, got {raw!r}") from exc
    if value < minimum or (maximum is not None and value > maximum):
        raise ConfigurationError(
            f"{name} must be between {minimum} and {maximum}, got {value}"
        )
    return value


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _host_set(raw: Optional[str]) -> frozenset[str]:
    if not raw:
        return frozenset()
    hosts = set()
    for item in raw.split(","):
        host = item.strip().lower().rstrip(".")
        if host:
            hosts.add(host)
    return frozenset(hosts)


def _env_set(name: str, default: str) -> frozenset[str]:
    """Parse a comma-separated list of lowercase tokens (e.g. allowed formats)."""
    raw = _env(name) or default
    tokens = {token.strip().lower() for token in raw.split(",") if token.strip()}
    if not tokens:
        raise ConfigurationError(f"{name} must contain at least one value")
    return frozenset(tokens)


def _origin_list(raw: Optional[str]) -> tuple[str, ...]:
    """Parse an explicit CORS origin allowlist, preserving scheme and port."""
    if not raw:
        return ()
    return tuple(origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip())


@dataclass(frozen=True)
class Settings:
    environment: str
    log_level: str
    debug: bool
    database_url: str
    test_database_url: str
    db_pool_size: int
    db_max_overflow: int
    db_pool_timeout_seconds: int
    db_pool_recycle_seconds: int
    db_connect_timeout_seconds: int
    secret_key: str
    cors_allowed_origins: tuple[str, ...]
    trusted_hosts: tuple[str, ...]
    access_token_ttl_seconds: int
    refresh_token_ttl_seconds: int
    token_audience: str
    argon2_time_cost: int
    argon2_memory_cost: int
    argon2_parallelism: int
    retrieval_allowed_hosts: frozenset[str]
    retrieval_max_bytes: int
    retrieval_timeout_seconds: int
    retrieval_max_redirects: int
    retrieval_respect_robots: bool
    retrieval_user_agent: str
    llm_provider: str
    storage_backend: str
    storage_local_dir: Path
    storage_bucket: Optional[str]
    # S3-compatible storage (AWS S3, MinIO, or another compatible service).
    # Credentials are supplied through environment/secrets, never defaults.
    storage_s3_endpoint_url: str
    storage_s3_region: str
    storage_s3_bucket: str
    storage_s3_access_key_id: str
    storage_s3_secret_access_key: str
    storage_s3_use_ssl: bool
    storage_s3_addressing_style: str
    storage_s3_server_side_encryption: str
    storage_s3_kms_key_id: str
    storage_s3_presign_expiry_seconds: int
    storage_s3_connect_timeout_seconds: int
    storage_s3_read_timeout_seconds: int
    storage_s3_max_attempts: int
    storage_s3_allow_ambient_credentials: bool
    # Readiness probes must not hang forever when a dependency is unhealthy.
    readiness_timeout_seconds: int
    # Operational worker heartbeat. The worker writes this file atomically;
    # container health checks read it. It is not a public API endpoint.
    worker_health_file: Path
    worker_health_stale_seconds: int
    # Whether ``code`` rubric checks may run submissions on this host. The
    # sandbox shares the API's user and network, so this is a development aid
    # and is refused in production (see ``services/learning/sandbox.py``).
    code_execution_enabled: bool
    job_max_attempts: int
    job_poll_interval_seconds: float
    # How long a claimed (running) job may go without progress before it is
    # considered abandoned and reclaimed. Bounds crash-recovery latency.
    job_lease_seconds: int
    # --- Document ingestion (uploads) -------------------------------------
    upload_max_bytes: int
    upload_max_pages: int
    upload_max_image_pixels: int
    upload_max_image_dimension: int
    upload_allowed_formats: frozenset[str]
    upload_max_per_user: int
    # --- Document preprocessing (Checkpoint C) ----------------------------
    # PDF rasterization backend. "pypdfium2" is the only verified backend;
    # "none" fails PDFs that require rasterization with a clear error.
    pdf_rasterizer: str
    # Rasterization scale (multiplies a 72-DPI PDF point to get pixels).
    pdf_render_scale: float
    # Hard ceiling on a single rendered page's pixel dimension.
    pdf_max_page_dimension: int
    # Working-image normalization target.
    preprocess_max_working_dimension: int
    # Per-page wall-clock budget; exceeding it fails that page.
    preprocess_page_timeout_seconds: float
    # Whole-job wall-clock budget; exceeding it stops before the next page.
    preprocess_job_timeout_seconds: float
    # Ceiling on total pages processed in one job (defends against huge PDFs).
    preprocess_max_total_pages: int
    # Bound on concurrently-running preprocessing jobs (worker-side semaphore).
    preprocess_max_concurrency: int
    # Directory for attempt-scoped temp files; empty -> system temp dir.
    preprocess_temp_dir: str
    # --- OCR (Checkpoint D) ----------------------------------------------
    # Selected OCR provider. "none" (default) fails OCR explicitly rather than
    # inventing text; "trocr" runs real local handwriting inference; "fake" is
    # a deterministic test double that is refused in production.
    ocr_provider: str
    # Model identifier or local directory. Resolved lazily at first inference.
    ocr_model_id: str
    # Immutable model revision (commit SHA) for the default checkpoint; empty
    # means "use the library default", which is only appropriate for a custom
    # model whose revision the operator has pinned separately.
    ocr_model_revision: str
    # Inference device. "auto" picks CUDA only when actually available.
    ocr_device: str
    # Optional HF cache override; empty -> the library default cache.
    ocr_model_cache_dir: str
    # When true, the adapter never downloads: it only uses an already-cached
    # model, so a missing artifact is a fast, explicit capability error.
    ocr_local_files_only: bool
    # Per-page wall-clock budget for the whole OCR stage (segmentation +
    # inference). Exceeding it fails the page.
    ocr_page_timeout_seconds: float
    # Whole-job wall-clock budget for the OCR stage.
    ocr_job_timeout_seconds: float
    # Bound on concurrently-running OCR jobs (worker-side semaphore).
    ocr_max_concurrency: int
    # Ceiling on text regions recognized in one page (bounds cost/latency).
    ocr_max_regions_per_page: int
    # Hard ceiling on a single crop fed to the model (bounds memory).
    ocr_max_crop_dimension: int
    # Minimum ink density for a projection band to count as a text line; guards
    # against treating ruled lines/noise as text.
    ocr_min_line_ink_ratio: float
    # Opt-in switch for the real-model smoke test; ordinary CI never loads a
    # model or downloads artifacts.
    ocr_real_model_smoke_enabled: bool
    # --- document segmentation (Checkpoint E) -----------------------------
    # Version tag stamped on every segment produced by the current rules.
    # Bumping it re-tags machine segments on the next run while preserving
    # reviewer-approved rows (see DocumentSegment docstring).
    segment_algorithm_version: str
    # Safety valve on pages visited by one segmentation job (defensive; the
    # ingest/preprocess page caps already bound normal documents).
    segment_max_pages_per_job: int
    # Ceiling on OCR regions considered for one document (bounds CPU/memory).
    segment_max_regions_per_document: int
    # Ceiling on total candidate segments persisted for one document.
    segment_max_segments_per_document: int
    # Hard cap on how much of a single region's text is fed to the rules.
    segment_max_region_text_length: int
    # Whole-job wall-clock budget for the segmentation stage.
    segment_job_timeout_seconds: float

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def is_test(self) -> bool:
        return self.environment == "test"


def load_settings() -> Settings:
    environment = (_env("ENVIRONMENT") or "development").strip().lower()
    if environment not in _VALID_ENVIRONMENTS:
        raise ConfigurationError(
            f"ENVIRONMENT must be one of {sorted(_VALID_ENVIRONMENTS)}, got {environment!r}"
        )

    debug = _env_bool("DEBUG", False)
    if environment == "production" and debug:
        raise ConfigurationError("DEBUG must be false in production.")

    secret_key = _env("SECRET_KEY") or ""
    if environment == "production":
        if _is_placeholder_secret(secret_key):
            raise ConfigurationError(
                "SECRET_KEY must be set to a long random value in production."
            )
        if len(secret_key) < 32:
            raise ConfigurationError("SECRET_KEY must be at least 32 characters in production.")

    database_url = _env("DATABASE_URL")
    if not database_url:
        if environment == "production":
            raise ConfigurationError(
                "DATABASE_URL is required in production; SQLite is not a production database."
            )
        default_db = (
            "sqlite:///./data/unmist_test.db"
            if environment == "test"
            else "sqlite:///./data/unmist.db"
        )
        database_url = default_db
    scheme = database_url.split(":", 1)[0].strip().lower()
    if scheme not in _VALID_DATABASE_SCHEMES:
        raise ConfigurationError(
            f"DATABASE_URL must use one of {sorted(_VALID_DATABASE_SCHEMES)}, got {scheme!r}"
        )
    if environment == "production" and scheme.startswith("sqlite"):
        raise ConfigurationError(
            "SQLite cannot be used in production; set DATABASE_URL to a PostgreSQL URL."
        )

    cors_allowed_origins = _origin_list(_env("CORS_ALLOWED_ORIGINS"))
    if environment == "production":
        if not cors_allowed_origins:
            raise ConfigurationError(
                "CORS_ALLOWED_ORIGINS must list the trusted frontend origin(s) in production."
            )
        if "*" in cors_allowed_origins:
            raise ConfigurationError(
                "CORS_ALLOWED_ORIGINS must not contain '*' in production; list explicit origins."
            )

    trusted_hosts = tuple(
        host.strip() for host in (_env("TRUSTED_HOSTS") or "").split(",") if host.strip()
    )
    if environment == "production":
        if not trusted_hosts:
            raise ConfigurationError(
                "TRUSTED_HOSTS must list the public hostname(s) in production."
            )
        if "*" in trusted_hosts:
            raise ConfigurationError(
                "TRUSTED_HOSTS must not contain '*' in production; list explicit hostnames."
            )

    storage_backend = (_env("STORAGE_BACKEND") or "local").strip().lower()
    if storage_backend not in _VALID_STORAGE_BACKENDS:
        raise ConfigurationError(
            f"STORAGE_BACKEND must be one of {sorted(_VALID_STORAGE_BACKENDS)}, "
            f"got {storage_backend!r}"
        )
    storage_local_raw = _env("STORAGE_LOCAL_DIR")
    if environment == "production" and storage_backend == "local" and not storage_local_raw:
        raise ConfigurationError(
            "STORAGE_LOCAL_DIR must be set explicitly when STORAGE_BACKEND=local in production."
        )
    storage_local = Path(storage_local_raw or "./data/storage")

    storage_s3_bucket = (_env("STORAGE_S3_BUCKET") or _env("STORAGE_BUCKET") or "").strip()
    storage_s3_region = (_env("STORAGE_S3_REGION") or _env("STORAGE_REGION") or "").strip()
    storage_s3_access_key_id = (_env("STORAGE_S3_ACCESS_KEY_ID") or "").strip()
    storage_s3_secret_access_key = (_env("STORAGE_S3_SECRET_ACCESS_KEY") or "").strip()
    storage_s3_allow_ambient = _env_bool("STORAGE_S3_ALLOW_AMBIENT_CREDENTIALS", False)
    if storage_backend == "s3":
        if not storage_s3_bucket:
            raise ConfigurationError("STORAGE_S3_BUCKET is required when STORAGE_BACKEND=s3.")
        if not storage_s3_region:
            raise ConfigurationError("STORAGE_S3_REGION is required when STORAGE_BACKEND=s3.")
        has_explicit_credentials = bool(
            storage_s3_access_key_id and storage_s3_secret_access_key
        )
        if bool(storage_s3_access_key_id) != bool(storage_s3_secret_access_key):
            raise ConfigurationError(
                "STORAGE_S3_ACCESS_KEY_ID and STORAGE_S3_SECRET_ACCESS_KEY must be set together."
            )
        if (
            environment == "production"
            and not has_explicit_credentials
            and not storage_s3_allow_ambient
        ):
            raise ConfigurationError(
                "S3 credentials must be supplied through secrets in production "
                "(or set STORAGE_S3_ALLOW_AMBIENT_CREDENTIALS=true to use the "
                "platform's workload identity)."
            )
    addressing_style = (_env("STORAGE_S3_ADDRESSING_STYLE") or "auto").strip().lower()
    if addressing_style not in {"auto", "path", "virtual"}:
        raise ConfigurationError(
            "STORAGE_S3_ADDRESSING_STYLE must be one of ['auto', 'path', 'virtual']"
        )
    sse = (_env("STORAGE_S3_SERVER_SIDE_ENCRYPTION") or "").strip()
    if sse not in {"", "AES256", "aws:kms"}:
        raise ConfigurationError(
            "STORAGE_S3_SERVER_SIDE_ENCRYPTION must be empty, 'AES256', or 'aws:kms'"
        )
    if (_env("STORAGE_S3_KMS_KEY_ID") or "").strip() and sse != "aws:kms":
        raise ConfigurationError(
            "STORAGE_S3_KMS_KEY_ID requires STORAGE_S3_SERVER_SIDE_ENCRYPTION=aws:kms"
        )

    # Validate preprocessing settings at startup so a bad deploy fails fast
    # instead of failing at request/job time.
    pdf_rasterizer = (_env("PDF_RASTERIZER") or "pypdfium2").strip().lower()
    if pdf_rasterizer not in _VALID_PDF_RASTERIZERS:
        raise ConfigurationError(
            f"PDF_RASTERIZER must be one of {sorted(_VALID_PDF_RASTERIZERS)}, "
            f"got {pdf_rasterizer!r}"
        )
    pdf_render_scale = float(_env("PDF_RENDER_SCALE") or "2.0")
    if not 0.1 <= pdf_render_scale <= 8.0:
        raise ConfigurationError("PDF_RENDER_SCALE must be between 0.1 and 8.0")
    page_timeout = float(_env("PREPROCESS_PAGE_TIMEOUT_SECONDS") or "60.0")
    if page_timeout <= 0:
        raise ConfigurationError("PREPROCESS_PAGE_TIMEOUT_SECONDS must be positive")
    job_timeout = float(_env("PREPROCESS_JOB_TIMEOUT_SECONDS") or "600.0")
    if job_timeout <= 0:
        raise ConfigurationError("PREPROCESS_JOB_TIMEOUT_SECONDS must be positive")

    code_execution_enabled = _env_bool("CODE_EXECUTION_ENABLED", False)
    if code_execution_enabled and environment == "production":
        raise ConfigurationError(
            "CODE_EXECUTION_ENABLED must be false in production: the code sandbox is "
            "not an isolation boundary, and submissions could read this process's secrets."
        )

    # --- OCR (Checkpoint D) -------------------------------------------------
    # The fake provider is a test double. Silently selecting it in production
    # would fabricate recognition results, so it is refused outright rather
    # than warned about.
    ocr_provider = (_env("OCR_PROVIDER") or "none").strip().lower()
    if ocr_provider not in _VALID_OCR_PROVIDERS:
        raise ConfigurationError(
            f"OCR_PROVIDER must be one of {sorted(_VALID_OCR_PROVIDERS)}, got {ocr_provider!r}"
        )
    if ocr_provider == "fake" and environment == "production":
        raise ConfigurationError(
            "OCR_PROVIDER=fake is a test double and cannot be used in production."
        )
    ocr_device = (_env("OCR_DEVICE") or "auto").strip().lower()
    if ocr_device not in _VALID_OCR_DEVICES:
        raise ConfigurationError(
            f"OCR_DEVICE must be one of {sorted(_VALID_OCR_DEVICES)}, got {ocr_device!r}"
        )
    ocr_model_id = (_env("OCR_MODEL_ID") or _DEFAULT_OCR_MODEL_ID).strip()
    default_revision = (
        _DEFAULT_OCR_MODEL_REVISION if ocr_model_id == _DEFAULT_OCR_MODEL_ID else ""
    )
    ocr_model_revision = (_env("OCR_MODEL_REVISION") or default_revision).strip()
    ocr_page_timeout = float(_env("OCR_PAGE_TIMEOUT_SECONDS") or "120.0")
    if ocr_page_timeout <= 0:
        raise ConfigurationError("OCR_PAGE_TIMEOUT_SECONDS must be positive")
    ocr_job_timeout = float(_env("OCR_JOB_TIMEOUT_SECONDS") or "1800.0")
    if ocr_job_timeout <= 0:
        raise ConfigurationError("OCR_JOB_TIMEOUT_SECONDS must be positive")
    ocr_min_line_ink = float(_env("OCR_MIN_LINE_INK_RATIO") or "0.008")
    if not 0.0 <= ocr_min_line_ink <= 1.0:
        raise ConfigurationError("OCR_MIN_LINE_INK_RATIO must be within [0, 1]")
    segment_job_timeout = float(_env("SEGMENT_JOB_TIMEOUT_SECONDS") or "300.0")
    if segment_job_timeout <= 0:
        raise ConfigurationError("SEGMENT_JOB_TIMEOUT_SECONDS must be positive")

    return Settings(
        environment=environment,
        log_level=(_env("LOG_LEVEL") or "INFO").upper(),
        debug=debug,
        database_url=database_url,
        test_database_url=_env("TEST_DATABASE_URL") or "sqlite:///./data/unmist_test.db",
        db_pool_size=_env_int("DB_POOL_SIZE", 10, 1, 100),
        db_max_overflow=_env_int("DB_MAX_OVERFLOW", 10, 0, 100),
        db_pool_timeout_seconds=_env_int("DB_POOL_TIMEOUT_SECONDS", 30, 1, 300),
        db_pool_recycle_seconds=_env_int("DB_POOL_RECYCLE_SECONDS", 1800, 0, 86400),
        db_connect_timeout_seconds=_env_int("DB_CONNECT_TIMEOUT_SECONDS", 5, 1, 60),
        secret_key=secret_key or _DEVELOPMENT_SECRET,
        cors_allowed_origins=cors_allowed_origins,
        trusted_hosts=trusted_hosts,
        access_token_ttl_seconds=_env_int("ACCESS_TOKEN_TTL_SECONDS", 900, 60, 86400),
        refresh_token_ttl_seconds=_env_int(
            "REFRESH_TOKEN_TTL_SECONDS", 604800, 60, 31536000
        ),
        token_audience=_env("TOKEN_AUDIENCE") or "unmist-api",
        argon2_time_cost=_env_int("ARGON2_TIME_COST", 3, 1, 16),
        argon2_memory_cost=_env_int("ARGON2_MEMORY_COST", 65536, 1024, 1048576),
        argon2_parallelism=_env_int("ARGON2_PARALLELISM", 4, 1, 16),
        retrieval_allowed_hosts=_host_set(_env("RETRIEVAL_ALLOWED_HOSTS")),
        retrieval_max_bytes=_env_int("RETRIEVAL_MAX_BYTES", 10 * 1024 * 1024, 1024),
        retrieval_timeout_seconds=_env_int("RETRIEVAL_TIMEOUT_SECONDS", 20, 1, 300),
        retrieval_max_redirects=_env_int("RETRIEVAL_MAX_REDIRECTS", 3, 0, 10),
        retrieval_respect_robots=_env_bool("RETRIEVAL_RESPECT_ROBOTS", True),
        retrieval_user_agent=_env("RETRIEVAL_USER_AGENT") or "UnmistBot/0.1",
        llm_provider=(_env("LLM_PROVIDER") or "none").strip().lower(),
        storage_backend=storage_backend,
        storage_local_dir=storage_local,
        storage_bucket=storage_s3_bucket or None,
        storage_s3_endpoint_url=(_env("STORAGE_S3_ENDPOINT_URL") or "").strip(),
        storage_s3_region=storage_s3_region,
        storage_s3_bucket=storage_s3_bucket,
        storage_s3_access_key_id=storage_s3_access_key_id,
        storage_s3_secret_access_key=storage_s3_secret_access_key,
        storage_s3_use_ssl=_env_bool("STORAGE_S3_USE_SSL", True),
        storage_s3_addressing_style=addressing_style,
        storage_s3_server_side_encryption=sse,
        storage_s3_kms_key_id=(_env("STORAGE_S3_KMS_KEY_ID") or "").strip(),
        storage_s3_presign_expiry_seconds=_env_int(
            "STORAGE_S3_PRESIGN_EXPIRY_SECONDS", 300, 1, 604800
        ),
        storage_s3_connect_timeout_seconds=_env_int(
            "STORAGE_S3_CONNECT_TIMEOUT_SECONDS", 5, 1, 60
        ),
        storage_s3_read_timeout_seconds=_env_int(
            "STORAGE_S3_READ_TIMEOUT_SECONDS", 30, 1, 300
        ),
        storage_s3_max_attempts=_env_int("STORAGE_S3_MAX_ATTEMPTS", 3, 1, 10),
        storage_s3_allow_ambient_credentials=storage_s3_allow_ambient,
        readiness_timeout_seconds=_env_int("READINESS_TIMEOUT_SECONDS", 5, 1, 60),
        worker_health_file=Path(
            _env("WORKER_HEALTH_FILE") or "./data/worker-health.json"
        ),
        worker_health_stale_seconds=_env_int(
            "WORKER_HEALTH_STALE_SECONDS", 120, 10, 86400
        ),
        code_execution_enabled=code_execution_enabled,
        job_max_attempts=_env_int("JOB_MAX_ATTEMPTS", 3, 1, 20),
        job_poll_interval_seconds=float(
            _env("JOB_POLL_INTERVAL_SECONDS") or "1.0"
        ),
        job_lease_seconds=_env_int("JOB_LEASE_SECONDS", 300, 5, 86400),
        upload_max_bytes=_env_int("UPLOAD_MAX_BYTES", 20 * 1024 * 1024, 1024),
        upload_max_pages=_env_int("UPLOAD_MAX_PAGES", 200, 1, 10000),
        upload_max_image_pixels=_env_int("UPLOAD_MAX_IMAGE_PIXELS", 40_000_000, 1024),
        upload_max_image_dimension=_env_int("UPLOAD_MAX_IMAGE_DIMENSION", 12000, 16),
        upload_allowed_formats=_env_set(
            "UPLOAD_ALLOWED_FORMATS", "pdf,jpg,jpeg,png,tiff"
        ),
        upload_max_per_user=_env_int("UPLOAD_MAX_PER_USER", 1000, 1),
        pdf_rasterizer=pdf_rasterizer,
        pdf_render_scale=pdf_render_scale,
        pdf_max_page_dimension=_env_int("PDF_MAX_PAGE_DIMENSION", 6000, 256),
        preprocess_max_working_dimension=_env_int(
            "PREPROCESS_MAX_WORKING_DIMENSION", 4000, 256
        ),
        preprocess_page_timeout_seconds=page_timeout,
        preprocess_job_timeout_seconds=job_timeout,
        preprocess_max_total_pages=_env_int("PREPROCESS_MAX_TOTAL_PAGES", 200, 1, 10000),
        preprocess_max_concurrency=_env_int("PREPROCESS_MAX_CONCURRENCY", 1, 1, 64),
        preprocess_temp_dir=(_env("PREPROCESS_TEMP_DIR") or "").strip(),
        ocr_provider=ocr_provider,
        ocr_model_id=ocr_model_id,
        ocr_model_revision=ocr_model_revision,
        ocr_device=ocr_device,
        ocr_model_cache_dir=(_env("OCR_MODEL_CACHE_DIR") or "").strip(),
        ocr_local_files_only=_env_bool("OCR_LOCAL_FILES_ONLY", False),
        ocr_page_timeout_seconds=ocr_page_timeout,
        ocr_job_timeout_seconds=ocr_job_timeout,
        ocr_max_concurrency=_env_int("OCR_MAX_CONCURRENCY", 1, 1, 64),
        ocr_max_regions_per_page=_env_int("OCR_MAX_REGIONS_PER_PAGE", 64, 1, 2000),
        ocr_max_crop_dimension=_env_int("OCR_MAX_CROP_DIMENSION", 4096, 32, 20000),
        ocr_min_line_ink_ratio=ocr_min_line_ink,
        ocr_real_model_smoke_enabled=_env_bool("OCR_REAL_MODEL_SMOKE_ENABLED", False),
        segment_algorithm_version=(
            _env("SEGMENT_ALGORITHM_VERSION") or "seg-baseline-v1"
        ).strip(),
        segment_max_pages_per_job=_env_int("SEGMENT_MAX_PAGES_PER_JOB", 500, 1, 100000),
        segment_max_regions_per_document=_env_int(
            "SEGMENT_MAX_REGIONS_PER_DOCUMENT", 20000, 1, 1_000_000
        ),
        segment_max_segments_per_document=_env_int(
            "SEGMENT_MAX_SEGMENTS_PER_DOCUMENT", 5000, 1, 250_000
        ),
        segment_max_region_text_length=_env_int(
            "SEGMENT_MAX_REGION_TEXT_LENGTH", 20000, 1, 1_000_000
        ),
        segment_job_timeout_seconds=segment_job_timeout,
    )


_settings: Optional[Settings] = None


def get_settings() -> Settings:
    """Return the process-wide settings, loading them once."""
    global _settings
    if _settings is None:
        _settings = load_settings()
    return _settings


def reset_settings_for_tests() -> None:
    """Clear the cached settings (used by tests)."""
    global _settings
    _settings = None
