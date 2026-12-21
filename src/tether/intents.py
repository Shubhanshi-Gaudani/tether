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


def _sha256(data: object) -> str:
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


@dataclass
class Intent:
    id: str
    goal: str = ""
    scope: list[str] = field(default_factory=list)
    non_goals: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    acceptance: list[str] = field(default_factory=list)
    status: str = "draft"  # "draft" | "locked" | "rejected"
    hash: str | None = None
    approved_by: str | None = None
    approved_at: str | None = None
    # How it was approved: "terminal" (a person at an interactive terminal) or
    # "non-interactive" (a script or agent passed --non-interactive). Recorded so
    # approvals that skipped a human are visible.
    approved_via: str | None = None
    # Hash over the content hash plus approved_by/at/via, so editing who
    # approved, when, or how is caught just like editing the content.
    approval_hash: str | None = None
    rejected_reason: str | None = None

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
        return _sha256(self.content())

    def compute_approval_hash(self) -> str:
        return _sha256({
            "hash": self.hash,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
            "approved_via": self.approved_via,
        })

    def tamper_problem(self) -> str | None:
        """Why a locked intent fails verification, or None if it passes.

        These hashes catch edits to the file, not a deliberate forgery: anyone who
        can run Python can recompute both. A forged intent still shows up in the
        git diff of .tether/intents/.
        """
        if not self.locked:
            return None
        if self.hash != self.compute_hash():
            return "its content was edited after it was locked (hash mismatch)"
        if not self.approval_hash:
            return ("it has no approval hash, so who approved it and how can't be verified "
                    "(it was locked by an older tether, or the field was removed)")
        if self.approval_hash != self.compute_approval_hash():
            return ("its approval details (approved_by, approved_at, approved_via) were "
                    "edited after it was locked")
        return None

    def to_dict(self) -> dict[str, object]:
        data = self.content()
        data["status"] = self.status
        if self.locked:
            data["hash"] = self.hash
            data["approved_by"] = self.approved_by
            data["approved_at"] = self.approved_at
            data["approved_via"] = self.approved_via
            data["approval_hash"] = self.approval_hash
        if self.status == "rejected":
            data["rejected_reason"] = self.rejected_reason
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
        approved_via=data.get("approved_via") and str(data.get("approved_via")),  # type: ignore[arg-type]
        approval_hash=data.get("approval_hash") and str(data.get("approval_hash")),  # type: ignore[arg-type]
        rejected_reason=data.get("rejected_reason") and str(data.get("rejected_reason")),  # type: ignore[arg-type]
    )


def path_for(root: Path, intent_id: str) -> Path:
    return intents_dir(root) / f"{intent_id}.yaml"


def load(root: Path, intent_id: str, verify: bool = True) -> Intent:
    path = path_for(root, intent_id)
    if not path.exists():
        raise IntentError(f"intent {intent_id} not found")
    data = yaml.safe_load(path.read_text()) or {}
    intent = from_dict(data)
    problem = intent.tamper_problem() if verify else None
    if problem:
        raise IntentTampered(
            f"intent {intent_id} failed verification: {problem}. "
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


def approve(root: Path, intent_id: str, approver: str, via: str = "terminal") -> Intent:
    intent = load(root, intent_id)
    if intent.locked:
        raise IntentError(f"intent {intent_id} is already locked")
    if intent.status == "rejected":
        raise IntentError(f"intent {intent_id} was rejected; draft it again before approving")
    questions = intent.clarifying_questions()
    if questions:
        raise IntentError("intent is too vague to lock:\n  - " + "\n  - ".join(questions))
    intent.status = "locked"
    intent.hash = intent.compute_hash()
    intent.approved_by = approver
    intent.approved_at = now()
    intent.approved_via = via
    intent.approval_hash = intent.compute_approval_hash()
    path_for(root, intent.id).write_text(yaml.safe_dump(intent.to_dict(), sort_keys=False))
    return intent


def reject(root: Path, intent_id: str, reason: str) -> Intent:
    intent = load(root, intent_id)
    if intent.locked:
        raise IntentError(f"intent {intent_id} is locked and can't be rejected")
    intent.status = "rejected"
    intent.rejected_reason = reason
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
