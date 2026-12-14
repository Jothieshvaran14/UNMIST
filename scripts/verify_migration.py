"""Verify that the migrated schema matches the SQLAlchemy model metadata.

Usage::

    PYTHONPATH=backend python scripts/verify_migration.py data/unmist.db
    PYTHONPATH=backend python scripts/verify_migration.py \
        postgresql+psycopg2://unmist:...@localhost:5432/unmist

The argument may be a SQLite path (the historical behaviour) or a full
SQLAlchemy URL. The check compares table names, column names, and the Alembic
version against the single migration head, so a migration that creates the
right tables but omits a column is caught.
"""

from __future__ import annotations

import sys
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.db import Base  # noqa: E402
from app.models import (  # noqa: E402,F401
    audit,
    documents,
    job,
    knowledge,
    learning,
    org,
    portfolio,
    retention,
    user,
)


def _url_from_arg(value: str) -> str:
    if "://" in value:
        return value
    return f"sqlite:///{value}"


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in {"-h", "--help"}:
        print(__doc__)
        return 0
    target = args[0] if args else "data/migration_check.db"
    url = _url_from_arg(target)
    engine = create_engine(url)

    inspector = inspect(engine)
    migrated = set(inspector.get_table_names())
    expected = set(Base.metadata.tables.keys())
    missing = sorted(expected - migrated)
    extra = sorted(migrated - expected - {"alembic_version"})

    column_problems: list[str] = []
    for table_name in sorted(expected & migrated):
        actual_columns = {column["name"] for column in inspector.get_columns(table_name)}
        expected_columns = {column.name for column in Base.metadata.tables[table_name].columns}
        missing_columns = sorted(expected_columns - actual_columns)
        extra_columns = sorted(actual_columns - expected_columns)
        if missing_columns:
            column_problems.append(f"{table_name}: missing columns {missing_columns}")
        if extra_columns:
            column_problems.append(f"{table_name}: unexpected columns {extra_columns}")

    config = Config(str(REPO / "alembic.ini"))
    config.set_main_option("script_location", str(REPO / "migrations"))
    head = ScriptDirectory.from_config(config).get_current_head()
    db_revision = None
    if "alembic_version" in migrated:
        with engine.connect() as connection:
            db_revision = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one_or_none()

    print(f"database: {url.split('@')[-1] if '@' in url else url}")
    print(f"expected tables: {len(expected)}")
    print(f"migrated tables: {len(migrated)}")
    print(f"migration head: {head}")
    print(f"database revision: {db_revision}")
    if missing:
        print("MISSING from migration:", missing)
    if extra:
        print("EXTRA in migration:", extra)
    for problem in column_problems:
        print("COLUMN MISMATCH:", problem)
    if db_revision != head:
        print("REVISION MISMATCH: database is not at the single migration head")

    if not missing and not extra and not column_problems and db_revision == head:
        print("OK: migrated schema matches model metadata and the migration head")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
