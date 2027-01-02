"""The data migration that relabels portfolio items claimed as assessed."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"


def test_existing_portfolio_items_become_self_reported(tmp_path, monkeypatch):
    """Until now only learners could create items, whatever the flag said."""
    url = f"sqlite:///{tmp_path / 'portfolio.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    # No ini file: loading one would reconfigure logging for the whole test run.
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))

    command.upgrade(config, "f3a9c1d7e2b4")
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO users (id, email, email_verified, password_hash, "
                "is_active, is_superuser) VALUES ('u', 'u@example.com', 0, 'x', 1, 0)"
            )
        )
        for item_id, flag in (("claimed", 0), ("honest", 1)):
            connection.execute(
                text(
                    "INSERT INTO portfolio_items (id, user_id, item_type, title, "
                    "is_self_reported, visibility) "
                    "VALUES (:id, 'u', 'certificate', 'PhD', :flag, 'public')"
                ),
                {"id": item_id, "flag": flag},
            )

    command.upgrade(config, "head")

    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT id, is_self_reported FROM portfolio_items ORDER BY id")
        ).all()
    engine.dispose()
    assert [tuple(row) for row in rows] == [("claimed", 1), ("honest", 1)]
