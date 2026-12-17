"""SQLite store migrations."""

import sqlite3
from pathlib import Path

from tether.store import Finding, Store

OLD_FINDINGS = """
CREATE TABLE findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    commit_sha TEXT NOT NULL,
    intent_id TEXT,
    kind TEXT NOT NULL,
    severity TEXT NOT NULL,
    path TEXT,
    message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL
);
INSERT INTO findings(commit_sha, kind, severity, message, created_at)
VALUES ('abc', 'out_of_scope', 'medium', 'old finding', '2026-01-01');
"""


def test_old_database_gains_rule_column(tmp_path: Path) -> None:
    db = tmp_path / "tether.db"
    conn = sqlite3.connect(db)
    conn.executescript(OLD_FINDINGS)
    conn.close()

    store = Store(db)
    old = store.open_findings()
    assert [(f.message, f.rule) for f in old] == [("old finding", None)]

    store.save_report("def", None, 0.0, 1, [Finding("pattern_violation", "high", "m", "a.py", rule="no-print")])
    assert store.findings_for("def")[0].rule == "no-print"
    store.close()
