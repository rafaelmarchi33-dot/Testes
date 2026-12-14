"""Configuração local e fila persistente (outbox) para operar sem internet.

Eventos e telemetria ficam em SQLite enquanto a nuvem está inacessível e são reenviados
em ordem quando a conexão volta. A nuvem confirma cada mensagem (``ack``) pelo ``seq``.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path


def default_dir() -> Path:
    env = os.environ.get("M2M_GATEWAY_DIR")
    if env:
        return Path(env)
    return Path("/var/lib/m2m-gateway") if os.geteuid() == 0 else Path.home() / ".m2m-gateway"


class LocalConfig:
    """config.json com permissão 600 (contém o token individual do gateway)."""

    def __init__(self, directory: Path | None = None):
        self.dir = directory or default_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self.path = self.dir / "config.json"
        self.data: dict = json.loads(self.path.read_text()) if self.path.exists() else {}

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(self.data, fh, indent=2)
        os.replace(tmp, self.path)

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        self.save()


class Outbox:
    def __init__(self, path: Path, max_rows: int = 200_000):
        self.path = path
        self.max_rows = max_rows
        self._lock = threading.Lock()
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS outbox (seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, payload TEXT, created REAL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")

    def put(self, kind: str, payload: dict) -> int:
        with self._lock:
            cur = self.db.execute("INSERT INTO outbox (kind, payload, created) VALUES (?, ?, ?)",
                                  (kind, json.dumps(payload), time.time()))
            seq = cur.lastrowid
            n = self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
            if n > self.max_rows:
                # descarta telemetria mais antiga primeiro; eventos são preservados
                self.db.execute("DELETE FROM outbox WHERE seq IN (SELECT seq FROM outbox WHERE kind='telemetry' ORDER BY seq LIMIT ?)",
                                (n - self.max_rows,))
            return seq

    def pending(self, after: int = 0, limit: int = 500) -> list[tuple[int, str, dict]]:
        with self._lock:
            rows = self.db.execute("SELECT seq, kind, payload FROM outbox WHERE seq > ? ORDER BY seq LIMIT ?", (after, limit)).fetchall()
        return [(s, k, json.loads(p)) for s, k, p in rows]

    def ack(self, seq: int):
        with self._lock:
            self.db.execute("DELETE FROM outbox WHERE seq <= ?", (seq,))

    def last_seq(self) -> int:
        """Maior sequência já emitida (mesmo que já confirmada)."""
        with self._lock:
            row = self.db.execute("SELECT seq FROM sqlite_sequence WHERE name='outbox'").fetchone()
        return int(row[0]) if row else 0

    def count(self) -> int:
        with self._lock:
            return self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

    def close(self):
        self.db.close()
