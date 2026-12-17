"""Thin wrappers around the git command line."""

from __future__ import annotations

import subprocess
from pathlib import Path

ZERO_SHA = "0" * 40


class GitError(RuntimeError):
    pass


def git(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    if check and proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def repo_root(cwd: Path | None = None) -> Path:
    try:
        return Path(git("rev-parse", "--show-toplevel", cwd=cwd).strip())
    except GitError as exc:
        raise GitError("not inside a git repository") from exc


def hooks_dir(root: Path) -> Path:
    path = Path(git("rev-parse", "--git-path", "hooks", cwd=root).strip())
    return path if path.is_absolute() else root / path


def current_branch(root: Path) -> str:
    out = git("symbolic-ref", "--short", "-q", "HEAD", cwd=root, check=False).strip()
    return out or "DETACHED"


def resolve_commits(root: Path, spec: str) -> list[str]:
    """Turn a revision or range (A..B) into an ordered list of commit SHAs."""
    if ".." in spec:
        out = git("rev-list", "--reverse", spec, cwd=root)
    else:
        out = git("rev-parse", "--verify", f"{spec}^{{commit}}", cwd=root)
    return [line for line in out.split() if line]


def changed_files(root: Path, sha: str) -> list[str]:
    out = git("diff-tree", "--no-commit-id", "--name-only", "-r", "--root", sha, cwd=root)
    return [line for line in out.splitlines() if line]


def file_patch(root: Path, sha: str, path: str) -> str:
    return git("show", "--format=", "--unified=0", sha, "--", path, cwd=root)


def intent_trailer(root: Path, sha: str) -> str | None:
    out = git(
        "log", "-1", "--format=%(trailers:key=Intent-Id,valueonly,separator=%x2C)", sha, cwd=root
    ).strip()
    if not out:
        return None
    return out.split(",")[0].strip() or None


def commit_subject(root: Path, sha: str) -> str:
    return git("log", "-1", "--format=%s", sha, cwd=root).strip()


def user_name(root: Path) -> str:
    return git("config", "user.name", cwd=root, check=False).strip() or "unknown"
