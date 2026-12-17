"""Pattern registry, ratchet and agent context."""

import json

import pytest

from conftest import Repo, approved_intent
from tether import globs, patterns

REGISTRY = """\
patterns:
  - id: no-print
    status: banned
    regex: '^\\s*print\\('
    paths: ["src/**/*.py"]
    instead: "Use the logger in src/log.py"
    example: src/log.py
    reason: "print() output is lost in production"
  - id: logger
    status: approved
    example: src/log.py
    reason: "Shared structured logger"
"""


def setup_registry(repo: Repo, legacy_prints: int = 2) -> None:
    """Commit a registry, a legacy file with print() calls, and a baseline ratchet."""
    repo.write(".tether/patterns.yaml", REGISTRY)
    repo.write("src/legacy.py", "".join(f"print({i})\n" for i in range(legacy_prints)))
    repo.write("src/log.py", "def log(msg): ...\n")
    repo.git("add", ".")  # the ratchet counts tracked files only
    out = repo.tether("ratchet", "--update")
    assert out.returncode == 0, out.stdout + out.stderr
    repo.git("add", ".")
    repo.git("commit", "-m", "add registry and legacy code", env={"TETHER_OVERRIDE": "setup"})


def push(repo: Repo, **env: str):
    return repo.git("push", "origin", "main", check=False, env=env or None)


# globs --------------------------------------------------------------------

@pytest.mark.parametrize("path,pattern,expected", [
    ("src/a.py", "src/**/*.py", True),
    ("src/x/y/a.py", "src/**/*.py", True),
    ("lib/a.py", "src/**/*.py", False),
    ("src/a.js", "src/**/*.py", False),
    ("src/a.py", "src/*.py", True),
    ("src/x/a.py", "src/*.py", False),
    ("src/webhooks/sender.py", "src/webhooks/", True),
    ("src/webhooks/sender.py", "src/webhooks", True),
    ("src/webhooksx/sender.py", "src/webhooks", False),
    ("README.md", "**/*.md", True),
])
def test_glob_matching(path: str, pattern: str, expected: bool) -> None:
    assert globs.match(path, pattern) is expected


# registry -----------------------------------------------------------------

@pytest.mark.parametrize("text,error", [
    ("patterns:\n  - id: a\n    status: banned\n", "need a 'regex'"),
    ("patterns:\n  - id: a\n    status: maybe\n", "status must be"),
    ("patterns:\n  - id: a\n    status: banned\n    regex: '('\n", "invalid regex"),
    ("patterns:\n  - {id: a, status: approved}\n  - {id: a, status: approved}\n", "duplicate id"),
    ("patterns:\n  - {id: 'bad id', status: approved}\n", "invalid characters"),
])
def test_registry_validation(text: str, error: str) -> None:
    with pytest.raises(patterns.RegistryError, match=error):
        patterns.parse(text)


def test_template_registry_is_empty_and_valid() -> None:
    from tether.config import PATTERNS_STUB
    assert patterns.parse(PATTERNS_STUB).patterns == []


# per-commit findings --------------------------------------------------------

def test_commit_adding_banned_pattern_is_flagged(ready: Repo) -> None:
    setup_registry(ready)
    approved_intent(ready, "int_feat", "src/")
    ready.write("src/feature.py", "def f():\n    print('debug')\n")
    ready.commit("feature with a print")
    out = ready.tether("check")
    assert "[high] pattern_violation: src/feature.py" in out.stdout
    assert "Use the logger" in out.stdout


def test_moving_banned_code_is_not_a_violation(ready: Repo) -> None:
    setup_registry(ready, legacy_prints=1)
    approved_intent(ready, "int_move", "src/")
    (ready.path / "src/legacy.py").unlink()
    ready.write("src/moved.py", "print(0)\n")
    ready.commit("move legacy code")
    out = ready.tether("check")
    assert "pattern_violation" not in out.stdout


def test_patterns_outside_their_paths_are_ignored(ready: Repo) -> None:
    setup_registry(ready)
    approved_intent(ready, "int_script", "scripts/")
    ready.write("scripts/tool.py", "print('fine in scripts')\n")
    ready.commit("script")
    assert "pattern_violation" not in ready.tether("check").stdout


# ratchet ------------------------------------------------------------------

def test_ratchet_baselines_lowers_and_never_raises(ready: Repo) -> None:
    setup_registry(ready, legacy_prints=3)
    ratchet = ready.path / ".tether/ratchet.json"
    assert json.loads(ratchet.read_text())["counts"] == {"no-print": 3}

    ready.write("src/legacy.py", "print(0)\n")  # cleaned up two
    out = ready.tether("ratchet", "--update")
    assert "lowered no-print: 3 -> 1" in out.stdout
    assert json.loads(ratchet.read_text())["counts"] == {"no-print": 1}

    ready.write("src/legacy.py", "print(0)\nprint(1)\nprint(2)\n")  # regressed
    out = ready.tether("ratchet", "--update")
    assert out.returncode == 1
    assert "refused to raise no-print" in out.stdout
    assert json.loads(ratchet.read_text())["counts"] == {"no-print": 1}


def test_push_blocked_when_count_exceeds_ratchet(remote: Repo) -> None:
    setup_registry(remote)
    assert push(remote, TETHER_OVERRIDE="setup").returncode == 0
    approved_intent(remote, "int_more", "src/")
    remote.write("src/legacy.py", "print(0)\nprint(1)\nprint(2)\n")
    remote.commit("one more print")
    out = push(remote)
    assert out.returncode != 0
    assert "adds banned pattern(s): no-print" in out.stderr
    assert "ratchet: 'no-print' count is 3, above the ratchet limit of 2" in out.stderr


def test_push_blocked_when_ratchet_json_is_raised(remote: Repo) -> None:
    setup_registry(remote)
    assert push(remote, TETHER_OVERRIDE="setup").returncode == 0
    remote.write(".tether/ratchet.json", json.dumps({"counts": {"no-print": 10}}))
    remote.git("add", ".")
    remote.git("commit", "-m", "loosen the ratchet")
    out = push(remote)
    assert out.returncode != 0
    assert "raises the limit for 'no-print' from 2 to 10" in out.stderr


def test_push_blocked_when_banned_pattern_is_unbanned(remote: Repo) -> None:
    setup_registry(remote)
    assert push(remote, TETHER_OVERRIDE="setup").returncode == 0
    remote.write(".tether/patterns.yaml", REGISTRY.replace("status: banned", "status: approved"))
    remote.git("add", ".")
    remote.git("commit", "-m", "unban print")
    out = push(remote)
    assert out.returncode != 0
    assert "banned pattern 'no-print' was removed or unbanned" in out.stderr


def test_cleanup_push_is_allowed(remote: Repo) -> None:
    setup_registry(remote)
    assert push(remote, TETHER_OVERRIDE="setup").returncode == 0
    approved_intent(remote, "int_clean", "src/")
    remote.write("src/legacy.py", "print(0)\n")
    assert remote.tether("ratchet", "--update").returncode == 0
    remote.commit("remove a print")
    out = push(remote)
    assert out.returncode == 0, out.stderr


# agent context ----------------------------------------------------------------

def test_context_lists_examples_banned_patterns_and_dont_copy_files(ready: Repo) -> None:
    setup_registry(ready)
    out = ready.tether("context")
    assert out.returncode == 0, out.stderr
    text = (ready.path / ".tether/AGENTS.md").read_text()
    assert "**logger**: follow `src/log.py`" in text
    assert "**no-print**: Use the logger in src/log.py" in text
    assert "`src/legacy.py` (no-print)" in text
    assert "src/log.py` (" not in text  # the clean example isn't marked don't-copy


def test_patterns_list_and_scan(ready: Repo) -> None:
    setup_registry(ready)
    listing = ready.tether("patterns", "list").stdout
    assert "banned    no-print" in listing and "2 now, limit 2" in listing
    assert "approved  logger" in listing
    scan = ready.tether("patterns", "scan").stdout
    assert "no-print: 2 line(s) in 1 file(s)" in scan
    assert "src/legacy.py" in scan


def test_untracked_files_are_not_counted_but_reported(ready: Repo) -> None:
    setup_registry(ready)
    ready.write("src/scratch.py", "print('local experiment')\n")  # never git-added
    out = ready.tether("ratchet", "--update")
    assert out.returncode == 0, out.stdout
    assert "now    2" in out.stdout
    assert "1 untracked file(s) contain banned patterns" in out.stdout
    assert "src/scratch.py (no-print)" in out.stdout
    counts = json.loads((ready.path / ".tether/ratchet.json").read_text())["counts"]
    assert counts == {"no-print": 2}

    ready.git("add", "src/scratch.py")
    out = ready.tether("ratchet")
    assert "now    3" in out.stdout and "over limit" in out.stdout
    assert out.returncode == 1


def test_finding_records_the_pattern_id(ready: Repo) -> None:
    import sqlite3
    setup_registry(ready)
    approved_intent(ready, "int_rule", "src/")
    ready.write("src/feature.py", "print('x')\n")
    ready.commit("feature")
    conn = sqlite3.connect(ready.path / ".tether/tether.db")
    rows = conn.execute("SELECT rule FROM findings WHERE kind='pattern_violation'").fetchall()
    assert rows == [("no-print",)]
