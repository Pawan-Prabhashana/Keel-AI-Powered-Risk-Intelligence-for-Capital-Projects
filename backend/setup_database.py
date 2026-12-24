"""Build the local SQLite database from schema + sample data.

Run once before starting the app:  python setup_database.py

Add --demo to also load the agent-memory demo history (monitor runs, findings,
reasoning traces, human feedback, correlation groups):

    python setup_database.py --demo

Add --migrate to bring an EXISTING database up to the current schema without
rebuilding it (adds any missing columns, leaves data alone):

    python setup_database.py --migrate
"""

import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("DB_PATH", os.path.join(HERE, "keel.db"))
SCHEMA = os.path.join(HERE, "sql", "schema_sqlite.sql")
# The original SQL Server sample data is plain INSERT statements -> reused as-is.
SEED = os.path.join(HERE, "sql", "create_data.sql")

# Phase 1 agent-memory tables. A fresh build must contain all of them.
AGENT_MEMORY_TABLES = [
    "monitor_run",
    "finding_history",
    "reasoning_trace",
    "human_feedback",
    "correlation_group",
    "correlation_member",
]

# Columns added after the first schema release. Kept in sync with
# schema_sqlite.sql so `--migrate` can bring an existing database forward.
# (table, column, "column DDL")
ADDITIVE_COLUMNS = [
    ("finding_history", "schedule_variance_days", "schedule_variance_days INTEGER"),
    ("finding_history", "escalation_reason", "escalation_reason TEXT"),
    ("finding_history", "escalation_rationale", "escalation_rationale TEXT"),
    ("finding_history", "escalation_priority", "escalation_priority INTEGER DEFAULT 0"),
    ("reasoning_trace", "origin", "origin TEXT NOT NULL DEFAULT 'system'"),
    ("finding_history", "correlation_boost", "correlation_boost INTEGER NOT NULL DEFAULT 0"),
    ("correlation_group", "monitor_run_id", "monitor_run_id INTEGER"),
]


def create_schema(conn: sqlite3.Connection):
    """Applies schema_sqlite.sql (all tables, including agent memory)."""
    with open(SCHEMA, "r", encoding="utf-8") as f:
        conn.executescript(f.read())


def load_sample_data(conn: sqlite3.Connection):
    """Applies the equipment / schedule sample data."""
    with open(SEED, "r", encoding="utf-8") as f:
        conn.executescript(f.read())


def apply_migrations(conn: sqlite3.Connection):
    """Adds columns that were introduced after a database was first built.

    A fresh build already has them from schema_sqlite.sql; this is the path
    for existing keel.db files. Additive only - it never drops or rewrites.

    Returns:
        list: The migrations that were actually applied.
    """
    applied = []
    for table, column, ddl in ADDITIVE_COLUMNS:
        present = {
            r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if not present:
            print(f"  skipping {table}.{column}: table does not exist yet")
            continue
        if column in present:
            continue

        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")
        applied.append(f"{table}.{column}")
        print(f"  added {table}.{column}")

    conn.commit()
    return applied


def migrate(db_path: str = None):
    """Runs apply_migrations against an existing database."""
    db_path = db_path or DB_PATH
    if not os.path.exists(db_path):
        raise SystemExit(f"No database at {db_path}. Run setup_database.py first.")

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        print(f"Migrating {db_path}")
        applied = apply_migrations(conn)
        print(f"Migration complete: {len(applied)} column(s) added.")
        return applied
    finally:
        conn.close()


def verify_agent_memory_tables(conn: sqlite3.Connection):
    """Raises if any Phase 1 agent-memory table is missing."""
    present = {
        r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    missing = [t for t in AGENT_MEMORY_TABLES if t not in present]
    if missing:
        raise RuntimeError(f"Schema build is missing agent-memory tables: {missing}")
    return AGENT_MEMORY_TABLES


def print_summary(conn: sqlite3.Connection):
    """Prints every table with its row count."""
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()]
    print(f"\n{len(tables)} tables:")
    for t in tables:
        n = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        marker = "  <- agent memory" if t in AGENT_MEMORY_TABLES else ""
        print(f"  {t:<35} {n} rows{marker}")


def build(db_path: str = None, with_demo: bool = False):
    """Rebuilds the database from scratch.

    Args:
        db_path: Target SQLite file. Defaults to DB_PATH / keel.db.
        with_demo: Also load the agent-memory demo history.
    """
    db_path = db_path or DB_PATH

    if os.path.exists(db_path):
        os.remove(db_path)
        print(f"Removed existing {db_path}")

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")

    create_schema(conn)
    print("Schema created.")

    # A fresh build already has every column; anything applied here means
    # schema_sqlite.sql and ADDITIVE_COLUMNS have drifted apart.
    drifted = apply_migrations(conn)
    if drifted:
        print(f"WARNING: schema_sqlite.sql was missing {drifted}")

    load_sample_data(conn)
    print("Sample data loaded.")

    conn.commit()

    verify_agent_memory_tables(conn)
    print(f"Agent-memory tables verified: {', '.join(AGENT_MEMORY_TABLES)}")

    if with_demo:
        # Imported lazily so a plain build never depends on the seed module.
        from seed_demo import seed_demo_history

        counts = seed_demo_history(db_path=db_path, conn=conn)
        conn.commit()
        print("Demo agent history seeded: " + ", ".join(
            f"{k}={v}" for k, v in counts.items()
        ))

    print_summary(conn)

    conn.close()
    print(f"\nDatabase ready at: {db_path}")
    return db_path


if __name__ == "__main__":
    if "--migrate" in sys.argv:
        migrate()
    else:
        build(with_demo="--demo" in sys.argv)
