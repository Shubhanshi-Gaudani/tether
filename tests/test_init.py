import os

from conftest import Repo


def test_init_creates_layout_and_hooks(repo: Repo) -> None:
    out = repo.tether("init")
    assert out.returncode == 0, out.stderr
    base = repo.path / ".tether"
    for name in ("config.yaml", "patterns.yaml", "ratchet.json", "owners.yaml", "tether.db", ".gitignore"):
        assert (base / name).exists(), name
    assert (base / "intents").is_dir()
    hooks = repo.path / ".git" / "hooks"
    for name in ("commit-msg", "post-commit", "pre-push"):
        hook = hooks / name
        assert hook.exists()
        assert os.access(hook, os.X_OK)
        assert "tether-managed" in hook.read_text()


def test_init_is_idempotent(repo: Repo) -> None:
    assert repo.tether("init").returncode == 0
    (repo.path / ".tether" / "config.yaml").write_text("scope_threshold: 0.5\n")
    assert repo.tether("init").returncode == 0
    assert "0.5" in (repo.path / ".tether" / "config.yaml").read_text()


def test_init_chains_existing_hook(repo: Repo) -> None:
    hooks = repo.path / ".git" / "hooks"
    existing = hooks / "commit-msg"
    existing.write_text('#!/bin/sh\necho "existing-hook-ran" >&2\n')
    existing.chmod(0o755)
    out = repo.tether("init")
    assert out.returncode == 0, out.stderr
    assert (hooks / "commit-msg.pre-tether").exists()
    assert "kept as commit-msg.pre-tether" in out.stdout
    repo.write("a.txt", "a\n")
    result = repo.commit("add a")
    assert "existing-hook-ran" in result.stderr


def test_commands_require_init(repo: Repo) -> None:
    out = repo.tether("status")
    assert out.returncode == 1
    assert "tether init" in out.stderr
