#!/bin/sh
# One-shot migration job. Run exactly one of these per deployment, before any
# API or worker replica starts. It is safe to re-run: Alembic is idempotent at
# the current head.
set -eu

exec python -m alembic upgrade head
