from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS signing_sessions (
    session_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    signer_name TEXT NOT NULL,
    signer_contact TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    original_path TEXT NOT NULL,
    original_sha256 TEXT NOT NULL,
    signed_path TEXT,
    signed_sha256 TEXT,
    otp_hmac TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL,
    created_at_utc TEXT NOT NULL,
    expires_at_utc TEXT NOT NULL,
    signed_at_utc TEXT,
    signer_ip TEXT,
    explicit_consent INTEGER NOT NULL DEFAULT 0,
    personal_data_consent INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_signing_sessions_document_id
    ON signing_sessions(document_id);

CREATE INDEX IF NOT EXISTS idx_signing_sessions_status
    ON signing_sessions(status);
"""


class SigningDatabase:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    def _connect(self, *, autocommit: bool = False) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=10.0,
            isolation_level=None if autocommit else "",
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.executescript(_SCHEMA_SQL)
            conn.commit()

    def create_session(
        self,
        *,
        session_id: str,
        document_id: str,
        provider: str,
        signer_name: str,
        signer_contact: str,
        original_filename: str,
        original_path: str,
        original_sha256: str,
        otp_hmac: str,
        max_attempts: int,
        created_at_utc: str,
        expires_at_utc: str,
        signer_ip: str | None,
    ) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO signing_sessions (
                    session_id,
                    document_id,
                    provider,
                    signer_name,
                    signer_contact,
                    original_filename,
                    original_path,
                    original_sha256,
                    otp_hmac,
                    status,
                    attempts,
                    max_attempts,
                    created_at_utc,
                    expires_at_utc,
                    signer_ip
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    document_id,
                    provider,
                    signer_name,
                    signer_contact,
                    original_filename,
                    original_path,
                    original_sha256,
                    otp_hmac,
                    max_attempts,
                    created_at_utc,
                    expires_at_utc,
                    signer_ip,
                ),
            )
            conn.commit()

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM signing_sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    @contextmanager
    def immediate_transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect(autocommit=True)
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                if conn.in_transaction:
                    conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        finally:
            conn.close()
