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


def parents(root: Path, sha: str) -> list[str]:
    out = git("rev-list", "--parents", "-n", "1", sha, cwd=root).split()
    return out[1:]


def is_merge(root: Path, sha: str) -> bool:
    return len(parents(root, sha)) > 1


def merge_in_progress(root: Path) -> bool:
    """True while `git merge` is creating a commit (commit-msg runs before HEAD moves)."""
    path = Path(git("rev-parse", "--git-path", "MERGE_HEAD", cwd=root).strip())
    path = path if path.is_absolute() else root / path
    return path.exists()


def tree_files(root: Path, sha: str) -> list[str]:
    out = git("ls-tree", "-r", "--name-only", "-z", sha, cwd=root)
    return [p for p in out.split("\0") if p]


def tracked_files(root: Path) -> list[str]:
    """Files git tracks: committed or staged with `git add`."""
    out = git("ls-files", "-z", "--cached", cwd=root)
    return [p for p in out.split("\0") if p]


def untracked_files(root: Path) -> list[str]:
    """New files git doesn't track yet, excluding gitignored ones."""
    out = git("ls-files", "-z", "--others", "--exclude-standard", cwd=root)
    return [p for p in out.split("\0") if p]


def read_at(root: Path, sha: str, path: str) -> str | None:
    """Contents of `path` at commit `sha`, or None if it doesn't exist there."""
    proc = subprocess.run(
        ["git", "show", f"{sha}:{path}"], cwd=root, capture_output=True, text=True
    )
    return proc.stdout if proc.returncode == 0 else None


def read_blobs(root: Path, sha: str, paths: list[str]) -> dict[str, bytes]:
    """Read many files at one commit with a single `git cat-file --batch` process."""
    if not paths:
        return {}
    request = "".join(f"{sha}:{p}\n" for p in paths).encode()
    proc = subprocess.run(
        ["git", "cat-file", "--batch"], cwd=root, input=request, capture_output=True
    )
    if proc.returncode != 0:
        raise GitError(f"git cat-file failed: {proc.stderr.decode(errors='replace').strip()}")
    data, result, pos = proc.stdout, {}, 0
    for path in paths:
        header_end = data.index(b"\n", pos)
        header = data[pos:header_end].split()
        pos = header_end + 1
        if len(header) < 3:
            continue  # "<name> missing": no content follows
        size = int(header[2])
        if header[1] == b"blob":
            result[path] = data[pos:pos + size]
        pos += size + 1  # skip the content and its trailing newline
    return result
