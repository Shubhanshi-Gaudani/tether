"""Scope drift: did a commit stay inside what its intent allowed?

Scope drift is deterministic only (no model calls):
  * files changed outside the intent's scope
  * new dependencies added to common manifests
  * missing, unapproved or tampered intents

Score: 0.0 means the commit matches its intent, 1.0 means unrelated or unknown.
  score = min(1, out_of_scope_files / files_changed + 0.25 * new_dependencies)
Commits with a missing, unapproved or tampered intent score 1.0.
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from tether import gitutil, intents
from tether.config import TETHER_DIR
from tether.store import Finding, Store

GLOB_CHARS = set("*?[")
DEPENDENCY_PENALTY = 0.25

# Regexes over added lines (+) of a unified diff, per manifest type.
_REQ_LINE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.\-\[\]]*)\s*([<>=!~;@ ].*)?$")
_PYPROJECT_DEP = re.compile(r"^\s*['\"]([A-Za-z0-9][A-Za-z0-9_.\-\[\]]*)\s*([<>=!~;@ ][^'\"]*)?['\"],?\s*$")
_POETRY_DEP = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9_.\-]*)\s*=\s*['\"{]")
_PACKAGE_JSON_DEP = re.compile(r"^\s*\"(@?[A-Za-z0-9][\w.\-/]*)\"\s*:\s*\"[\^~><=*\dlw]")
_GO_REQUIRE = re.compile(r"^\s*(?:require\s+)?([a-z0-9.\-]+\.[a-z]{2,}/\S+)\s+v\d")
_CARGO_DEP = re.compile(r"^\s*([A-Za-z0-9_\-]+)\s*=\s*(['\"{])")

_PACKAGE_JSON_NON_DEPS = {
    "name", "version", "description", "main", "module", "types", "license", "private",
    "type", "author", "homepage", "repository", "engines", "packageManager",
}


@dataclass
class CommitReport:
    sha: str
    subject: str
    intent_id: str | None
    files: list[str]
    score: float
    findings: list[Finding] = field(default_factory=list)


def in_scope(path: str, scope: list[str]) -> bool:
    for entry in scope:
        entry = entry.strip()
        if not entry:
            continue
        if any(ch in entry for ch in GLOB_CHARS):
            if fnmatch.fnmatchcase(path, entry) or PurePosixPath(path).match(entry):
                return True
            continue
        normalized = entry.rstrip("/")
        if path == normalized or path.startswith(normalized + "/"):
            return True
    return False


def _added_lines(patch: str) -> list[str]:
    return [
        line[1:]
        for line in patch.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]


def added_dependencies(root: Path, sha: str, path: str) -> list[str]:
    name = PurePosixPath(path).name
    lines = _added_lines(gitutil.file_patch(root, sha, path))
    deps: list[str] = []
    if re.match(r"requirements.*\.txt$", name) or name == "constraints.txt":
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", "-")):
                continue
            m = _REQ_LINE.match(stripped)
            if m:
                deps.append(m.group(1))
    elif name == "pyproject.toml":
        for line in lines:
            m = _PYPROJECT_DEP.match(line) or _POETRY_DEP.match(line)
            if m and m.group(1).lower() not in {"python", "name", "version", "requires-python"}:
                deps.append(m.group(1))
    elif name == "package.json":
        for line in lines:
            m = _PACKAGE_JSON_DEP.match(line)
            if m and m.group(1) not in _PACKAGE_JSON_NON_DEPS:
                deps.append(m.group(1))
    elif name == "go.mod":
        for line in lines:
            m = _GO_REQUIRE.match(line)
            if m:
                deps.append(m.group(1))
    elif name == "Cargo.toml":
        for line in lines:
            m = _CARGO_DEP.match(line)
            if m and m.group(1) not in {"name", "version", "edition", "authors", "license"}:
                deps.append(m.group(1))
    return deps


def _mentions_dependencies(intent: intents.Intent) -> bool:
    text = " ".join(intent.non_goals + intent.constraints).lower()
    return "dependenc" in text or "deps" in text


def analyze_commit(root: Path, sha: str) -> CommitReport:
    # tether's own metadata (intents, registry, config) never counts as drift.
    all_files = gitutil.changed_files(root, sha)
    files = [f for f in all_files if not f.startswith(TETHER_DIR + "/")]
    subject = gitutil.commit_subject(root, sha)
    intent_id = gitutil.intent_trailer(root, sha)

    if all_files and not files:
        # Only tether metadata changed (setup, new intents): nothing to measure.
        return CommitReport(sha, subject, intent_id, files, 0.0)
    if intent_id is None:
        return CommitReport(
            sha, subject, None, files, 1.0,
            [Finding("missing_intent", "high", "commit has no Intent-Id trailer")],
        )
    try:
        intent = intents.load(root, intent_id)
    except intents.IntentTampered as exc:
        return CommitReport(sha, subject, intent_id, files, 1.0, [Finding("intent_tampered", "high", str(exc))])
    except intents.IntentError as exc:
        return CommitReport(sha, subject, intent_id, files, 1.0, [Finding("unknown_intent", "high", str(exc))])
    if not intent.locked:
        return CommitReport(
            sha, subject, intent_id, files, 1.0,
            [Finding("unapproved_intent", "high", f"intent {intent_id} was never approved and locked")],
        )

    findings: list[Finding] = []
    out_of_scope = [f for f in files if not in_scope(f, intent.scope)]
    for path in out_of_scope:
        findings.append(Finding("out_of_scope", "medium", "file is outside the intent's scope", path))

    dep_count = 0
    dep_severity = "high" if _mentions_dependencies(intent) else "medium"
    for path in files:
        for dep in added_dependencies(root, sha, path):
            dep_count += 1
            findings.append(
                Finding("new_dependency", dep_severity, f"adds dependency '{dep}'", path)
            )

    ratio = len(out_of_scope) / len(files) if files else 0.0
    score = min(1.0, ratio + DEPENDENCY_PENALTY * dep_count)
    return CommitReport(sha, subject, intent_id, files, round(score, 3), findings)


def check(root: Path, store: Store, commits: list[str]) -> list[CommitReport]:
    reports = []
    for sha in commits:
        report = analyze_commit(root, sha)
        store.save_report(sha, report.intent_id, report.score, len(report.files), report.findings)
        reports.append(report)
    return reports
