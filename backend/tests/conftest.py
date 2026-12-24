"""Shared fixtures."""

import sys
from datetime import datetime
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config.settings import Settings  # noqa: E402
from demo.seed import seed  # noqa: E402
from utils.db import connect, ensure_database  # noqa: E402

NOW = datetime(2026, 12, 24, 6, 0, 0)


@pytest.fixture
def db_path(tmp_path):
    """An empty database with the current schema."""
    path = str(tmp_path / "keel.db")
    ensure_database(path)
    return path


@pytest.fixture
def route_db(db_path):
    """Three small shipments: two through Hamburg, one through Wilhelmshaven."""
    conn = connect(db_path)
    conn.execute("INSERT INTO project VALUES (1, 'P1', 'Plant', 'Malaysia', 'Penang', 5, 100, 1)")
    conn.execute("INSERT INTO supplier VALUES (1, 'A', 'Company A', 'Germany', 'Ulm', 48, 10)")
    conn.executemany("INSERT INTO port VALUES (?, ?, ?, 0, 0)", [
        ("H", "Hamburg", "Germany"), ("W", "Wilhelmshaven", "Germany"),
        ("P", "Penang", "Malaysia"), ("S", "Singapore", "Singapore")])
    conn.executemany(
        "INSERT INTO shipment VALUES (?, 1, 1, 'Switchgear', 'Switchgear', 'ocean', ?, ?, 'CIF',"
        " 85000, 9000, 1, '2026-01-01', '2026-12-01')",
        [("123456", "H", "P"), ("123457", "H", "S"), ("123458", "W", "S")])
    conn.commit()
    conn.close()
    return db_path


@pytest.fixture(scope="session")
def demo_settings(tmp_path_factory):
    """The full demo database, built once. Treat it as read-only."""
    path = tmp_path_factory.mktemp("demo") / "demo.db"
    settings = Settings(db_path=path, _env_file=None, anthropic_api_key=None)
    ensure_database(str(path))
    seed(settings, now=NOW)
    return settings
