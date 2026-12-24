"""Regression test for the SQL Server -> SQLite dialect bug class.

The database is SQLite (see sql/schema_sqlite.sql), but several call sites
were written against SQL Server syntax and connected via pyodbc. pyodbc.py is
a shim that already routes connect() to SQLite (utils/db.py) so *that* part
is harmless - the actual bug is any literal "SELECT TOP n" in application
code, which SQLite rejects outright ("near '1': syntax error"). This walks
every .py file actually imported/executed by the app (skipping the legacy
SQL Server .sql reference files under sql/, which are never executed) and
fails if that pattern reappears anywhere.

    pytest tests/test_sql_dialect.py -v
"""

import os
import re

import pytest

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Directories that hold no application code (venv, caches, the tests
# themselves - which are free to *describe* the historical bug in docstrings).
SKIP_DIRS = {".git", "venv", "__pycache__", ".pytest_cache", "reports", "tests"}

SELECT_TOP_RE = re.compile(r"select\s+top\b", re.IGNORECASE)


def _python_files():
    for root, dirs, files in os.walk(BACKEND_DIR):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if name.endswith(".py"):
                yield os.path.join(root, name)


PYTHON_FILES = list(_python_files())


def test_found_python_files_to_check():
    """Sanity check the walk itself is finding real application files."""
    relative = {os.path.relpath(p, BACKEND_DIR) for p in PYTHON_FILES}
    assert "managers/chatbot_manager.py" in relative
    assert "plugins/logging_plugin.py" in relative


@pytest.mark.parametrize("path", PYTHON_FILES, ids=lambda p: os.path.relpath(p, BACKEND_DIR))
def test_no_select_top_in_application_code(path):
    """No .py file may hand SQLite a SQL Server "SELECT TOP n" query.

    Comments referencing the historical bug (for context) are fine; only a
    live SQL string matters here, so lines that are plain '#'-comments are
    excluded rather than banning the phrase from the codebase entirely.
    """
    with open(path, encoding="utf-8") as f:
        for line_no, line in enumerate(f, start=1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            assert not SELECT_TOP_RE.search(line), (
                f"{os.path.relpath(path, BACKEND_DIR)}:{line_no} uses SQL Server "
                f"'SELECT TOP' syntax against SQLite: {stripped!r}"
            )


def test_pyodbc_connect_resolves_to_sqlite():
    """pyodbc.connect() must stay routed to the real SQLite factory.

    This is the shim that makes every existing `pyodbc.connect(...)` call
    site safe; if it ever imported the real pyodbc driver instead, every one
    of those call sites would break against this project's SQLite database.
    """
    import sqlite3

    import pyodbc as shimmed_pyodbc

    conn = shimmed_pyodbc.connect(":memory:")
    try:
        assert isinstance(conn, sqlite3.Connection)
        # GETDATE()/NEWID() are the SQL-Server-isms the rest of the app still
        # relies on; the shim only pays off if these are actually usable.
        conn.execute("SELECT GETDATE(), NEWID()").fetchone()
    finally:
        conn.close()
