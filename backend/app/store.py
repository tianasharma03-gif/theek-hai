"""SQLite storage: one JSON document per row."""
from __future__ import annotations
import json
import sqlite3
import threading
from pathlib import Path
from pydantic import BaseModel


class Store:
    def __init__(self, path: str | Path = ":memory:"):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS docs (kind TEXT, id TEXT, seq INTEGER, body TEXT, "
                "PRIMARY KEY (kind, id))")
            self._db.commit()

    def put(self, kind: str, id: str, doc: BaseModel | dict) -> None:
        body = doc.model_dump_json() if isinstance(doc, BaseModel) else json.dumps(doc)
        with self._lock:
            self._db.execute(
                "INSERT INTO docs (kind, id, seq, body) VALUES (?, ?, "
                "(SELECT COALESCE(MAX(seq), 0) + 1 FROM docs), ?) "
                "ON CONFLICT(kind, id) DO UPDATE SET body = excluded.body", (kind, id, body))
            self._db.commit()

    def get(self, kind: str, id: str, cls=None):
        with self._lock:
            row = self._db.execute("SELECT body FROM docs WHERE kind=? AND id=?", (kind, id)).fetchone()
        return None if row is None else self._load(row[0], cls)

    def all(self, kind: str, cls=None) -> list:
        """Oldest first."""
        with self._lock:
            rows = self._db.execute("SELECT body FROM docs WHERE kind=? ORDER BY seq", (kind,)).fetchall()
        return [self._load(r[0], cls) for r in rows]

    def delete(self, kind: str, id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM docs WHERE kind=? AND id=?", (kind, id))
            self._db.commit()

    def clear(self) -> None:
        with self._lock:
            self._db.execute("DELETE FROM docs")
            self._db.commit()

    @staticmethod
    def _load(body: str, cls):
        return cls.model_validate_json(body) if cls else json.loads(body)
