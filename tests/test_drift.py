from conftest import Repo, approved_intent


def test_commit_gets_intent_trailer(ready: Repo) -> None:
    approved_intent(ready, "int_tr", "src/")
    ready.write("src/app.py", "x = 1\n")
    ready.commit("add app")
    assert "Intent-Id: int_tr" in ready.message()


def test_no_active_intent_warns_and_skips_trailer(ready: Repo) -> None:
    ready.write("src/app.py", "x = 1\n")
    result = ready.commit("no intent")
    assert "no active intent" in result.stderr
    assert "Intent-Id" not in ready.message()


def test_in_scope_commit_has_zero_drift(ready: Repo) -> None:
    approved_intent(ready, "int_ok", "src/webhooks/", "tests/**/*.py")
    ready.write("src/webhooks/sender.py", "retry = 3\n")
    ready.write("tests/webhooks/test_sender.py", "def test(): pass\n")
    ready.commit("retry")
    out = ready.tether("check")
    assert "scope drift: 0.00" in out.stdout
    assert "no open findings" in ready.tether("status").stdout


def test_out_of_scope_file_is_flagged(ready: Repo) -> None:
    approved_intent(ready, "int_out", "src/webhooks/")
    ready.write("src/webhooks/sender.py", "retry = 3\n")
    ready.write("src/queue/worker.py", "oops = True\n")
    ready.commit("retry plus sneaky change")
    out = ready.tether("check")
    assert "scope drift: 0.50" in out.stdout
    assert "out_of_scope: src/queue/worker.py" in out.stdout
    assert "src/queue/worker.py" in ready.tether("status").stdout


def test_new_dependency_is_flagged(ready: Repo) -> None:
    approved_intent(ready, "int_dep", "src/", "requirements.txt", non_goals=("No new dependencies",))
    ready.write("requirements.txt", "requests==2.31\n")
    ready.write("src/app.py", "import requests\n")
    ready.commit("use requests")
    out = ready.tether("check")
    assert "[high] new_dependency" in out.stdout
    assert "'requests'" in out.stdout
    assert "scope drift: 0.25" in out.stdout


def test_package_json_dependency_detected(ready: Repo) -> None:
    approved_intent(ready, "int_js", "web/")
    ready.write("web/package.json", '{\n  "name": "web",\n  "dependencies": {\n    "left-pad": "^1.3.0"\n  }\n}\n')
    ready.commit("add left-pad")
    out = ready.tether("check")
    assert "'left-pad'" in out.stdout
    assert "'web'" not in out.stdout


def test_missing_intent_and_tampered_intent_score_one(ready: Repo) -> None:
    ready.write("a.txt", "a\n")
    ready.commit("no intent")
    out = ready.tether("check")
    assert "missing_intent" in out.stdout
    assert "scope drift: 1.00" in out.stdout

    approved_intent(ready, "int_tam", "src/")
    ready.write("src/b.py", "b = 1\n")
    ready.commit("b")
    path = ready.path / ".tether/intents/int_tam.yaml"
    path.write_text(path.read_text().replace("src/", "anything/"))
    out = ready.tether("check")
    assert "intent_tampered" in out.stdout


def test_check_range_and_post_commit_records_report(ready: Repo) -> None:
    approved_intent(ready, "int_rng", "src/")
    base = ready.head()
    ready.write("src/one.py", "1\n")
    first = ready.commit("one")
    ready.write("docs/two.md", "2\n")
    second = ready.commit("two")
    assert "finding(s)" in second.stderr  # post-commit hook reported drift
    assert first.returncode == 0
    out = ready.tether("check", f"{base}..HEAD")
    assert out.stdout.count("intent: int_rng") == 2
    strict = ready.tether("check", "--strict")
    assert strict.returncode == 1


def test_metadata_only_commit_needs_no_intent(ready: Repo) -> None:
    ready.tether("intent", "draft", "--id", "int_meta", "--goal", "g", "--scope", "src/", "--acceptance", "ok")
    ready.commit("add intent draft", ".tether")
    out = ready.tether("check")
    assert "missing_intent" not in out.stdout
    assert "scope drift: 0.00" in out.stdout
