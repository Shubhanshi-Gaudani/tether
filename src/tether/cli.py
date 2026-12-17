"""Command line interface for tether."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from tether import __version__, gitutil, hooks, intents, patterns, scope
from tether.config import (
    DEFAULT_CONFIG,
    OWNERS_STUB,
    PATTERNS_STUB,
    intents_dir,
    is_initialized,
    load_config,
    tether_dir,
)

GITIGNORE = "tether.db\ntether.db-*\n"


class CliError(Exception):
    pass


def _root() -> Path:
    try:
        return gitutil.repo_root(Path.cwd())
    except gitutil.GitError as exc:
        raise CliError(str(exc)) from exc


def _require_init(root: Path) -> None:
    if not is_initialized(root):
        raise CliError("tether isn't set up in this repo. Run `tether init` first.")


# init --------------------------------------------------------------------

def cmd_init(args: argparse.Namespace) -> int:
    root = _root()
    base = tether_dir(root)
    intents_dir(root).mkdir(parents=True, exist_ok=True)
    files = {
        "config.yaml": DEFAULT_CONFIG,
        "patterns.yaml": PATTERNS_STUB,
        "ratchet.json": '{\n  "counts": {}\n}\n',
        "owners.yaml": OWNERS_STUB,
        ".gitignore": GITIGNORE,
    }
    for name, content in files.items():
        path = base / name
        if not path.exists():
            path.write_text(content)
    hooks.open_store(root).close()
    if args.no_hooks:
        print(f"tether initialized in {base} (hooks not installed)")
        return 0
    try:
        result = hooks.install(root)
    except RuntimeError as exc:
        raise CliError(str(exc)) from exc
    print(f"tether initialized in {base}")
    print(f"  hooks installed: {', '.join(result.installed)}")
    for name in result.chained:
        print(f"  existing {name} hook kept as {name}{hooks.CHAINED_SUFFIX} and runs first")
    return 0


# intents -----------------------------------------------------------------

def cmd_intent_draft(args: argparse.Namespace) -> int:
    root = _root()
    _require_init(root)
    data: dict[str, object] = {}
    if args.file:
        text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text()
        loaded = yaml.safe_load(text) or {}
        if not isinstance(loaded, dict):
            raise CliError("intent file must be a YAML mapping")
        data.update(loaded)
    overrides = {
        "id": args.id,
        "goal": args.goal,
        "scope": args.scope,
        "non_goals": args.non_goal,
        "constraints": args.constraint,
        "acceptance": args.acceptance,
    }
    data.update({k: v for k, v in overrides.items() if v})
    data["status"] = "draft"
    for key in ("hash", "approved_by", "approved_at"):
        data.pop(key, None)
    try:
        intent = intents.from_dict(data)
        path = intents.save(root, intent)
    except intents.IntentError as exc:
        raise CliError(str(exc)) from exc
    print(f"drafted {intent.id} at {path.relative_to(root)}")
    questions = intent.clarifying_questions()
    if questions:
        print("before this can be approved:")
        for q in questions:
            print(f"  - {q}")
    else:
        print(f"review it, then run: tether intent approve {intent.id}")
    return 0


def cmd_intent_approve(args: argparse.Namespace) -> int:
    root = _root()
    _require_init(root)
    approver = args.by or gitutil.user_name(root)
    try:
        intent = intents.approve(root, args.id, approver)
    except intents.IntentError as exc:
        print(f"tether: {exc}", file=sys.stderr)
        return 2
    print(f"locked {intent.id} ({intent.hash}) approved by {intent.approved_by}")
    if args.use:
        with hooks.open_store(root) as store:
            store.set_active(gitutil.current_branch(root), intent.id)
        print(f"active intent for '{gitutil.current_branch(root)}' is now {intent.id}")
    return 0


def cmd_intent_show(args: argparse.Namespace) -> int:
    root = _root()
    _require_init(root)
    try:
        intent = intents.load(root, args.id)
    except intents.IntentError as exc:
        raise CliError(str(exc)) from exc
    print(yaml.safe_dump(intent.to_dict(), sort_keys=False), end="")
    return 0


def cmd_intent_list(args: argparse.Namespace) -> int:
    root = _root()
    _require_init(root)
    with hooks.open_store(root) as store:
        active = store.get_active(gitutil.current_branch(root))
    items = intents.list_all(root)
    if not items:
        print("no intents yet. Draft one with `tether intent draft`.")
        return 0
    for intent in items:
        status = intent.status
        if intent.locked and intent.hash != intent.compute_hash():
            status = "TAMPERED"
        marker = "*" if intent.id == active else " "
        print(f"{marker} {intent.id:<14} {status:<9} {intent.goal}")
    return 0


def cmd_intent_use(args: argparse.Namespace) -> int:
    root = _root()
    _require_init(root)
    try:
        intent = intents.load(root, args.id)
    except intents.IntentError as exc:
        raise CliError(str(exc)) from exc
    if not intent.locked:
        raise CliError(f"intent {intent.id} isn't approved yet. Run `tether intent approve {intent.id}`.")
    branch = gitutil.current_branch(root)
    with hooks.open_store(root) as store:
        store.set_active(branch, intent.id)
    print(f"active intent for '{branch}' is now {intent.id}")
    return 0


# check / status -----------------------------------------------------------

def _print_report(report: scope.CommitReport) -> None:
    label = report.intent_id or "no intent"
    print(f"{report.sha[:8]}  {report.subject}")
    print(f"  intent: {label}   files: {len(report.files)}   scope drift: {report.score:.2f}")
    for f in report.findings:
        where = f" {f.path}" if f.path else ""
        print(f"  [{f.severity}] {f.kind}:{where} {f.message}")


def cmd_check(args: argparse.Namespace) -> int:
    root = _root()
    _require_init(root)
    try:
        commits = gitutil.resolve_commits(root, args.range)
    except gitutil.GitError as exc:
        raise CliError(str(exc)) from exc
    if not commits:
        print("no commits in range")
        return 0
    with hooks.open_store(root) as store:
        reports = scope.check(root, store, commits)
    for report in reports:
        _print_report(report)
    config = load_config(root)
    worst = max(r.score for r in reports)
    return 1 if args.strict and worst > config.scope_threshold else 0


def cmd_status(args: argparse.Namespace) -> int:
    root = _root()
    _require_init(root)
    with hooks.open_store(root) as store:
        findings = store.open_findings()
        active = store.get_active(gitutil.current_branch(root))
    print(f"active intent: {active or 'none'}")
    if not findings:
        print("no open findings")
        return 0
    print(f"{len(findings)} open finding(s):")
    for f in findings:
        where = f" {f.path}" if f.path else ""
        print(f"  #{f.id} {f.commit_sha[:8]} [{f.severity}] {f.kind}:{where} {f.message}")
    return 0


def cmd_resolve(args: argparse.Namespace) -> int:
    root = _root()
    _require_init(root)
    with hooks.open_store(root) as store:
        ok = store.resolve_finding(args.finding_id)
    if not ok:
        raise CliError(f"no open finding #{args.finding_id}")
    print(f"resolved finding #{args.finding_id}")
    return 0


# patterns, ratchet and agent context -------------------------------------------

def _registry(root: Path) -> patterns.Registry:
    try:
        return patterns.load(root)
    except patterns.RegistryError as exc:
        raise CliError(f".tether/patterns.yaml: {exc}") from exc


def _note_untracked(root: Path, registry: patterns.Registry) -> None:
    skipped = patterns.untracked_with_banned(root, registry)
    if not skipped:
        return
    print(f"note: {len(skipped)} untracked file(s) contain banned patterns and weren't counted. "
          "`git add` them if they belong in the repo:")
    for path, ids in skipped.items():
        print(f"  {path} ({', '.join(ids)})")


def cmd_patterns_list(args: argparse.Namespace) -> int:
    root = _root()
    _require_init(root)
    registry = _registry(root)
    if not registry.patterns:
        print("no patterns yet. Add some to .tether/patterns.yaml (see the examples there).")
        return 0
    counts = patterns.scan_worktree(root, registry).counts
    ratchet = patterns.load_ratchet(root)
    for p in registry.patterns:
        if p.banned:
            limit = ratchet.get(p.id)
            limit_text = "no baseline" if limit is None else f"limit {limit}"
            print(f"  banned    {p.id:<22} {counts[p.id]:>4} now, {limit_text}")
        else:
            example = f"  example: {p.example}" if p.example else ""
            print(f"  approved  {p.id:<22}{example}")
    return 0


def cmd_patterns_scan(args: argparse.Namespace) -> int:
    root = _root()
    _require_init(root)
    registry = _registry(root)
    if not registry.banned:
        print("no banned patterns to scan for")
        return 0
    result = patterns.scan_worktree(root, registry)
    for p in registry.banned:
        files = result.by_file[p.id]
        print(f"{p.id}: {result.counts[p.id]} line(s) in {len(files)} file(s)")
        for path, n in sorted(files.items(), key=lambda kv: (-kv[1], kv[0])):
            print(f"  {n:>4}  {path}")
    _note_untracked(root, registry)
    return 0


def cmd_ratchet(args: argparse.Namespace) -> int:
    root = _root()
    _require_init(root)
    registry = _registry(root)
    current = patterns.scan_worktree(root, registry).counts
    ratchet = patterns.load_ratchet(root)
    plan = patterns.plan_update(registry, current, ratchet)
    for pid in sorted(plan.counts):
        limit = ratchet.get(pid)
        now = current.get(pid, 0)
        state = "over limit" if limit is not None and now > limit else "ok"
        limit_text = "none" if limit is None else str(limit)
        print(f"  {pid:<22} now {now:>4}   limit {limit_text:>4}   {state}")
    _note_untracked(root, registry)
    if not args.update:
        if plan.added or plan.lowered or plan.dropped:
            print("run `tether ratchet --update` to record the new limits")
        return 1 if plan.refused else 0
    for pid, n in plan.added.items():
        print(f"baselined {pid} at {n}")
    for pid, (old, new) in plan.lowered.items():
        print(f"lowered {pid}: {old} -> {new}")
    for pid in plan.dropped:
        print(f"dropped {pid} (no longer banned)")
    for pid, (limit, now) in plan.refused.items():
        print(f"refused to raise {pid}: {now} is above the limit of {limit}. Remove the new instances instead.")
    patterns.save_ratchet(root, plan.counts)
    print("wrote .tether/ratchet.json. Commit it so the new limits apply to everyone.")
    return 1 if plan.refused else 0


def cmd_context(args: argparse.Namespace) -> int:
    root = _root()
    _require_init(root)
    registry = _registry(root)
    scan = patterns.scan_worktree(root, registry)
    path = patterns.write_context(root, registry, scan)
    files = len(scan.files_with_banned())
    print(f"wrote {path.relative_to(root)} ({len(registry.approved)} approved, "
          f"{len(registry.banned)} banned, {files} file(s) marked don't-copy)")
    print("point your agent at it, for example from CLAUDE.md or AGENTS.md: "
          "\"Read .tether/AGENTS.md before writing code.\"")
    return 0


# hooks (called by the installed git hooks) ---------------------------------

def cmd_hook(args: argparse.Namespace) -> int:
    root = _root()
    if not is_initialized(root):
        return 0
    with hooks.open_store(root) as store:
        if args.name == "commit-msg":
            return hooks.commit_msg(root, store, Path(args.args[0]))
        if args.name == "post-commit":
            return hooks.post_commit(root, store)
        if args.name == "pre-push":
            return hooks.pre_push(root, store, load_config(root), sys.stdin.read())
    raise CliError(f"unknown hook {args.name}")


# parser ------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tether", description="Keep agent-written code tethered to human intent."
    )
    parser.add_argument("--version", action="version", version=f"tether {__version__}")
    sub = parser.add_subparsers(
        dest="command", required=True,
        metavar="{init,intent,check,status,resolve,patterns,ratchet,context}",
    )

    p = sub.add_parser("init", help="set up .tether/ and install git hooks")
    p.add_argument("--no-hooks", action="store_true", help="don't install git hooks")
    p.set_defaults(func=cmd_init)

    intent = sub.add_parser("intent", help="draft, approve and manage intents")
    isub = intent.add_subparsers(dest="intent_command", required=True)

    p = isub.add_parser("draft", help="draft an intent from flags or a YAML file")
    p.add_argument("--id")
    p.add_argument("--goal")
    p.add_argument("--scope", action="append", help="path, directory/ or glob (repeatable)")
    p.add_argument("--non-goal", action="append")
    p.add_argument("--constraint", action="append")
    p.add_argument("--acceptance", action="append")
    p.add_argument("--file", "-f", help="YAML file with intent fields, or - for stdin")
    p.set_defaults(func=cmd_intent_draft)

    p = isub.add_parser("approve", help="validate and lock an intent")
    p.add_argument("id")
    p.add_argument("--by", help="approver name (defaults to git user.name)")
    p.add_argument("--use", action="store_true", help="also make it the active intent")
    p.set_defaults(func=cmd_intent_approve)

    p = isub.add_parser("show", help="print an intent")
    p.add_argument("id")
    p.set_defaults(func=cmd_intent_show)

    p = isub.add_parser("list", help="list intents (* = active on this branch)")
    p.set_defaults(func=cmd_intent_list)

    p = isub.add_parser("use", help="set the active intent for this branch")
    p.add_argument("id")
    p.set_defaults(func=cmd_intent_use)

    p = sub.add_parser("check", help="measure scope drift for a commit or range")
    p.add_argument("range", nargs="?", default="HEAD", help="commit or A..B range (default HEAD)")
    p.add_argument("--strict", action="store_true", help="exit 1 if drift is above threshold")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("status", help="show open findings")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("resolve", help="mark a finding resolved")
    p.add_argument("finding_id", type=int)
    p.set_defaults(func=cmd_resolve)

    pat = sub.add_parser("patterns", help="list or scan the pattern registry")
    psub = pat.add_subparsers(dest="patterns_command", required=True)
    p = psub.add_parser("list", help="show approved and banned patterns with counts")
    p.set_defaults(func=cmd_patterns_list)
    p = psub.add_parser("scan", help="show where banned patterns appear")
    p.set_defaults(func=cmd_patterns_scan)

    p = sub.add_parser("ratchet", help="compare banned-pattern counts with their limits")
    p.add_argument("--update", action="store_true",
                   help="record new baselines and lower limits (never raises them)")
    p.set_defaults(func=cmd_ratchet)

    p = sub.add_parser("context", help="write .tether/AGENTS.md for coding agents")
    p.set_defaults(func=cmd_context)

    p = sub.add_parser("hook")  # internal: called by installed git hooks
    p.add_argument("name", choices=hooks.HOOK_NAMES)
    p.add_argument("args", nargs="*")
    p.set_defaults(func=cmd_hook)
    sub._choices_actions = [a for a in sub._choices_actions if a.dest != "hook"]
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except CliError as exc:
        print(f"tether: {exc}", file=sys.stderr)
        return 1
