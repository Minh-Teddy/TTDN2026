from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from collections.abc import Iterator
from pathlib import Path


class Store:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
            """)

    @staticmethod
    def _dict(row: sqlite3.Row | None) -> dict | None:
        return dict(row) if row else None

    def get_user(self, user_id: int) -> dict | None:
        with self.connect() as db:
            return self._dict(db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())

    def get_user_by_email(self, email: str) -> dict | None:
        with self.connect() as db:
            return self._dict(db.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone())

    def create_user(self, email: str, name: str, password_hash: str) -> dict:
        with self.connect() as db:
            cursor = db.execute(
                "INSERT INTO users(email, name, password_hash) VALUES (?, ?, ?)",
                (email.strip().lower(), name, password_hash),
            )
            row = db.execute("SELECT * FROM users WHERE id = ?", (cursor.lastrowid,)).fetchone()
            return dict(row)

    def list_documents(self, user_id: int) -> list[dict]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT id, title, content, created_at FROM documents WHERE user_id = ? ORDER BY id DESC",
                (user_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def create_document(self, user_id: int, title: str, content: str) -> dict:
        with self.connect() as db:
            cursor = db.execute(
                "INSERT INTO documents(user_id, title, content) VALUES (?, ?, ?)",
                (user_id, title, content),
            )
            row = db.execute(
                "SELECT id, title, content, created_at FROM documents WHERE id = ?",
                (cursor.lastrowid,),
            ).fetchone()
            return dict(row)

    def delete_document(self, document_id: int, user_id: int) -> bool:
        with self.connect() as db:
            cursor = db.execute("DELETE FROM documents WHERE id = ? AND user_id = ?", (document_id, user_id))
            return cursor.rowcount > 0
