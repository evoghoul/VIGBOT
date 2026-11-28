"""
Phase 6 Database Tests: Alembic Migrations (unpooled URL), Indexes, Reversibility, and Production Seed Gate.
All migration tests operate strictly on isolated throwaway copies in tmp_path.
"""

import os
import shutil
import sqlite3
from unittest.mock import MagicMock, patch

from alembic import command
from alembic.config import Config

from app.config import settings
from app.db_indexes import PERFORMANCE_INDEXES
from app.db_init import init_postgres_schema


def _make_alembic_cfg(db_url: str) -> Config:
    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    cfg = Config(os.path.join(backend_dir, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(backend_dir, "alembic"))
    return cfg


def test_alembic_prefers_unpooled_url_for_migrations(monkeypatch):
    monkeypatch.delenv("ALEMBIC_DATABASE_URL", raising=False)
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql://user:pw@ep-pooler.neon.tech/neondb")
    monkeypatch.setattr(settings, "DATABASE_URL_UNPOOLED", "postgresql://user:pw@ep-direct.neon.tech/neondb")

    url = settings.get_migration_database_url()
    assert "ep-direct.neon.tech" in url
    assert url.startswith("postgresql+psycopg://")

    # Falls back to runtime DATABASE_URL when DATABASE_URL_UNPOOLED is unset
    monkeypatch.setattr(settings, "DATABASE_URL_UNPOOLED", "")
    fallback_url = settings.get_migration_database_url()
    assert "ep-pooler.neon.tech" in fallback_url
    assert fallback_url.startswith("postgresql+psycopg://")


def test_alembic_upgrade_downgrade_on_throwaway_fresh_and_copied_sqlite(tmp_path, monkeypatch):
    # 1. Fresh empty throwaway SQLite DB: 0001 creates baseline, 0002 adds indexes, downgrade cleans cleanly
    fresh_db = tmp_path / "fresh.db"
    fresh_url = f"sqlite:///{fresh_db.as_posix()}"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", fresh_url)
    cfg = _make_alembic_cfg(fresh_url)

    command.upgrade(cfg, "head")
    conn = sqlite3.connect(str(fresh_db))
    idxs = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
    assert "idx_students_roll_no" in idxs
    assert "idx_messages_conv_created" in idxs
    assert "idx_service_requests_student_created" in idxs

    command.downgrade(cfg, "20261128_0001")
    idxs_after_down = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall()}
    assert "idx_students_roll_no" not in idxs_after_down
    assert "idx_messages_conv_created" not in idxs_after_down

    # Re-apply cleanly
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    conn.close()

    # 2. Throwaway copy of populated database/vigbot.db: stamp 0001 + upgrade head preserves all data rows and indexes
    repo_db = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "database", "vigbot.db"))
    copied_db = tmp_path / "vigbot_copy.db"
    shutil.copy2(repo_db, copied_db)
    copy_url = f"sqlite:///{copied_db.as_posix()}"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", copy_url)

    c2 = sqlite3.connect(str(copied_db))
    students_before = c2.execute("SELECT COUNT(*) FROM students").fetchone()[0]
    c2.close()

    command.stamp(cfg, "20261128_0001")
    command.upgrade(cfg, "head")

    c2 = sqlite3.connect(str(copied_db))
    students_after = c2.execute("SELECT COUNT(*) FROM students").fetchone()[0]
    copy_idxs = {r[0] for r in c2.execute("SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall()}
    c2.close()

    assert students_before == students_after > 0
    for idx_name, tbl_name, _ in PERFORMANCE_INDEXES:
        assert idx_name in copy_idxs, f"Missing index {idx_name} on {tbl_name}"


def test_production_startup_disables_demo_auto_seeding(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "ENABLE_DB_AUTO_SEED", True)

    mock_cur = MagicMock()
    mock_cur.fetchone.return_value = (1,)
    mock_cur.fetchall.return_value = [("students",)]
    mock_conn = MagicMock()
    mock_conn.cursor.return_value = mock_cur

    with patch("app.database.is_postgres_configured", return_value=True), \
         patch("app.database.get_db_connection", return_value=mock_conn), \
         patch("app.db_init._create_tables") as mock_tables, \
         patch("app.db_init._seed_calendar_events") as mock_seed_cal, \
         patch("app.db_init._seed_policies") as mock_seed_pol:

        init_postgres_schema()
        mock_tables.assert_called_once()
        mock_seed_cal.assert_not_called()
        mock_seed_pol.assert_not_called()

        # Non-production with ENABLE_DB_AUTO_SEED=True seeds idempotently
        monkeypatch.setattr(settings, "ENVIRONMENT", "development")
        init_postgres_schema()
        mock_seed_cal.assert_called_once()
        mock_seed_pol.assert_called_once()
