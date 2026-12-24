"""SQLite connections and schema bootstrap."""

import logging
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parent.parent
SCHEMA_PATH = BACKEND_DIR / "sql" / "schema.sql"
DEFAULT_DB = BACKEND_DIR / "data" / "keel.db"

# Stored in PRAGMA user_version.
SCHEMA_VERSION = 2


def utc_now() -> str:
    """The current UTC time in the format every timestamp column uses."""
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")


def connect(path: str = None) -> sqlite3.Connection:
    """Opens a connection with row access by name and foreign keys on."""
    conn = sqlite3.connect(
        str(path or os.getenv("DB_PATH") or DEFAULT_DB), timeout=15, check_same_thread=False
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()


def ensure_database(path: str = None) -> bool:
    """Creates the database if needed. Returns True when it is brand new.

    A file written by an older schema is renamed, never deleted, and a fresh
    database takes its place.
    """
    target = Path(path or os.getenv("DB_PATH") or DEFAULT_DB)
    target.parent.mkdir(parents=True, exist_ok=True)

    if target.exists() and target.stat().st_size > 0:
        conn = connect(str(target))
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        conn.close()
        if version == SCHEMA_VERSION:
            return False
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = target.with_name(f"{target.stem}.v{version}-{stamp}.bak")
        target.rename(backup)
        logger.warning("Database had schema v%s; kept it as %s", version, backup)

    conn = connect(str(target))
    try:
        # WAL lets the API keep reading while a monitoring pass writes.
        conn.execute("PRAGMA journal_mode = WAL")
        create_schema(conn)
    finally:
        conn.close()
    return True
