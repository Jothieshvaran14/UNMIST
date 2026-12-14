#!/bin/sh
# API process. Configuration is validated by the application at startup, so a
# missing or unsafe value fails the container instead of running with defaults.
set -eu

exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --workers "${WEB_CONCURRENCY:-2}" \
    --proxy-headers \
    --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1}"
