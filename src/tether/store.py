"""Local SQLite store for reports, findings, overrides and active intents."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS active_intent (
    branch TEXT PRIMARY KEY,
    intent_id TEXT NOT NULL,
    set_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
    commit_sha TEXT PRIMARY KEY,
    intent_id TEXT,
    scope_score REAL NOT NULL,
    files_changed INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    commit_sha TEXT NOT NULL,
    intent_id TEXT,
    kind TEXT NOT NULL,
    severity TEXT NOT NULL,
    path TEXT,
    message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    rule TEXT
);
CREATE TABLE IF NOT EXISTS overrides (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    commits TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Finding:
    kind: str
    severity: str  # "low" | "medium" | "high"
    message: str
    path: str | None = None
    rule: str | None = None  # e.g. the pattern id for a pattern_violation


@dataclass(frozen=True)
class FindingRow:
    id: int
    commit_sha: str
    intent_id: str | None
    kind: str
    severity: str
    path: str | None
    message: str
    rule: str | None = None


class Store:
    def __init__(self, path: Path) -> None:
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        # Databases created before findings had a `rule` column.
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(findings)")}
        if "rule" not in columns:
            self.conn.execute("ALTER TABLE findings ADD COLUMN rule TEXT")
            self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc: object) -> None:
        self.conn.commit()
        self.close()

    # active intent -------------------------------------------------------
    def set_active(self, branch: str, intent_id: str) -> None:
        self.conn.execute(
            "INSERT INTO active_intent(branch, intent_id, set_at) VALUES (?, ?, ?) "
            "ON CONFLICT(branch) DO UPDATE SET intent_id=excluded.intent_id, set_at=excluded.set_at",
            (branch, intent_id, now()),
        )
        self.conn.commit()

    def get_active(self, branch: str) -> str | None:
        row = self.conn.execute(
            "SELECT intent_id FROM active_intent WHERE branch=?", (branch,)
        ).fetchone()
        return row[0] if row else None

    # reports -------------------------------------------------------------
    def save_report(
        self,
        commit_sha: str,
        intent_id: str | None,
        scope_score: float,
        files_changed: int,
        findings: list[Finding],
    ) -> None:
        self.conn.execute("DELETE FROM findings WHERE commit_sha=?", (commit_sha,))
        self.conn.execute(
            "INSERT OR REPLACE INTO reports(commit_sha, intent_id, scope_score, files_changed, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (commit_sha, intent_id, scope_score, files_changed, now()),
        )
        self.conn.executemany(
            "INSERT INTO findings(commit_sha, intent_id, kind, severity, path, message, rule, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (commit_sha, intent_id, f.kind, f.severity, f.path, f.message, f.rule, now())
                for f in findings
            ],
        )
        self.conn.commit()

    def report_score(self, commit_sha: str) -> float | None:
        row = self.conn.execute(
            "SELECT scope_score FROM reports WHERE commit_sha=?", (commit_sha,)
        ).fetchone()
        return float(row[0]) if row else None

    def findings_for(self, commit_sha: str) -> list[FindingRow]:
        return self._findings("WHERE commit_sha=? AND status='open'", (commit_sha,))

    def open_findings(self) -> list[FindingRow]:
        return self._findings("WHERE status='open'", ())

    def _findings(self, where: str, params: tuple[object, ...]) -> list[FindingRow]:
        rows = self.conn.execute(
            "SELECT id, commit_sha, intent_id, kind, severity, path, message, rule FROM findings "
            f"{where} ORDER BY id",
            params,
        ).fetchall()
        return [FindingRow(*row) for row in rows]

    def resolve_finding(self, finding_id: int) -> bool:
        cur = self.conn.execute(
            "UPDATE findings SET status='resolved' WHERE id=? AND status='open'", (finding_id,)
        )
        self.conn.commit()
        return cur.rowcount > 0

    # overrides -----------------------------------------------------------
    def record_override(self, commits: list[str], reason: str, created_by: str) -> None:
        self.conn.execute(
            "INSERT INTO overrides(commits, reason, created_by, created_at) VALUES (?, ?, ?, ?)",
            (",".join(commits), reason, created_by, now()),
        )
        self.conn.commit()

    def overrides(self) -> list[tuple[str, str, str, str]]:
        return self.conn.execute(
            "SELECT commits, reason, created_by, created_at FROM overrides ORDER BY id"
        ).fetchall()
