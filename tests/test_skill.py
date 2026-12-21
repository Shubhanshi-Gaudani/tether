"""Installing the Claude Code skill."""

import yaml

from conftest import Repo

SKILL = ".claude/skills/tether-intent/SKILL.md"


def frontmatter(text: str) -> dict:
    _, front, _ = text.split("---", 2)
    return yaml.safe_load(front)


def test_install_writes_skill_with_guardrails(ready: Repo) -> None:
    out = ready.tether("skill", "install")
    assert out.returncode == 0, out.stderr
    text = (ready.path / SKILL).read_text()
    meta = frontmatter(text)
    assert meta["name"] == "tether-intent"
    assert "stop until a person approves it" in meta["description"]
    for blocked in ("tether intent approve", "tether intent use", "TETHER_OVERRIDE=", "--no-verify",
                    "Bash(script *)", "Bash(expect *)", "Bash(unbuffer *)"):
        assert blocked in meta["disallowed-tools"]
    assert "Bash(tether intent draft *)" in meta["allowed-tools"]
    assert "!`tether intent list 2>&1`" in text
    assert "$ARGUMENTS" in text


def test_install_is_idempotent_and_protects_local_edits(ready: Repo) -> None:
    assert ready.tether("skill", "install").returncode == 0
    assert "already up to date" in ready.tether("skill", "install").stdout
    path = ready.path / SKILL
    path.write_text(path.read_text() + "\nlocal tweak\n")
    out = ready.tether("skill", "install")
    assert out.returncode == 1 and "--force" in out.stderr
    assert "local tweak" in path.read_text()
    assert ready.tether("skill", "install", "--force").returncode == 0
    assert "local tweak" not in path.read_text()
