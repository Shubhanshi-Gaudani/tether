import sqlite3
import subprocess
from pathlib import Path

import pytest

from conftest import Repo, approved_intent


@pytest.fixture
def remote(ready: Repo, tmp_path: Path) -> Repo:
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(bare)], check=True, capture_output=True)
    ready.git("remote", "add", "origin", str(bare))
    # The setup commits predate tether's hooks' intents; push them with an override.
    out = ready.git("push", "origin", "main", check=False, env={"TETHER_OVERRIDE": "initial setup"})
    assert out.returncode == 0, out.stderr
    return ready


def test_clean_push_is_allowed(remote: Repo) -> None:
    approved_intent(remote, "int_clean", "src/")
    remote.write("src/app.py", "x = 1\n")
    remote.commit("clean change")
    out = remote.git("push", "origin", "main", check=False)
    assert out.returncode == 0, out.stderr


def test_drifted_push_is_blocked(remote: Repo) -> None:
    approved_intent(remote, "int_drift", "src/")
    remote.write("src/app.py", "x = 1\n")
    remote.write("infra/deploy.yaml", "replicas: 50\n")
    remote.commit("app plus infra")
    out = remote.git("push", "origin", "main", check=False)
    assert out.returncode != 0
    assert "push blocked" in out.stderr
    assert "scope drift 0.50" in out.stderr


def test_push_without_intent_is_blocked(remote: Repo) -> None:
    remote.write("notes.txt", "hi\n")
    remote.commit("no intent")
    out = remote.git("push", "origin", "main", check=False)
    assert out.returncode != 0
    assert "no Intent-Id trailer" in out.stderr


def test_override_allows_push_and_is_recorded(remote: Repo) -> None:
    remote.write("notes.txt", "hi\n")
    remote.commit("no intent")
    out = remote.git("push", "origin", "main", check=False, env={"TETHER_OVERRIDE": "hotfix, intent to follow"})
    assert out.returncode == 0, out.stderr
    assert "override" in out.stderr
    conn = sqlite3.connect(remote.path / ".tether" / "tether.db")
    reasons = [row[0] for row in conn.execute("SELECT reason FROM overrides")]
    assert "hotfix, intent to follow" in reasons


def test_threshold_is_configurable(remote: Repo) -> None:
    (remote.path / ".tether" / "config.yaml").write_text("scope_threshold: 0.6\nrequire_intent: true\n")
    approved_intent(remote, "int_loose", "src/")
    remote.write("src/app.py", "x = 1\n")
    remote.write("infra/deploy.yaml", "replicas: 2\n")
    remote.commit("half in scope")
    out = remote.git("push", "origin", "main", check=False)
    assert out.returncode == 0, out.stderr
