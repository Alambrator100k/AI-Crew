"""The ledger: every assignment, every model call, every review verdict.

SQLite in the user's data directory so the record survives restarts and can be
shown as evidence that the system really ran.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    role TEXT NOT NULL,
    task TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    ok INTEGER NOT NULL,
    error TEXT,
    latency_ms INTEGER,
    prompt_tokens INTEGER,
    completion_tokens INTEGER,
    output TEXT
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    run_id INTEGER NOT NULL,
    reviewer_provider TEXT NOT NULL,
    reviewer_model TEXT NOT NULL,
    verdict TEXT NOT NULL,
    score REAL,
    notes TEXT,
    FOREIGN KEY (run_id) REFERENCES runs (id)
);
"""


def default_path() -> Path:
    base = os.environ.get("AI_CREW_HOME")
    root = Path(base) if base else Path.home() / ".local" / "share" / "ai-crew"
    root.mkdir(parents=True, exist_ok=True)
    return root / "ledger.db"


class Ledger:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def record_run(self, role: str, task: str, provider: str, model: str, ok: bool,
                   error: str = "", latency_ms: int = 0, prompt_tokens: int = 0,
                   completion_tokens: int = 0, output: str = "") -> int:
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO runs (ts, role, task, provider, model, ok, error, latency_ms,"
                " prompt_tokens, completion_tokens, output) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    role,
                    task,
                    provider,
                    model,
                    1 if ok else 0,
                    error,
                    latency_ms,
                    prompt_tokens,
                    completion_tokens,
                    output,
                ),
            )
            return int(cur.lastrowid)

    def record_review(self, run_id: int, provider: str, model: str, verdict: str,
                      score: float | None, notes: str) -> int:
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO reviews (ts, run_id, reviewer_provider, reviewer_model, verdict, score, notes)"
                " VALUES (?,?,?,?,?,?,?)",
                (time.strftime("%Y-%m-%dT%H:%M:%S%z"), run_id, provider, model, verdict, score, notes),
            )
            return int(cur.lastrowid)

    def get_run(self, run_id: int) -> sqlite3.Row | None:
        with self._conn() as conn:
            cur = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,))
            return cur.fetchone()

    def reviews_for(self, run_id: int) -> list[sqlite3.Row]:
        with self._conn() as conn:
            cur = conn.execute("SELECT * FROM reviews WHERE run_id = ? ORDER BY id", (run_id,))
            return list(cur.fetchall())

    def stats(self) -> dict:
        with self._conn() as conn:
            runs = conn.execute("SELECT COUNT(*) c, SUM(ok) ok FROM runs").fetchone()
            per_model = conn.execute(
                "SELECT provider, model, COUNT(*) calls, SUM(ok) ok,"
                " AVG(latency_ms) avg_ms, SUM(prompt_tokens+completion_tokens) tokens"
                " FROM runs GROUP BY provider, model ORDER BY calls DESC"
            ).fetchall()
            verdicts = conn.execute(
                "SELECT verdict, COUNT(*) c FROM reviews GROUP BY verdict ORDER BY c DESC"
            ).fetchall()
        return {
            "runs": runs["c"] if runs else 0,
            "ok": runs["ok"] or 0 if runs else 0,
            "per_model": [dict(row) for row in per_model],
            "verdicts": [dict(row) for row in verdicts],
        }

    def export(self, path: str | Path) -> str:
        rows = []
        with self._conn() as conn:
            for row in conn.execute("SELECT * FROM runs ORDER BY id"):
                item = dict(row)
                reviews = [dict(r) for r in conn.execute("SELECT * FROM reviews WHERE run_id = ?", (row["id"],))]
                item["reviews"] = reviews
                rows.append(item)
        Path(path).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(path)