"""Stockage SQLite (un seul fichier dans /data, facile à sauvegarder).

Les migrations sont appliquées automatiquement au démarrage : une mise à jour
de Nelly peut donc ajouter des tables sans perdre les données existantes.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

MIGRATIONS: list[str] = [
    # 1 — schéma initial
    """
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

    CREATE TABLE users (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'member',
        aliases TEXT NOT NULL DEFAULT '[]',
        ntfy_topic TEXT,
        presence_source TEXT,
        notes TEXT NOT NULL DEFAULT '',
        created_at REAL
    );

    CREATE TABLE hubs (
        id TEXT PRIMARY KEY,
        name TEXT,
        room TEXT,
        token_hash TEXT,
        status TEXT NOT NULL DEFAULT 'pending',
        pairing_code TEXT,
        version TEXT,
        last_seen REAL,
        volume REAL NOT NULL DEFAULT 0.8,
        default_user TEXT,
        created_at REAL
    );

    CREATE TABLE cameras (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        room TEXT,
        host TEXT NOT NULL,
        port INTEGER,
        use_https INTEGER NOT NULL DEFAULT 0,
        username TEXT,
        password TEXT,
        channel INTEGER NOT NULL DEFAULT 0,
        is_entrance INTEGER NOT NULL DEFAULT 0,
        enabled INTEGER NOT NULL DEFAULT 1,
        created_at REAL
    );

    CREATE TABLE automations (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        owner TEXT,
        enabled INTEGER NOT NULL DEFAULT 1,
        definition TEXT NOT NULL,
        created_at REAL,
        last_run REAL,
        run_count INTEGER NOT NULL DEFAULT 0
    );

    CREATE TABLE scripts (
        name TEXT PRIMARY KEY,
        description TEXT,
        steps TEXT NOT NULL,
        owner TEXT,
        created_at REAL
    );

    CREATE TABLE conversations (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        started_at REAL,
        last_at REAL
    );

    CREATE TABLE messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id TEXT NOT NULL,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        meta TEXT,
        created_at REAL
    );
    CREATE INDEX idx_messages_conv ON messages(conversation_id);

    CREATE TABLE memories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        scope TEXT NOT NULL,
        text TEXT NOT NULL,
        created_by TEXT,
        created_at REAL
    );

    CREATE TABLE module_proposals (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        description TEXT,
        manifest TEXT NOT NULL,
        code TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        proposed_by TEXT,
        created_at REAL,
        decided_at REAL
    );

    CREATE TABLE module_state (name TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 1);

    CREATE TABLE event_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        type TEXT NOT NULL,
        data TEXT,
        ts REAL NOT NULL
    );

    CREATE TABLE presence (
        user_id TEXT PRIMARY KEY,
        state TEXT NOT NULL DEFAULT 'unknown',
        room TEXT,
        last_seen REAL,
        since REAL,
        via TEXT
    );

    CREATE TABLE timers (
        id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        due REAL NOT NULL,
        payload TEXT NOT NULL,
        created_at REAL
    );
    """,
]


class Database:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        if self.path != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._migrate()

    # ----------------------------------------------------------- migrations
    def _migrate(self) -> None:
        with self._lock:
            self.conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
            row = self.conn.execute("SELECT version FROM schema_version").fetchone()
            current = row[0] if row else 0
            if row is None:
                self.conn.execute("INSERT INTO schema_version (version) VALUES (0)")
            for index, sql in enumerate(MIGRATIONS[current:], start=current + 1):
                self.conn.execute("BEGIN")
                try:
                    for statement in _split_sql(sql):
                        self.conn.execute(statement)
                    self.conn.execute("UPDATE schema_version SET version = ?", (index,))
                    self.conn.execute("COMMIT")
                except Exception:
                    self.conn.execute("ROLLBACK")
                    raise

    # --------------------------------------------------------------- basics
    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self._lock:
            return self.conn.execute(sql, params)

    def query(self, sql: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple | dict = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(sql, params).fetchone()
            return dict(row) if row else None

    def insert(self, table: str, values: dict[str, Any]) -> int:
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        cur = self.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(values.values()))
        return cur.lastrowid or 0

    def update(self, table: str, key: str, key_value: Any, values: dict[str, Any]) -> None:
        if not values:
            return
        sets = ", ".join(f"{k} = ?" for k in values)
        self.execute(f"UPDATE {table} SET {sets} WHERE {key} = ?", (*values.values(), key_value))

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    # ------------------------------------------------------------ event log
    def log_event(self, type_: str, data: Any) -> None:
        self.execute(
            "INSERT INTO event_log (type, data, ts) VALUES (?, ?, ?)",
            (type_, json.dumps(data, ensure_ascii=False, default=str), time.time()),
        )
        # On garde les 5000 derniers événements.
        self.execute("DELETE FROM event_log WHERE id <= (SELECT MAX(id) - 5000 FROM event_log)")


def _split_sql(script: str) -> list[str]:
    return [s.strip() for s in script.split(";") if s.strip()]
