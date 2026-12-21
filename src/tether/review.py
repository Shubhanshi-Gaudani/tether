"""Reviewing an intent before it's locked.

This is the one step where a human judges the work, so tether makes it a real
step: show the intent plainly, point out weak spots, then approve, edit or reject.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from tether import intents

BROAD_SCOPES = {".", "./", "/", "*", "**", "**/*", "**/"}
VAGUE_WORDS = re.compile(
    r"\b(works?|working|properly|correctly|good|fine|clean(er)?|nicer?|better|"
    r"as expected|done|ok|okay|improved?)\b",
    re.IGNORECASE,
)
SPECIFIC = re.compile(r"\d|`|\b(returns?|raises?|retries|rejects?|logs?|shows?|only|never|after|within|when)\b",
                      re.IGNORECASE)


@dataclass(frozen=True)
class Weakness:
    level: str  # "warn" | "info"
    message: str


def _is_top_level_dir(entry: str, root: Path | None) -> bool:
    name = entry.rstrip("/")
    if not name or "/" in name or any(ch in name for ch in "*?["):
        return False
    if root is not None:
        return (root / name).is_dir()
    return entry.endswith("/")


def lint(intent: intents.Intent, root: Path | None = None) -> list[Weakness]:
    """Weak spots that make an intent hard to check against the code.

    With `root`, a bare scope entry is only called a top-level folder if that folder
    exists, so top-level files like `Makefile` aren't flagged.
    """
    out: list[Weakness] = []
    if len(intent.goal.split()) < 4:
        out.append(Weakness("warn", "Goal is very short. Say what should change and for whom."))
    for entry in intent.scope:
        e = entry.strip()
        if e in BROAD_SCOPES or e.startswith("**"):
            out.append(Weakness("warn", f"Scope '{e}' covers the whole repo, so scope drift can't catch anything."))
        elif _is_top_level_dir(e, root):
            out.append(Weakness("warn", f"Scope '{e}' is a whole top-level folder. Can it be narrower?"))
    if len(intent.scope) > 8:
        out.append(Weakness("info", f"Scope has {len(intent.scope)} entries. A smaller change is easier to verify."))
    if not intent.non_goals:
        out.append(Weakness(
            "warn",
            "No non-goals. Say what must not change, for example new dependencies, shared modules or refactors.",
        ))
    for item in intent.acceptance:
        if len(item.split()) < 3 or (VAGUE_WORDS.search(item) and not SPECIFIC.search(item)):
            out.append(Weakness("warn", f"Acceptance check '{item}' is vague. Could someone verify it from the result?"))
    if not intent.constraints:
        out.append(Weakness("info", "No constraints. Add limits worth checking, like a max retry count or an existing util to reuse."))
    return out


def render(intent: intents.Intent) -> str:
    def section(title: str, items: list[str], empty: str) -> list[str]:
        lines = [f"{title}:"]
        lines += [f"  - {i}" for i in items] if items else [f"  ({empty})"]
        return lines

    lines = [f"Intent {intent.id} ({intent.status})", "", f"Goal: {intent.goal or '(none)'}", ""]
    lines += section("May touch (scope)", intent.scope, "nothing")
    lines += section("Must not (non-goals)", intent.non_goals, "none")
    lines += section("Constraints", intent.constraints, "none")
    lines += section("Done when (acceptance)", intent.acceptance, "none")
    return "\n".join(lines)


def render_weaknesses(weaknesses: list[Weakness]) -> str:
    if not weaknesses:
        return "No weak spots found."
    labels = {"warn": "!", "info": "i"}
    return "\n".join(f"  [{labels[w.level]}] {w.message}" for w in weaknesses)


@dataclass
class ReviewResult:
    outcome: str  # "approved" | "rejected" | "quit"
    intent: intents.Intent


def run(
    root: Path,
    intent_id: str,
    approver: str,
    ask: Callable[[str], str],
    edit: Callable[[Path], None],
    say: Callable[[str], None] = print,
) -> ReviewResult:
    """Interactive review loop. `ask`, `edit` and `say` are injected for testing."""
    while True:
        intent = intents.load(root, intent_id)
        if intent.locked:
            raise intents.IntentError(f"intent {intent_id} is already locked")
        say(render(intent))
        say("")
        say(render_weaknesses(lint(intent, root)))
        questions = intent.clarifying_questions()
        if questions:
            say("")
            say("Can't approve yet:")
            for q in questions:
                say(f"  - {q}")
        say("")
        choices = "[e]dit, [r]eject, [q]uit" if questions else "[a]pprove, [e]dit, [r]eject, [q]uit"
        answer = ask(f"{choices}? ").strip().lower()
        if answer in ("a", "approve") and not questions:
            approved = intents.approve(root, intent_id, approver, via="terminal")
            return ReviewResult("approved", approved)
        if answer in ("e", "edit"):
            edit(intents.path_for(root, intent_id))
            continue
        if answer in ("r", "reject"):
            reason = ask("Reason (shown to the agent so it can redraft): ").strip()
            return ReviewResult("rejected", intents.reject(root, intent_id, reason or "no reason given"))
        if answer in ("q", "quit", ""):
            return ReviewResult("quit", intent)
        say(f"Didn't understand '{answer}'.")
