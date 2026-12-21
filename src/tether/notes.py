"""Overrides recorded in git, so the whole team can see them.

An override that lives only in one laptop's SQLite file isn't accountability. Each
override is also written as a git note on the commits it let through, under
refs/notes/tether, and pushed to the same remote. Notes don't change commits or
history; they're a separate ref that anyone can fetch.

Each note line is one JSON object:
  {"type": "override", "reason": "...", "by": "...", "at": "...", "commits": 3}
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from tether import gitutil

NOTES_REF = "refs/notes/tether"
REMOTE_TRACKING_REF = "refs/notes/tether-remote"


@dataclass
class Override:
    reason: str
    by: str
    at: str
    commits: list[str] = field(default_factory=list)


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)


def record(root: Path, commits: list[str], reason: str, by: str, at: str) -> None:
    line = json.dumps(
        {"type": "override", "reason": reason, "by": by, "at": at, "commits": len(commits)},
        sort_keys=True,
    )
    for sha in commits:
        gitutil.git("notes", f"--ref={NOTES_REF}", "append", "-m", line, sha, cwd=root)


def _fetch_and_merge(root: Path, remote: str) -> bool:
    """Fetch the remote's notes and merge them into ours. Returns False if the remote has none."""
    fetched = _git(root, "fetch", "--no-write-fetch-head", remote, f"+{NOTES_REF}:{REMOTE_TRACKING_REF}")
    if fetched.returncode != 0:
        return False
    if _git(root, "rev-parse", "--verify", "-q", NOTES_REF).returncode != 0:
        gitutil.git("update-ref", NOTES_REF, REMOTE_TRACKING_REF, cwd=root)
        return True
    # Notes are an append-only log, so combine both sides line by line.
    merged = _git(root, "notes", f"--ref={NOTES_REF}", "merge", "-s", "cat_sort_uniq", REMOTE_TRACKING_REF)
    return merged.returncode == 0


def share(root: Path, remote: str) -> bool:
    """Push our notes to `remote`, merging first if someone else pushed theirs."""
    def push() -> subprocess.CompletedProcess[str]:
        # --no-verify: this push only carries notes, so tether's own pre-push
        # hook has nothing to check and must not recurse.
        return _git(root, "push", "--no-verify", remote, f"{NOTES_REF}:{NOTES_REF}")

    if push().returncode == 0:
        return True
    if _fetch_and_merge(root, remote) and push().returncode == 0:
        return True
    print(
        f"tether: couldn't share the override with '{remote}'. It's recorded locally; "
        f"push it later with: git push {remote} {NOTES_REF}",
        file=sys.stderr,
    )
    return False


def fetch(root: Path, remote: str) -> bool:
    return _fetch_and_merge(root, remote)


def list_all(root: Path) -> list[Override]:
    """Every override in refs/notes/tether, grouped across the commits it covered."""
    listed = _git(root, "notes", f"--ref={NOTES_REF}", "list")
    if listed.returncode != 0:
        return []
    grouped: dict[tuple[str, str, str], Override] = {}
    for row in listed.stdout.splitlines():
        parts = row.split()
        if len(parts) != 2:
            continue
        commit = parts[1]
        shown = _git(root, "notes", f"--ref={NOTES_REF}", "show", commit)
        for line in shown.stdout.splitlines():
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict) or data.get("type") != "override":
                continue
            key = (str(data.get("at", "")), str(data.get("by", "")), str(data.get("reason", "")))
            entry = grouped.setdefault(key, Override(key[2], key[1], key[0]))
            entry.commits.append(commit)
    return sorted(grouped.values(), key=lambda o: o.at, reverse=True)
