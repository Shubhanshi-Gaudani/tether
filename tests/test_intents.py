import yaml

from conftest import Repo


def test_vague_intent_is_refused_with_questions(ready: Repo) -> None:
    out = ready.tether("intent", "draft", "--id", "int_vague", "--goal", "make it better")
    assert out.returncode == 0
    assert "scope is empty" in out.stdout
    out = ready.tether("intent", "approve", "int_vague", "--non-interactive")
    assert out.returncode == 2
    assert "too vague to lock" in out.stderr
    assert "acceptance" in out.stderr


def test_approve_locks_with_hash(ready: Repo) -> None:
    ready.tether("intent", "draft", "--id", "int_a", "--goal", "Add retry",
                 "--scope", "src/webhooks/", "--acceptance", "Retries on 5xx")
    out = ready.tether("intent", "approve", "int_a", "--by", "alice", "--non-interactive")
    assert out.returncode == 0, out.stderr
    data = yaml.safe_load((ready.path / ".tether/intents/int_a.yaml").read_text())
    assert data["status"] == "locked"
    assert data["hash"].startswith("sha256:")
    assert data["approved_by"] == "alice"
    assert ready.tether("intent", "approve", "int_a", "--non-interactive").returncode == 2  # already locked


def test_draft_from_stdin_yaml(ready: Repo) -> None:
    text = "id: int_yaml\ngoal: From yaml\nscope: [src/]\nacceptance: [works]\nnon_goals: [No new dependencies]\n"
    out = ready.tether("intent", "draft", "-f", "-", input=text)
    assert out.returncode == 0, out.stderr
    shown = ready.tether("intent", "show", "int_yaml")
    assert "No new dependencies" in shown.stdout


def test_tampering_with_locked_intent_is_detected(ready: Repo) -> None:
    ready.tether("intent", "draft", "--id", "int_t", "--goal", "Original",
                 "--scope", "src/", "--acceptance", "ok")
    ready.tether("intent", "approve", "int_t", "--non-interactive")
    path = ready.path / ".tether/intents/int_t.yaml"
    path.write_text(path.read_text().replace("src/", "everything/"))
    out = ready.tether("intent", "show", "int_t")
    assert out.returncode == 1
    assert "hash mismatch" in out.stderr
    assert "TAMPERED" in ready.tether("intent", "list").stdout


def test_cannot_redraft_locked_intent(ready: Repo) -> None:
    ready.tether("intent", "draft", "--id", "int_l", "--goal", "g", "--scope", "src/", "--acceptance", "ok")
    ready.tether("intent", "approve", "int_l", "--non-interactive")
    out = ready.tether("intent", "draft", "--id", "int_l", "--goal", "changed")
    assert out.returncode == 1
    assert "locked" in out.stderr


def test_use_requires_locked_intent(ready: Repo) -> None:
    ready.tether("intent", "draft", "--id", "int_d", "--goal", "g", "--scope", "src/", "--acceptance", "ok")
    out = ready.tether("intent", "use", "int_d")
    assert out.returncode == 1
    assert "isn't approved" in out.stderr
    ready.tether("intent", "approve", "int_d", "--non-interactive")
    assert ready.tether("intent", "use", "int_d").returncode == 0
    assert "* int_d" in ready.tether("intent", "list").stdout
