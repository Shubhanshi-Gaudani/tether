"""Intent review: weak spots, the approve/edit/reject loop, and who approved."""

from pathlib import Path

import yaml

from conftest import Repo
from tether import intents, review


def draft(repo: Repo, intent_id: str, **fields: object) -> None:
    data = {"id": intent_id, "goal": "Add retry with backoff to the webhook sender",
            "scope": ["src/webhooks/sender.py"], "non_goals": ["No new dependencies"],
            "constraints": ["Max 3 retries"], "acceptance": ["Retries only on 5xx responses"]}
    data.update(fields)
    out = repo.tether("intent", "draft", "-f", "-", input=yaml.safe_dump(data))
    assert out.returncode == 0, out.stderr


# weak spots ---------------------------------------------------------------

def make(**fields: object) -> intents.Intent:
    base = dict(id="i", goal="Add retry with backoff to the webhook sender",
                scope=["src/webhooks/sender.py"], non_goals=["No new dependencies"],
                constraints=["Max 3 retries"], acceptance=["Retries only on 5xx responses"])
    base.update(fields)
    return intents.from_dict(base)


def messages(intent: intents.Intent, root: Path | None = None) -> str:
    return "\n".join(w.message for w in review.lint(intent, root))


def test_good_intent_has_no_weak_spots() -> None:
    assert review.lint(make()) == []


def test_weak_spots_are_reported(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    text = messages(make(goal="fix it", scope=["src/", "**/*.py"], non_goals=[],
                         constraints=[], acceptance=["works correctly", "ok"]), tmp_path)
    assert "Goal is very short" in text
    assert "'src/' is a whole top-level folder" in text
    assert "'**/*.py' covers the whole repo" in text
    assert "No non-goals" in text
    assert "'works correctly' is vague" in text
    assert "'ok' is vague" in text
    assert "No constraints" in text


def test_top_level_file_is_not_called_a_folder(tmp_path: Path) -> None:
    (tmp_path / "Makefile").write_text("all:\n")
    assert "top-level folder" not in messages(make(scope=["Makefile"]), tmp_path)


def test_specific_acceptance_check_is_not_vague() -> None:
    assert "vague" not in messages(make(acceptance=["Returns 404 when the id is unknown"]))


# the review loop -----------------------------------------------------------------

def run_review(repo: Repo, intent_id: str, answers: list[str], edits: list[str] | None = None):
    said: list[str] = []
    replies = iter(answers)
    pending_edits = iter(edits or [])

    def edit(path: Path) -> None:
        path.write_text(path.read_text().replace("Max 3 retries", next(pending_edits)))

    result = review.run(repo.path, intent_id, "alice", ask=lambda _: next(replies),
                        edit=edit, say=said.append)
    return result, "\n".join(said)


def test_review_approve_locks_and_records_terminal(ready: Repo) -> None:
    draft(ready, "int_r")
    result, output = run_review(ready, "int_r", ["a"])
    assert result.outcome == "approved"
    assert "Done when (acceptance):" in output and "No weak spots found." in output
    intent = intents.load(ready.path, "int_r")
    assert intent.locked and intent.approved_by == "alice" and intent.approved_via == "terminal"


def test_review_edit_then_approve(ready: Repo) -> None:
    draft(ready, "int_e")
    result, output = run_review(ready, "int_e", ["e", "a"], edits=["Max 5 retries"])
    assert result.outcome == "approved"
    assert output.count("Intent int_e") == 2  # shown again after the edit
    assert intents.load(ready.path, "int_e").constraints == ["Max 5 retries"]


def test_review_reject_records_reason_and_blocks_approval(ready: Repo) -> None:
    draft(ready, "int_x")
    result, _ = run_review(ready, "int_x", ["r", "scope should only be sender.py"])
    assert result.outcome == "rejected"
    intent = intents.load(ready.path, "int_x")
    assert intent.status == "rejected"
    assert intent.rejected_reason == "scope should only be sender.py"
    out = ready.tether("intent", "approve", "int_x", "--non-interactive")
    assert out.returncode == 2 and "was rejected" in out.stderr
    draft(ready, "int_x")  # a rejected intent can be redrafted
    assert intents.load(ready.path, "int_x").status == "draft"


def test_review_cannot_approve_a_vague_intent(ready: Repo) -> None:
    draft(ready, "int_v", acceptance=[])
    result, output = run_review(ready, "int_v", ["a", "q"])
    assert result.outcome == "quit"
    assert "Can't approve yet" in output and "[a]pprove" not in output
    assert not intents.load(ready.path, "int_v").locked


# CLI without a terminal (how an agent sees it) -------------------------------------

def test_review_without_terminal_shows_weak_spots_but_cannot_approve(ready: Repo) -> None:
    draft(ready, "int_n", non_goals=[])
    out = ready.tether("intent", "review", "int_n")
    assert out.returncode == 0
    assert "No non-goals" in out.stdout
    assert "a person runs `tether intent review int_n`" in out.stdout
    assert not intents.load(ready.path, "int_n").locked


def test_approve_without_terminal_is_refused(ready: Repo) -> None:
    draft(ready, "int_t")
    out = ready.tether("intent", "approve", "int_t")
    assert out.returncode == 2
    assert "needs a person at a terminal" in out.stderr
    assert not intents.load(ready.path, "int_t").locked


def test_non_interactive_approval_is_recorded_and_listed(ready: Repo) -> None:
    draft(ready, "int_s")
    out = ready.tether("intent", "approve", "int_s", "--non-interactive")
    assert out.returncode == 0 and "(non-interactive)" in out.stdout
    assert intents.load(ready.path, "int_s").approved_via == "non-interactive"
    listing = ready.tether("intent", "list").stdout
    assert "locked*" in listing and "not by a person at a terminal" in listing


# approval details are covered by a hash -------------------------------------------

def edit_locked(repo: Repo, intent_id: str, old: str, new: str) -> None:
    path = intents.path_for(repo.path, intent_id)
    text = path.read_text()
    assert old in text, text
    path.write_text(text.replace(old, new))


def test_editing_approved_via_is_tampering(ready: Repo) -> None:
    draft(ready, "int_via")
    assert ready.tether("intent", "approve", "int_via", "--non-interactive").returncode == 0
    edit_locked(ready, "int_via", "approved_via: non-interactive", "approved_via: terminal")
    assert "TAMPERED" in ready.tether("intent", "list").stdout
    out = ready.tether("intent", "show", "int_via")
    assert out.returncode != 0 and "approval details" in out.stderr


def test_editing_approved_by_is_tampering(ready: Repo) -> None:
    draft(ready, "int_by")
    assert ready.tether("intent", "approve", "int_by", "--non-interactive").returncode == 0
    edit_locked(ready, "int_by", "approved_by: Test User", "approved_by: Someone Else")
    assert "TAMPERED" in ready.tether("intent", "list").stdout


def test_removing_the_approval_hash_is_tampering(ready: Repo) -> None:
    draft(ready, "int_rm")
    assert ready.tether("intent", "approve", "int_rm", "--non-interactive").returncode == 0
    path = intents.path_for(ready.path, "int_rm")
    path.write_text("\n".join(l for l in path.read_text().splitlines() if not l.startswith("approval_hash:")) + "\n")
    out = ready.tether("intent", "show", "int_rm")
    assert out.returncode != 0 and "no approval hash" in out.stderr


def test_tampered_approval_blocks_the_push(remote: Repo) -> None:
    draft(remote, "int_push")
    assert remote.tether("intent", "approve", "int_push", "--non-interactive").returncode == 0
    remote.write("src/webhooks/sender.py", "x = 1\n")
    remote.commit("in scope")
    edit_locked(remote, "int_push", "approved_via: non-interactive", "approved_via: terminal")
    out = remote.git("push", "origin", "main", check=False)
    assert out.returncode != 0 and "intent int_push failed verification" in out.stderr


# approve and review share a default: both make the intent active ---------------------

def active(repo: Repo) -> str:
    return next(l.split()[1] for l in repo.tether("intent", "list").stdout.splitlines() if l.startswith("*"))


def test_approve_makes_the_intent_active_unless_no_use(ready: Repo) -> None:
    draft(ready, "int_a")
    draft(ready, "int_b")
    assert ready.tether("intent", "approve", "int_a", "--non-interactive").returncode == 0
    assert active(ready) == "int_a"
    assert ready.tether("intent", "approve", "int_b", "--non-interactive", "--no-use").returncode == 0
    assert active(ready) == "int_a"


def test_old_use_flag_still_works(ready: Repo) -> None:
    draft(ready, "int_old")
    out = ready.tether("intent", "approve", "int_old", "--use", "--non-interactive")
    assert out.returncode == 0 and active(ready) == "int_old"
