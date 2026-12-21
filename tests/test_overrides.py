"""Overrides recorded as git notes and shared with the remote."""

import json
import subprocess
from pathlib import Path

from conftest import Repo, approved_intent

NOTES = "refs/notes/tether"


def remote_path(repo: Repo) -> str:
    return repo.git("remote", "get-url", "origin").stdout.strip()


def remote_notes(repo: Repo, sha: str) -> list[dict]:
    out = subprocess.run(
        ["git", "--git-dir", remote_path(repo), "notes", f"--ref={NOTES}", "show", sha],
        capture_output=True, text=True,
    )
    return [json.loads(line) for line in out.stdout.splitlines() if line.strip()]


def clone(repo: Repo, tmp_path: Path, name: str) -> Repo:
    path = tmp_path / name
    subprocess.run(["git", "clone", "-q", remote_path(repo), str(path)], check=True, env=repo.env)
    other = Repo(path, repo.env)
    other.git("config", "user.name", name)
    other.git("config", "user.email", f"{name}@example.com")
    assert other.tether("init").returncode == 0  # installs hooks; .tether/ came with the clone
    return other


def test_override_is_pushed_as_a_git_note(remote: Repo) -> None:
    remote.write("notes.txt", "no intent\n")
    remote.commit("no intent")
    sha = remote.head()
    out = remote.git("push", "origin", "main", check=False, env={"TETHER_OVERRIDE": "hotfix for outage"})
    assert out.returncode == 0, out.stderr
    assert "shared with 'origin'" in out.stderr
    entries = remote_notes(remote, sha)
    assert entries[-1]["reason"] == "hotfix for outage"
    assert entries[-1]["by"] == "Test User"
    assert entries[-1]["type"] == "override"


def test_overrides_command_lists_and_fetches(remote: Repo, tmp_path: Path) -> None:
    remote.write("notes.txt", "no intent\n")
    remote.commit("no intent")
    remote.git("push", "origin", "main", env={"TETHER_OVERRIDE": "hotfix for outage"})
    listing = remote.tether("overrides").stdout
    assert "Test User: hotfix for outage" in listing

    teammate = clone(remote, tmp_path, "bob")
    assert "no overrides recorded" in teammate.tether("overrides").stdout
    fetched = teammate.tether("overrides", "--fetch").stdout
    assert "Test User: hotfix for outage" in fetched


def test_notes_from_two_people_are_merged(remote: Repo, tmp_path: Path) -> None:
    teammate = clone(remote, tmp_path, "bob")

    remote.write("a.txt", "a\n")
    remote.commit("alice change")
    remote.git("push", "origin", "main", env={"TETHER_OVERRIDE": "alice reason"})

    teammate.git("checkout", "-b", "bob-branch")
    teammate.write("b.txt", "b\n")
    teammate.commit("bob change")
    out = teammate.git("push", "origin", "bob-branch", check=False, env={"TETHER_OVERRIDE": "bob reason"})
    assert out.returncode == 0, out.stderr
    assert "shared with 'origin'" in out.stderr  # merged with alice's notes, then pushed

    reasons = {o.split(": ", 1)[1] for o in remote.tether("overrides", "--fetch").stdout.splitlines()
               if ": " in o and "commit(s)" not in o}
    assert {"alice reason", "bob reason"} <= reasons


def test_sharing_can_be_turned_off(remote: Repo) -> None:
    config = remote.path / ".tether/config.yaml"
    config.write_text(config.read_text().replace("share_overrides: true", "share_overrides: false"))
    approved_intent(remote, "int_cfg", ".tether/")
    remote.write("x.txt", "x\n")
    remote.commit("x")
    out = remote.git("push", "origin", "main", check=False, env={"TETHER_OVERRIDE": "local only"})
    assert out.returncode == 0, out.stderr
    assert "shared with" not in out.stderr
    assert remote_notes(remote, remote.head()) == []
    assert "local only" in remote.tether("overrides").stdout


def test_pushing_a_tag_is_not_checked(remote: Repo) -> None:
    remote.write("y.txt", "y\n")
    remote.commit("no intent, not pushed on a branch")
    remote.git("tag", "v1")
    out = remote.git("push", "origin", "v1", check=False)
    assert out.returncode == 0, out.stderr
