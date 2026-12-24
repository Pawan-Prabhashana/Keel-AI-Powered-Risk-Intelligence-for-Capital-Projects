"""Shared plumbing for the Keel repositories.

Every repository talks to SQLite through `utils.db.connect()` with plain
parameterised SQL - no ORM. A repository can either own its connections
(opened and closed per call) or borrow one supplied by the caller, which is
what the seed script and the tests do so everything lands in one transaction
scope / one temp file.
"""

import sqlite3
from contextlib import contextmanager
from typing import Any, Dict, List, Optional, Sequence

from utils import db as _db


def row_to_dict(row) -> Optional[Dict[str, Any]]:
    """Converts a sqlite3.Row to a plain dict (None stays None)."""
    return dict(row) if row is not None else None


def rows_to_dicts(rows: Sequence) -> List[Dict[str, Any]]:
    """Converts a list of sqlite3.Row to a list of plain dicts."""
    return [dict(r) for r in rows]


class BaseRepo:
    """Base class holding the connection strategy for a repository.

    Args:
        connection_string: Path to the SQLite file. Defaults to the app db.
        conn: An already-open connection to borrow. When given, the repository
            never opens or closes connections itself. A borrowed connection
            gets `row_factory` set to sqlite3.Row if it has none, so rows can
            be returned as dicts.
    """

    def __init__(self, connection_string: str = None, conn=None):
        self.connection_string = connection_string
        self._conn = conn
        if conn is not None and conn.row_factory is None:
            conn.row_factory = sqlite3.Row

    @contextmanager
    def _cursor(self, commit: bool = False):
        """Yields a cursor, committing on success when `commit` is set."""
        conn = self._conn if self._conn is not None else _db.connect(self.connection_string)
        cursor = conn.cursor()
        try:
            yield cursor
            if commit:
                conn.commit()
        finally:
            try:
                cursor.close()
            finally:
                if self._conn is None:
                    conn.close()

    def _insert(self, sql: str, params: Sequence) -> int:
        """Runs an INSERT and returns the new row id."""
        with self._cursor(commit=True) as cursor:
            cursor.execute(sql, params)
            return cursor.lastrowid

    def _execute(self, sql: str, params: Sequence = ()) -> int:
        """Runs a write statement and returns the affected row count."""
        with self._cursor(commit=True) as cursor:
            cursor.execute(sql, params)
            return cursor.rowcount

    def _fetch_one(self, sql: str, params: Sequence = ()) -> Optional[Dict[str, Any]]:
        """Runs a SELECT and returns the first row as a dict, or None."""
        with self._cursor() as cursor:
            cursor.execute(sql, params)
            return row_to_dict(cursor.fetchone())

    def _fetch_all(self, sql: str, params: Sequence = ()) -> List[Dict[str, Any]]:
        """Runs a SELECT and returns every row as a list of dicts."""
        with self._cursor() as cursor:
            cursor.execute(sql, params)
            return rows_to_dicts(cursor.fetchall())

    def _fetch_scalar(self, sql: str, params: Sequence = ()):
        """Runs a SELECT and returns the first column of the first row."""
        with self._cursor() as cursor:
            cursor.execute(sql, params)
            row = cursor.fetchone()
            return row[0] if row is not None else None
