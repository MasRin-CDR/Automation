from __future__ import annotations

import logging
import sqlite3
import threading
from pathlib import Path
from typing import Iterable

from app.core.entities import ScrapedRecord
from app.utils.hash_utils import content_hash, normalize_text_content
from app.utils.time_utils import local_timestamp


class DatabaseManager:
    def __init__(self, database_path: Path, logger: logging.Logger) -> None:
        self.database_path = database_path
        self.logger = logger
        self._lock = threading.RLock()
        self._connection: sqlite3.Connection | None = None

    def initialize(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            connection = self._connect()
            connection.execute("PRAGMA journal_mode=WAL;")
            connection.execute("PRAGMA synchronous=NORMAL;")
            connection.execute("PRAGMA busy_timeout=5000;")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS scraped_data (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    text_content TEXT NOT NULL,
                    text_hash TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL
                );
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_scraped_data_created_at ON scraped_data(created_at);"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_scraped_data_source ON scraped_data(source);"
            )
            connection.commit()
        self.logger.info("Database ready at %s", self.database_path)

    def insert_text(self, source: str, text: str) -> tuple[ScrapedRecord | None, bool]:
        clean_text = normalize_text_content(text)
        if not clean_text:
            return None, False

        text_hash = content_hash(clean_text)
        created_at = local_timestamp()

        with self._lock:
            connection = self._connect()
            try:
                cursor = connection.execute(
                    """
                    INSERT INTO scraped_data (source, text_content, text_hash, created_at)
                    VALUES (?, ?, ?, ?);
                    """,
                    (source, clean_text, text_hash, created_at),
                )
                connection.commit()
                record = ScrapedRecord(
                    id=int(cursor.lastrowid),
                    source=source,
                    text_content=clean_text,
                    text_hash=text_hash,
                    created_at=created_at,
                )
                return record, True
            except sqlite3.IntegrityError:
                connection.rollback()
                return self.get_by_hash(text_hash), False
            except Exception:
                connection.rollback()
                self.logger.exception("Failed to insert scraped text")
                raise

    def fetch_all(self, limit: int | None = None, newest_first: bool = True) -> list[ScrapedRecord]:
        order = "DESC" if newest_first else "ASC"
        query = f"""
            SELECT id, source, text_content, text_hash, created_at
            FROM scraped_data
            ORDER BY id {order}
        """
        params: Iterable[int] = ()
        if limit is not None:
            query += " LIMIT ?"
            params = (limit,)

        with self._lock:
            rows = self._connect().execute(query, tuple(params)).fetchall()
        return [self._row_to_record(row) for row in rows]

    def get_by_id(self, record_id: int) -> ScrapedRecord | None:
        with self._lock:
            row = self._connect().execute(
                """
                SELECT id, source, text_content, text_hash, created_at
                FROM scraped_data
                WHERE id = ?;
                """,
                (record_id,),
            ).fetchone()
        return self._row_to_record(row) if row else None

    def get_by_hash(self, text_hash: str) -> ScrapedRecord | None:
        with self._lock:
            row = self._connect().execute(
                """
                SELECT id, source, text_content, text_hash, created_at
                FROM scraped_data
                WHERE text_hash = ?;
                """,
                (text_hash,),
            ).fetchone()
        return self._row_to_record(row) if row else None

    def count(self) -> int:
        with self._lock:
            row = self._connect().execute("SELECT COUNT(*) AS total FROM scraped_data;").fetchone()
        return int(row["total"]) if row else 0

    def clear_all(self) -> int:
        with self._lock:
            connection = self._connect()
            try:
                row = connection.execute("SELECT COUNT(*) AS total FROM scraped_data;").fetchone()
                deleted_count = int(row["total"]) if row else 0
                connection.execute("DELETE FROM scraped_data;")
                connection.execute("DELETE FROM sqlite_sequence WHERE name = ?;", ("scraped_data",))
                connection.commit()
                self.logger.info("Cleared %s scraped_data records", deleted_count)
                return deleted_count
            except Exception:
                connection.rollback()
                self.logger.exception("Failed to clear scraped_data")
                raise

    def close(self) -> None:
        with self._lock:
            if self._connection is not None:
                self._connection.close()
                self._connection = None

    def _connect(self) -> sqlite3.Connection:
        if self._connection is None:
            self._connection = sqlite3.connect(
                self.database_path,
                check_same_thread=False,
                timeout=5.0,
            )
            self._connection.row_factory = sqlite3.Row
        return self._connection

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> ScrapedRecord:
        return ScrapedRecord(
            id=int(row["id"]),
            source=str(row["source"]),
            text_content=str(row["text_content"]),
            text_hash=str(row["text_hash"]),
            created_at=str(row["created_at"]),
        )
