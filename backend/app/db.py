from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

BASE_DIR = Path(__file__).resolve().parent.parent
_DEFAULT_DATA_DIR = (
    Path("/tmp/relay_data")
    if (os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
    else (BASE_DIR / "data")
)
DATA_DIR = Path(os.environ.get("RELAY_DATA_DIR", str(_DEFAULT_DATA_DIR)))
DB_PATH = Path(os.environ.get("RELAY_DB_PATH", str(DATA_DIR / "relay.db")))
MIGRATION_SQLITE = BASE_DIR / "migrations" / "sqlite" / "001_init.sql"


def ensure_db_dir() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def get_connection() -> sqlite3.Connection:
    ensure_db_dir()
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    ensure_db_dir()
    sql = MIGRATION_SQLITE.read_text(encoding="utf-8")
    with db_session() as conn:
        conn.executescript(sql)
        # Ensure new provenance/snapshot columns exist on pre-existing DBs
        org_cols = {r["name"] for r in conn.execute("PRAGMA table_info(organizations)").fetchall()}
        for col, ddl in [
            ("timezone", "TEXT NOT NULL DEFAULT 'Asia/Kolkata'"),
            ("freshness_threshold_minutes", "INTEGER NOT NULL DEFAULT 60"),
        ]:
            if col not in org_cols:
                conn.execute(f"ALTER TABLE organizations ADD COLUMN {col} {ddl}")
        inv_cols = {r["name"] for r in conn.execute("PRAGMA table_info(inventory)").fetchall()}
        for col, ddl in [
            ("reserved_qty", "REAL NOT NULL DEFAULT 0"),
            ("source", "TEXT NOT NULL DEFAULT 'manual'"),
            ("observation_time", "TEXT"),
            ("sync_time", "TEXT"),
            ("actor_id", "TEXT"),
            ("dataset_version", "TEXT NOT NULL DEFAULT 'v1'"),
        ]:
            if col not in inv_cols:
                conn.execute(f"ALTER TABLE inventory ADD COLUMN {col} {ddl}")
        scn_cols = {r["name"] for r in conn.execute("PRAGMA table_info(scenarios)").fetchall()}
        for col, ddl in [
            ("pinned_snapshot_json", "TEXT"),
            ("pinned_dataset_version", "TEXT"),
        ]:
            if col not in scn_cols:
                conn.execute(f"ALTER TABLE scenarios ADD COLUMN {col} {ddl}")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS business_profiles (
                id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL REFERENCES organizations(id),
                name TEXT NOT NULL,
                business_type TEXT NOT NULL DEFAULT 'unknown',
                sector TEXT NOT NULL DEFAULT '',
                scale TEXT NOT NULL DEFAULT 'small',
                city_region TEXT NOT NULL DEFAULT '',
                typical_items_json TEXT NOT NULL DEFAULT '[]',
                item_traits_json TEXT NOT NULL DEFAULT '{}',
                summary_line TEXT NOT NULL DEFAULT '',
                is_default INTEGER NOT NULL DEFAULT 0,
                is_user_edited INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        case_cols = {r["name"] for r in conn.execute("PRAGMA table_info(cases)").fetchall()}
        if "business_id" not in case_cols:
            conn.execute("ALTER TABLE cases ADD COLUMN business_id TEXT")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS uploaded_file_snapshots (
                id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL REFERENCES organizations(id),
                filename TEXT NOT NULL,
                row_count INTEGER NOT NULL DEFAULT 0,
                detected_columns_json TEXT NOT NULL DEFAULT '{}',
                analysis_json TEXT NOT NULL,
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS custom_dataset_uploads (
                org_id TEXT NOT NULL REFERENCES organizations(id),
                kind TEXT NOT NULL CHECK (kind IN ('sales', 'inventory', 'suppliers')),
                filename TEXT NOT NULL,
                file_hash TEXT NOT NULL,
                headers_json TEXT NOT NULL DEFAULT '[]',
                mapping_json TEXT NOT NULL DEFAULT '{}',
                rows_json TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (org_id, kind)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS custom_dataset_decisions (
                id TEXT PRIMARY KEY,
                org_id TEXT NOT NULL REFERENCES organizations(id),
                recommendation_key TEXT NOT NULL,
                product TEXT NOT NULL,
                location TEXT NOT NULL,
                action_label TEXT NOT NULL,
                qty REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected')),
                actor_id TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (org_id, recommendation_key)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS revoked_tokens (
                token_hash TEXT PRIMARY KEY,
                revoked_at TEXT NOT NULL
            )
            """
        )
