"""Per-customer mapping memory: approvals are reused on the next import, rejections are never repeated."""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

from .retrieve import normalize_header

DEFAULT_DB = Path.home() / ".onboardiq" / "memory.db"


class MappingMemory:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else DEFAULT_DB
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)  # API worker threads share it
        self._lock = threading.Lock()
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS decisions (
                customer TEXT, schema TEXT, header TEXT, target TEXT, approved INTEGER, ts REAL,
                PRIMARY KEY (customer, schema, header, target))"""
        )

    def record(self, customer: str, schema: str, source_header: str, target: str, approved: bool) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO decisions VALUES (?,?,?,?,?,?)",
                (customer, schema, normalize_header(source_header), target, int(approved), time.time()),
            )
            self.conn.commit()

    def lookup(self, customer: str, schema: str, source_header: str) -> tuple[str | None, set[str]]:
        """Return (approved_target, rejected_targets) for this customer's header."""
        with self._lock:
            rows = self.conn.execute(
                "SELECT target, approved FROM decisions WHERE customer=? AND schema=? AND header=? ORDER BY ts DESC",
                (customer, schema, normalize_header(source_header)),
            ).fetchall()
        approved = next((t for t, a in rows if a), None)
        rejected = {t for t, a in rows if not a}
        return approved, rejected

    def forget(self, customer: str) -> int:
        with self._lock:
            cur = self.conn.execute("DELETE FROM decisions WHERE customer=?", (customer,))
            self.conn.commit()
        return cur.rowcount
