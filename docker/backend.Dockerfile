# syntax=docker/dockerfile:1.7
# Unmist backend image: API and background worker share this image.
#
# Build from the repository root:
#   docker build -f docker/backend.Dockerfile -t unmist-backend .
#
# OCR (torch + transformers) is opt-in because it is hundreds of megabytes:
#   docker build -f docker/backend.Dockerfile --build-arg INSTALL_OCR=true -t unmist-backend .

FROM python:3.10-slim AS builder

ARG INSTALL_OCR=false
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /build
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    # PDF rasterization is required by the document pipeline in production.
    && pip install --no-cache-dir "pypdfium2==5.14.0"

# The CPU-only wheels avoid pulling the large CUDA runtime into the image.
RUN if [ "$INSTALL_OCR" = "true" ]; then \
        pip install --no-cache-dir \
            --index-url https://download.pytorch.org/whl/cpu \
            "torch==2.3.1" "torchvision==0.18.1" \
        && pip install --no-cache-dir "transformers==4.57.3"; \
    fi


FROM python:3.10-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    PATH="/opt/venv/bin:$PATH"

# Unprivileged runtime user. UID/GID are fixed so volume ownership is stable.
RUN groupadd --system --gid 10001 unmist \
    && useradd --system --uid 10001 --gid unmist --home-dir /app --shell /usr/sbin/nologin unmist

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
COPY --chown=unmist:unmist backend ./backend
COPY --chown=unmist:unmist migrations ./migrations
COPY --chown=unmist:unmist alembic.ini ./alembic.ini
COPY --chown=unmist:unmist scripts ./scripts
COPY --chown=unmist:unmist docker ./docker
RUN chmod +x /app/docker/*.sh \
    && mkdir -p /app/data \
    && chown -R unmist:unmist /app/data

USER unmist
EXPOSE 8000
STOPSIGNAL SIGTERM

# Liveness only; readiness is checked by the orchestrator through /readyz.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).status == 200 else 1)"]

CMD ["/app/docker/run-api.sh"]
