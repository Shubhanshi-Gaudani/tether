"""Regression tests for version bumps and merge commits."""

from conftest import Repo, approved_intent


def test_version_bump_is_not_a_new_dependency(ready: Repo) -> None:
    approved_intent(ready, "int_base", "requirements.txt")
    ready.write("requirements.txt", "requests==2.0\nflask==3.0\n")
    ready.commit("add deps")
    approved_intent(ready, "int_bump", "requirements.txt")
    ready.write("requirements.txt", "requests==2.1\nflask==3.0\n")
    ready.commit("bump requests")
    out = ready.tether("check")
    assert "new_dependency" not in out.stdout
    assert "scope drift: 0.00" in out.stdout


def test_new_dependency_still_flagged_next_to_a_bump(ready: Repo) -> None:
    approved_intent(ready, "int_base", "requirements.txt")
    ready.write("requirements.txt", "requests==2.0\n")
    ready.commit("add requests")
    approved_intent(ready, "int_both", "requirements.txt")
    ready.write("requirements.txt", "requests==2.1\nhttpx==0.27\n")
    ready.commit("bump and add")
    out = ready.tether("check")
    assert "'httpx'" in out.stdout
    assert "'requests'" not in out.stdout


def test_merge_commit_is_exempt_and_pushes(remote: Repo) -> None:
    approved_intent(remote, "int_feat", "src/")
    remote.git("add", ".tether")
    remote.git("commit", "-m", "add intent")
    remote.git("checkout", "-b", "feature")
    assert remote.tether("intent", "use", "int_feat").returncode == 0  # intents are per branch
    remote.write("src/feature.py", "f = 1\n")
    remote.commit("feature work")
    remote.git("checkout", "main")
    remote.write("src/main.py", "m = 1\n")
    remote.commit("main work")
    out = remote.git("merge", "--no-edit", "feature")
    assert out.returncode == 0, out.stderr

    message = remote.message()
    subject = remote.git("log", "-1", "--format=%s").stdout.strip()
    assert "Intent-Id" not in subject
    assert "Intent-Id" not in message  # merges don't get a trailer

    check = remote.tether("check")
    assert "missing_intent" not in check.stdout
    assert "scope drift: 0.00" in check.stdout

    push = remote.git("push", "origin", "main", check=False)
    assert push.returncode == 0, push.stderr


def test_trailer_on_message_without_final_newline(ready: Repo) -> None:
    approved_intent(ready, "int_nl", "src/")
    ready.write("src/a.py", "a = 1\n")
    ready.git("add", ".")
    msg = ready.path / "msg.txt"
    msg.write_text("subject without newline")
    ready.git("commit", "-F", str(msg))
    subject = ready.git("log", "-1", "--format=%s").stdout.strip()
    assert subject == "subject without newline"
    assert "Intent-Id: int_nl" in ready.message()
