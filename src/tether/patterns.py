"""Pattern registry and ratchet: stop bad code from spreading.

Agents copy whatever the codebase already does, so one bad pattern that lands
becomes the template for the next hundred. The registry names approved and banned
patterns; the ratchet records how many instances of each banned pattern exist, and
that number may only go down.

  .tether/patterns.yaml   approved and banned patterns (reviewed like code)
  .tether/ratchet.json    committed count of each banned pattern
  .tether/AGENTS.md       generated context for agents: what to copy, what not to
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from tether import globs, gitutil
from tether.config import TETHER_DIR, tether_dir

ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
STATUSES = ("approved", "banned")
BINARY_SNIFF = 8000
PATTERNS_FILE = f"{TETHER_DIR}/patterns.yaml"
RATCHET_FILE = f"{TETHER_DIR}/ratchet.json"
CONTEXT_FILE = "AGENTS.md"


class RegistryError(Exception):
    pass


@dataclass(frozen=True)
class Pattern:
    id: str
    status: str
    regex: str | None = None
    paths: tuple[str, ...] = ()
    instead: str = ""
    example: str = ""
    reason: str = ""

    @property
    def banned(self) -> bool:
        return self.status == "banned"

    def applies_to(self, path: str) -> bool:
        if path.startswith(TETHER_DIR + "/"):
            return False  # tether's own files (including this registry) never count
        return not self.paths or globs.match_any(path, list(self.paths))

    def compiled(self) -> re.Pattern[str]:
        assert self.regex is not None
        return re.compile(self.regex)


@dataclass
class Registry:
    patterns: list[Pattern] = field(default_factory=list)

    @property
    def banned(self) -> list[Pattern]:
        return [p for p in self.patterns if p.banned]

    @property
    def approved(self) -> list[Pattern]:
        return [p for p in self.patterns if not p.banned]

    def get(self, pattern_id: str) -> Pattern | None:
        return next((p for p in self.patterns if p.id == pattern_id), None)


# loading -------------------------------------------------------------------

def parse(text: str | None) -> Registry:
    data = yaml.safe_load(text or "") or {}
    if not isinstance(data, dict):
        raise RegistryError("patterns.yaml must be a mapping with a 'patterns' list")
    raw = data.get("patterns") or []
    if not isinstance(raw, list):
        raise RegistryError("'patterns' must be a list")
    seen: set[str] = set()
    patterns: list[Pattern] = []
    for i, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise RegistryError(f"pattern #{i + 1} must be a mapping")
        pid = str(entry.get("id") or "")
        where = f"pattern '{pid or f'#{i + 1}'}'"
        if not ID_RE.match(pid):
            raise RegistryError(f"{where}: id is missing or has invalid characters")
        if pid in seen:
            raise RegistryError(f"{where}: duplicate id")
        seen.add(pid)
        status = str(entry.get("status") or "")
        if status not in STATUSES:
            raise RegistryError(f"{where}: status must be 'approved' or 'banned'")
        regex = entry.get("regex")
        if status == "banned" and not regex:
            raise RegistryError(f"{where}: banned patterns need a 'regex' to detect them")
        if regex:
            try:
                re.compile(str(regex))
            except re.error as exc:
                raise RegistryError(f"{where}: invalid regex ({exc})") from exc
        paths = entry.get("paths") or []
        if isinstance(paths, str):
            paths = [paths]
        patterns.append(Pattern(
            id=pid,
            status=status,
            regex=str(regex) if regex else None,
            paths=tuple(str(p) for p in paths),
            instead=str(entry.get("instead") or ""),
            example=str(entry.get("example") or ""),
            reason=str(entry.get("reason") or ""),
        ))
    return Registry(patterns)


def load(root: Path) -> Registry:
    path = tether_dir(root) / "patterns.yaml"
    return parse(path.read_text() if path.exists() else None)


def load_at(root: Path, sha: str) -> Registry:
    return parse(gitutil.read_at(root, sha, PATTERNS_FILE))


# scanning ------------------------------------------------------------------

@dataclass
class ScanResult:
    counts: dict[str, int]                      # pattern id -> matching lines
    by_file: dict[str, dict[str, int]]          # pattern id -> {path: matching lines}

    def files_with_banned(self) -> dict[str, list[str]]:
        """path -> banned pattern ids it contains."""
        out: dict[str, list[str]] = {}
        for pid, files in self.by_file.items():
            for path in files:
                out.setdefault(path, []).append(pid)
        return dict(sorted(out.items()))


def _decode(blob: bytes) -> str | None:
    if b"\0" in blob[:BINARY_SNIFF]:
        return None
    return blob.decode("utf-8", errors="replace")


def count_lines(pattern: Pattern, lines: list[str]) -> int:
    regex = pattern.compiled()
    return sum(1 for line in lines if regex.search(line))


def _scan(registry: Registry, files: dict[str, bytes]) -> ScanResult:
    counts = {p.id: 0 for p in registry.banned}
    by_file: dict[str, dict[str, int]] = {p.id: {} for p in registry.banned}
    for path, blob in files.items():
        relevant = [p for p in registry.banned if p.applies_to(path)]
        if not relevant:
            continue
        text = _decode(blob)
        if text is None:
            continue
        lines = text.splitlines()
        for p in relevant:
            n = count_lines(p, lines)
            if n:
                counts[p.id] += n
                by_file[p.id][path] = n
    return ScanResult(counts, by_file)


def _relevant_paths(registry: Registry, paths: list[str]) -> list[str]:
    return [path for path in paths if any(p.applies_to(path) for p in registry.banned)]


def scan_commit(root: Path, sha: str, registry: Registry) -> ScanResult:
    if not registry.banned:
        return ScanResult({}, {})
    paths = _relevant_paths(registry, gitutil.tree_files(root, sha))
    return _scan(registry, gitutil.read_blobs(root, sha, paths))


def _read_worktree(root: Path, registry: Registry, paths: list[str]) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for path in _relevant_paths(registry, paths):
        target = root / path
        if target.is_file():
            files[path] = target.read_bytes()
    return files


def scan_worktree(root: Path, registry: Registry) -> ScanResult:
    """Count banned patterns in tracked files (committed or staged), as they are on disk.

    Untracked files are left out so limits match what's actually in git; see
    `untracked_with_banned` for the files this skips.
    """
    if not registry.banned:
        return ScanResult({}, {})
    return _scan(registry, _read_worktree(root, registry, gitutil.tracked_files(root)))


def untracked_with_banned(root: Path, registry: Registry) -> dict[str, list[str]]:
    """Untracked files that contain banned patterns (not counted by scan_worktree)."""
    if not registry.banned:
        return {}
    files = _read_worktree(root, registry, gitutil.untracked_files(root))
    return _scan(registry, files).files_with_banned()


# per-commit violations ------------------------------------------------------

@dataclass(frozen=True)
class Violation:
    pattern: Pattern
    path: str
    added: int


def commit_violations(root: Path, sha: str, registry: Registry, files: list[str]) -> list[Violation]:
    """Banned patterns a commit adds on net.

    Lines removed elsewhere in the same commit cancel out, so moving code between
    files (or rewriting a line that already had the pattern) isn't a violation.
    """
    if not registry.banned:
        return []
    added: dict[str, dict[str, int]] = {p.id: {} for p in registry.banned}
    removed: dict[str, int] = {p.id: 0 for p in registry.banned}
    for path in files:
        relevant = [p for p in registry.banned if p.applies_to(path)]
        if not relevant:
            continue
        plus, minus = _patch_lines(root, sha, path)
        for p in relevant:
            a, r = count_lines(p, plus), count_lines(p, minus)
            if a:
                added[p.id][path] = a
            removed[p.id] += r
    out: list[Violation] = []
    for p in registry.banned:
        net = sum(added[p.id].values()) - removed[p.id]
        if net <= 0:
            continue
        for path, n in added[p.id].items():
            out.append(Violation(p, path, n))
    return out


def _patch_lines(root: Path, sha: str, path: str) -> tuple[list[str], list[str]]:
    plus: list[str] = []
    minus: list[str] = []
    for line in gitutil.file_patch(root, sha, path).splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            plus.append(line[1:])
        elif line.startswith("-") and not line.startswith("---"):
            minus.append(line[1:])
    return plus, minus


# ratchet -------------------------------------------------------------------

def parse_ratchet(text: str | None) -> dict[str, int]:
    if not text:
        return {}
    data = json.loads(text)
    counts = data.get("counts", {}) if isinstance(data, dict) else {}
    return {str(k): int(v) for k, v in counts.items()}


def load_ratchet(root: Path) -> dict[str, int]:
    path = tether_dir(root) / "ratchet.json"
    return parse_ratchet(path.read_text() if path.exists() else None)


def load_ratchet_at(root: Path, sha: str) -> dict[str, int]:
    return parse_ratchet(gitutil.read_at(root, sha, RATCHET_FILE))


def save_ratchet(root: Path, counts: dict[str, int]) -> None:
    path = tether_dir(root) / "ratchet.json"
    path.write_text(json.dumps({"counts": dict(sorted(counts.items()))}, indent=2) + "\n")


@dataclass
class RatchetUpdate:
    counts: dict[str, int]
    lowered: dict[str, tuple[int, int]]     # id -> (old, new)
    added: dict[str, int]                   # newly baselined patterns
    refused: dict[str, tuple[int, int]]     # id -> (limit, current) where current > limit
    dropped: list[str]                      # ids no longer banned


def plan_update(registry: Registry, current: dict[str, int], ratchet: dict[str, int]) -> RatchetUpdate:
    banned_ids = {p.id for p in registry.banned}
    counts: dict[str, int] = {}
    lowered: dict[str, tuple[int, int]] = {}
    added: dict[str, int] = {}
    refused: dict[str, tuple[int, int]] = {}
    for pid in sorted(banned_ids):
        now_count = current.get(pid, 0)
        if pid not in ratchet:
            counts[pid] = now_count
            added[pid] = now_count
        elif now_count < ratchet[pid]:
            counts[pid] = now_count
            lowered[pid] = (ratchet[pid], now_count)
        else:
            counts[pid] = ratchet[pid]
            if now_count > ratchet[pid]:
                refused[pid] = (ratchet[pid], now_count)
    dropped = sorted(set(ratchet) - banned_ids)
    return RatchetUpdate(counts, lowered, added, refused, dropped)


@dataclass
class RatchetCheck:
    reasons: list[str]
    notes: list[str]


def check_push(root: Path, tip: str, base: str | None) -> RatchetCheck:
    """Compare the pushed tip against the ratchet the remote already has.

    `base` is the remote's current commit for this ref (None for a new branch).
    The baseline ratchet and registry come from `base` when there is one, so a
    pushed commit can't raise its own limit or quietly unban a pattern.
    """
    reasons: list[str] = []
    notes: list[str] = []
    try:
        registry = load_at(root, tip)
        base_registry = load_at(root, base) if base else registry
    except RegistryError as exc:
        return RatchetCheck([f"patterns.yaml is invalid at {tip[:8]}: {exc}"], [])
    tip_ratchet = load_ratchet_at(root, tip)
    base_ratchet = load_ratchet_at(root, base) if base else tip_ratchet

    for p in base_registry.banned:
        current = registry.get(p.id)
        if current is None or not current.banned:
            reasons.append(f"banned pattern '{p.id}' was removed or unbanned in patterns.yaml")

    for pid, limit in base_ratchet.items():
        if pid in tip_ratchet and tip_ratchet[pid] > limit:
            reasons.append(f"ratchet.json raises the limit for '{pid}' from {limit} to {tip_ratchet[pid]}")

    if not registry.banned:
        return RatchetCheck(reasons, notes)
    counts = scan_commit(root, tip, registry).counts
    for p in registry.banned:
        limit = base_ratchet.get(p.id, tip_ratchet.get(p.id))
        if limit is None:
            notes.append(f"'{p.id}' has no ratchet baseline yet; run `tether ratchet --update`")
            continue
        if counts[p.id] > limit:
            reasons.append(f"'{p.id}' count is {counts[p.id]}, above the ratchet limit of {limit}")
    return RatchetCheck(reasons, notes)


# agent context ---------------------------------------------------------------

def render_context(registry: Registry, scan: ScanResult) -> str:
    lines = [
        "# Agent guide (generated by tether)",
        "",
        "<!-- Generated by `tether context`. Edit .tether/patterns.yaml instead of this file. -->",
        "",
        "## Before you write code",
        "",
        "Every change needs an approved intent. Draft one with `tether intent draft`,",
        "then stop and wait for a human to approve it. Stay inside its scope.",
        "",
    ]
    if registry.approved:
        lines += ["## Approved patterns: copy these", ""]
        for p in registry.approved:
            line = f"- **{p.id}**"
            if p.example:
                line += f": follow `{p.example}`"
            if p.reason:
                line += f". {p.reason}"
            lines.append(line)
        lines.append("")
    if registry.banned:
        lines += ["## Banned patterns: never add these", ""]
        for p in registry.banned:
            line = f"- **{p.id}**"
            if p.instead:
                line += f": {p.instead}"
            if p.example:
                line += f" (see `{p.example}`)"
            if p.reason:
                line += f". Why: {p.reason}"
            lines.append(line)
        lines.append("")
        files = scan.files_with_banned()
        lines += ["## Don't copy from these files", ""]
        if files:
            lines.append(
                "They still contain banned patterns. Use the approved examples above instead."
            )
            lines.append("")
            for path, ids in files.items():
                lines.append(f"- `{path}` ({', '.join(ids)})")
        else:
            lines.append("None. No file contains a banned pattern.")
        lines.append("")
    return "\n".join(lines)


def write_context(root: Path, registry: Registry, scan: ScanResult) -> Path:
    path = tether_dir(root) / CONTEXT_FILE
    path.write_text(render_context(registry, scan))
    return path
