"""Git hook installation and the logic each hook runs."""

from __future__ import annotations

import os
import shlex
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

from tether import gitutil, notes, patterns, scope
from tether.config import Config, db_path
from tether.store import Store, now

HOOK_NAMES = ("commit-msg", "post-commit", "pre-push")
MARKER = "# tether-managed hook"
CHAINED_SUFFIX = ".pre-tether"


def _script(name: str) -> str:
    python = shlex.quote(sys.executable)
    chained = f'"$(dirname "$0")/{name}{CHAINED_SUFFIX}"'
    if name == "pre-push":
        # pre-push receives refs on stdin; buffer it so both hooks can read it.
        body = (
            'input="$(cat)"\n'
            f'if [ -x {chained} ]; then printf "%s\\n" "$input" | {chained} "$@" || exit $?; fi\n'
            f'printf "%s\\n" "$input" | exec {python} -m tether hook {name} "$@"\n'
        )
    else:
        body = (
            f'if [ -x {chained} ]; then {chained} "$@" || exit $?; fi\n'
            f'exec {python} -m tether hook {name} "$@"\n'
        )
    return f"#!/bin/sh\n{MARKER}\n{body}"


@dataclass
class InstallResult:
    installed: list[str]
    chained: list[str]


def install(root: Path) -> InstallResult:
    directory = gitutil.hooks_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    installed: list[str] = []
    chained: list[str] = []
    for name in HOOK_NAMES:
        path = directory / name
        if path.exists() and MARKER not in path.read_text(errors="ignore"):
            backup = directory / f"{name}{CHAINED_SUFFIX}"
            if backup.exists():
                raise RuntimeError(
                    f"{path} exists and {backup} is already taken; merge them by hand, then re-run"
                )
            path.rename(backup)
            chained.append(name)
        path.write_text(_script(name))
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        installed.append(name)
    return InstallResult(installed, chained)


# hook bodies -------------------------------------------------------------

def commit_msg(root: Path, store: Store, message_file: Path) -> int:
    if gitutil.merge_in_progress(root):
        return 0  # merges are exempt from drift; their commits carry their own intents
    branch = gitutil.current_branch(root)
    intent_id = store.get_active(branch)
    if intent_id is None:
        print(
            f"tether: no active intent for branch '{branch}'. "
            "Run `tether intent use <id>` so commits are tied to an intent.",
            file=sys.stderr,
        )
        return 0
    text = message_file.read_text()
    if text and not text.endswith("\n"):
        # Without a final newline, interpret-trailers glues the trailer onto the
        # last line (git writes some messages, like merges, this way).
        message_file.write_text(text + "\n")
    gitutil.git(
        "interpret-trailers", "--in-place", "--if-exists", "doNothing",
        "--trailer", f"Intent-Id: {intent_id}", str(message_file),
        cwd=root,
    )
    return 0


def post_commit(root: Path, store: Store) -> int:
    try:
        sha = gitutil.resolve_commits(root, "HEAD")[0]
        report = scope.check(root, store, [sha])[0]
        if report.findings:
            print(
                f"tether: {len(report.findings)} finding(s) on {sha[:8]} "
                f"(scope drift {report.score:.2f}). Run `tether status`.",
                file=sys.stderr,
            )
    except Exception as exc:  # fail open: never break a commit
        print(f"tether: post-commit check skipped ({exc})", file=sys.stderr)
    return 0


@dataclass
class PushDecision:
    blocked: bool
    reasons: list[str]
    commits: list[str]
    notes: list[str]


@dataclass(frozen=True)
class PushRef:
    tip: str
    base: str | None  # the remote's current commit, None for a new branch


def _refs_for_push(stdin_text: str) -> list[PushRef]:
    refs: list[PushRef] = []
    for line in stdin_text.splitlines():
        parts = line.split()
        if len(parts) != 4:
            continue
        local_ref, local_sha, _remote_ref, remote_sha = parts
        if local_sha == gitutil.ZERO_SHA:
            continue  # branch deletion
        if not local_ref.startswith("refs/heads/"):
            continue  # tags and notes carry no new work to check
        refs.append(PushRef(local_sha, None if remote_sha == gitutil.ZERO_SHA else remote_sha))
    return refs


def _commits_for_push(root: Path, refs: list[PushRef]) -> list[str]:
    commits: list[str] = []
    for ref in refs:
        if ref.base is None:
            out = gitutil.git("rev-list", "--reverse", ref.tip, "--not", "--remotes", cwd=root)
        else:
            out = gitutil.git("rev-list", "--reverse", f"{ref.base}..{ref.tip}", cwd=root)
        for sha in out.split():
            if sha not in commits:
                commits.append(sha)
    return commits


def evaluate_push(
    root: Path, store: Store, config: Config, commits: list[str], refs: list[PushRef] | None = None
) -> PushDecision:
    reasons: list[str] = []
    notes: list[str] = []
    # Re-check every commit: reports cached at commit time can be stale (for
    # example, an intent file that wasn't in the working tree yet). Checks are
    # deterministic and fast, so the push gate always decides from fresh results.
    scope.check(root, store, commits)
    for sha in commits:
        score = store.report_score(sha) or 0.0
        findings = store.findings_for(sha)
        kinds = {f.kind for f in findings}
        short = sha[:8]
        if "missing_intent" in kinds:
            if config.require_intent:
                reasons.append(f"{short}: no Intent-Id trailer")
            continue
        bad_intent = [f for f in findings
                      if f.kind in {"intent_tampered", "unknown_intent", "unapproved_intent"}]
        if bad_intent:
            reasons.append(f"{short}: {bad_intent[0].message}")
            continue
        if config.block_on_dependencies and "new_dependency" in kinds:
            reasons.append(f"{short}: adds a dependency the intent didn't ask for")
        if config.block_on_patterns and "pattern_violation" in kinds:
            ids = sorted({f.rule for f in findings if f.kind == "pattern_violation" and f.rule})
            reasons.append(f"{short}: adds banned pattern(s): {', '.join(ids)}")
        if score > config.scope_threshold:
            reasons.append(
                f"{short}: scope drift {score:.2f} is above threshold {config.scope_threshold:.2f}"
            )
    for ref in refs or []:
        result = patterns.check_push(root, ref.tip, ref.base)
        reasons.extend(f"ratchet: {r}" for r in result.reasons)
        notes.extend(result.notes)
    return PushDecision(bool(reasons), reasons, commits, notes)


def pre_push(root: Path, store: Store, config: Config, stdin_text: str, remote: str | None = None) -> int:
    refs = _refs_for_push(stdin_text)
    commits = _commits_for_push(root, refs)
    decision = evaluate_push(root, store, config, commits, refs)
    for note in decision.notes:
        print(f"tether: note: {note}", file=sys.stderr)
    if not decision.blocked:
        return 0
    override = os.environ.get("TETHER_OVERRIDE", "").strip()
    if override:
        who, when = gitutil.user_name(root), now()
        store.record_override(decision.commits, override, who)
        notes.record(root, decision.commits, override, who, when)
        shared = bool(remote) and config.share_overrides and notes.share(root, remote)
        where = f"in git notes and shared with '{remote}'" if shared else "in git notes"
        print(f"tether: push allowed by override ({override}). Recorded {where}.", file=sys.stderr)
        return 0
    print("tether: push blocked:", file=sys.stderr)
    for reason in decision.reasons:
        print(f"  - {reason}", file=sys.stderr)
    print(
        "Fix the drift, or push with TETHER_OVERRIDE=\"<reason>\" to override (the reason is recorded).",
        file=sys.stderr,
    )
    return 1


def open_store(root: Path) -> Store:
    return Store(db_path(root))
