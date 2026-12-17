"""Intents: what a human asked for, drafted by an agent and locked by a human.

An intent is a YAML file in .tether/intents/<id>.yaml. Drafts can be edited freely.
Approving an intent validates it and locks it with a sha256 hash of its canonical
content, so the agent can't quietly rewrite the intent to match the code it wrote.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from tether.config import intents_dir
from tether.store import now

CONTENT_FIELDS = ("goal", "scope", "non_goals", "constraints", "acceptance")
ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


class IntentError(Exception):
    pass


class IntentTampered(IntentError):
    pass


@dataclass
class Intent:
    id: str
    goal: str = ""
    scope: list[str] = field(default_factory=list)
    non_goals: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    acceptance: list[str] = field(default_factory=list)
    status: str = "draft"  # "draft" | "locked"
    hash: str | None = None
    approved_by: str | None = None
    approved_at: str | None = None

    @property
    def locked(self) -> bool:
        return self.status == "locked"

    def content(self) -> dict[str, object]:
        return {
            "id": self.id,
            "goal": self.goal.strip(),
            "scope": list(self.scope),
            "non_goals": list(self.non_goals),
            "constraints": list(self.constraints),
            "acceptance": list(self.acceptance),
        }

    def compute_hash(self) -> str:
        canonical = json.dumps(self.content(), sort_keys=True, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()

    def to_dict(self) -> dict[str, object]:
        data = self.content()
        data["status"] = self.status
        if self.locked:
            data["hash"] = self.hash
            data["approved_by"] = self.approved_by
            data["approved_at"] = self.approved_at
        return data

    def clarifying_questions(self) -> list[str]:
        questions: list[str] = []
        if not self.goal.strip():
            questions.append("What should this change accomplish? (goal is empty)")
        if not self.scope:
            questions.append(
                "Which files or directories is this change allowed to touch? (scope is empty)"
            )
        if not self.acceptance:
            questions.append(
                "How will we know it's done? List at least one acceptance check. (acceptance is empty)"
            )
        return questions


def new_id() -> str:
    return "int_" + secrets.token_hex(3)


def _as_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(v) for v in value]
    raise IntentError(f"expected a list of strings, got {type(value).__name__}")


def from_dict(data: dict[str, object]) -> Intent:
    intent_id = str(data.get("id") or new_id())
    if not ID_RE.match(intent_id):
        raise IntentError(f"invalid intent id {intent_id!r}")
    return Intent(
        id=intent_id,
        goal=str(data.get("goal") or ""),
        scope=_as_list(data.get("scope")),
        non_goals=_as_list(data.get("non_goals")),
        constraints=_as_list(data.get("constraints")),
        acceptance=_as_list(data.get("acceptance")),
        status=str(data.get("status") or "draft"),
        hash=data.get("hash") and str(data.get("hash")),  # type: ignore[arg-type]
        approved_by=data.get("approved_by") and str(data.get("approved_by")),  # type: ignore[arg-type]
        approved_at=data.get("approved_at") and str(data.get("approved_at")),  # type: ignore[arg-type]
    )


def path_for(root: Path, intent_id: str) -> Path:
    return intents_dir(root) / f"{intent_id}.yaml"


def load(root: Path, intent_id: str, verify: bool = True) -> Intent:
    path = path_for(root, intent_id)
    if not path.exists():
        raise IntentError(f"intent {intent_id} not found")
    data = yaml.safe_load(path.read_text()) or {}
    intent = from_dict(data)
    if verify and intent.locked and intent.hash != intent.compute_hash():
        raise IntentTampered(
            f"intent {intent_id} was edited after it was locked (hash mismatch). "
            "Draft a new intent instead of editing a locked one."
        )
    return intent


def save(root: Path, intent: Intent) -> Path:
    path = path_for(root, intent.id)
    if path.exists():
        existing = load(root, intent.id, verify=False)
        if existing.locked:
            raise IntentError(f"intent {intent.id} is locked and can't be changed")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(intent.to_dict(), sort_keys=False))
    return path


def approve(root: Path, intent_id: str, approver: str) -> Intent:
    intent = load(root, intent_id)
    if intent.locked:
        raise IntentError(f"intent {intent_id} is already locked")
    questions = intent.clarifying_questions()
    if questions:
        raise IntentError("intent is too vague to lock:\n  - " + "\n  - ".join(questions))
    intent.status = "locked"
    intent.hash = intent.compute_hash()
    intent.approved_by = approver
    intent.approved_at = now()
    path_for(root, intent.id).write_text(yaml.safe_dump(intent.to_dict(), sort_keys=False))
    return intent


def list_all(root: Path) -> list[Intent]:
    result: list[Intent] = []
    for path in sorted(intents_dir(root).glob("*.yaml")):
        try:
            result.append(load(root, path.stem, verify=False))
        except IntentError:
            continue
    return result
