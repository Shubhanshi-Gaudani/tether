from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"


@dataclass
class Repo:
    path: Path
    env: dict[str, str]

    def git(self, *args: str, check: bool = True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args], cwd=self.path, env={**self.env, **(env or {})},
            capture_output=True, text=True, check=check,
        )

    def tether(self, *args: str, input: str | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "tether", *args], cwd=self.path,
            env={**self.env, **(env or {})}, capture_output=True, text=True, input=input,
        )

    def write(self, rel: str, content: str) -> None:
        target = self.path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)

    def commit(self, message: str, *paths: str) -> subprocess.CompletedProcess[str]:
        self.git("add", *(paths or (".",)))
        return self.git("commit", "-m", message)

    def head(self) -> str:
        return self.git("rev-parse", "HEAD").stdout.strip()

    def message(self, rev: str = "HEAD") -> str:
        return self.git("log", "-1", "--format=%B", rev).stdout


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    path = tmp_path / "repo"
    path.mkdir()
    env = {
        **os.environ,
        "PYTHONPATH": str(SRC) + os.pathsep + os.environ.get("PYTHONPATH", ""),
        "GIT_AUTHOR_NAME": "Test User",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test User",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "HOME": str(tmp_path),
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    env.pop("TETHER_OVERRIDE", None)
    r = Repo(path, env)
    r.git("init", "-b", "main")
    r.git("config", "user.name", "Test User")
    r.git("config", "user.email", "test@example.com")
    r.write("README.md", "hello\n")
    r.commit("initial")
    return r


@pytest.fixture
def ready(repo: Repo) -> Repo:
    """A repo with tether initialized and the .tether/ setup committed."""
    out = repo.tether("init")
    assert out.returncode == 0, out.stderr
    repo.git("add", ".tether")
    repo.git("commit", "-m", "set up tether")
    return repo


def approved_intent(repo: Repo, intent_id: str, *scope: str, non_goals: tuple[str, ...] = ()) -> None:
    args = ["intent", "draft", "--id", intent_id, "--goal", f"goal for {intent_id}",
            "--acceptance", "it works"]
    for s in scope:
        args += ["--scope", s]
    for n in non_goals:
        args += ["--non-goal", n]
    out = repo.tether(*args)
    assert out.returncode == 0, out.stderr
    out = repo.tether("intent", "approve", intent_id, "--non-interactive")
    assert out.returncode == 0, out.stderr


@pytest.fixture
def remote(ready: Repo, tmp_path: Path) -> Repo:
    """A ready repo with a bare remote that already has the setup commits."""
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(bare)], check=True, capture_output=True)
    ready.git("remote", "add", "origin", str(bare))
    # The setup commits predate tether's hooks' intents; push them with an override.
    out = ready.git("push", "origin", "main", check=False, env={"TETHER_OVERRIDE": "initial setup"})
    assert out.returncode == 0, out.stderr
    return ready
