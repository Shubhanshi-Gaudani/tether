# tether design

## Problem

Agents make code cheap to write, so review becomes the bottleneck. Teams respond by
approving on reflex, letting bots review bots, or skipping review and relying on
rollback. Two things get lost:

1. **The link between intent and code.** Nobody checks that the change does what
   was asked, and only that.
2. **Codebase hygiene.** Agents copy whatever patterns already exist. One bad
   pattern that lands gets copied by every later agent.

tether treats **intent → code drift** as a number measured on every change, and
tries to keep it as small as possible in two ways: make the intent precise before
code exists, and stop bad patterns from spreading after.

## Principles

- **Humans approve intent, not diffs.** Judgment goes in before code (a short,
  checkable intent) and at the end (evidence that it was met).
- **The judge is independent of the author.** No agent grades its own work or edits
  the check that judges it. Model-based checks use a different model from the one
  that wrote the code, and never see the author's reasoning.
- **Deterministic first.** Cheap checks (scope, ratchet, lint) do most of the
  blocking. Model checks add signal on top and only post high-confidence findings,
  because a noisy reviewer gets ignored.
- **Local-first.** Git hooks plus SQLite, as in roborev and agentsview. CI mode later.
- **Measure outcomes, not volume.** PR count is not a goal.

## Per-change flow

```
prompt → agent drafts intent → human approves (locked, hashed)
       → agent codes, reading the pattern registry
       → commit-msg: Intent-Id trailer
       → post-commit: drift check (background, fail-open)
       → pre-push: gate on drift, ratchet, missing intent (override recorded)
```

## Components

### 1. Intent lock (implemented)

- YAML in `.tether/intents/<id>.yaml`: `id, goal, scope, non_goals, constraints,
  acceptance`, plus `status, hash, approved_by, approved_at` once locked.
- The hash is sha256 over canonical JSON of the content fields. A locked intent
  whose content no longer matches its hash is `TAMPERED`, and every commit tied to
  it scores 1.0.
- Approval refuses vague intents (no goal, scope or acceptance) and prints
  clarifying questions. Narrowing the request is the cheapest place to cut drift.
- **Review (implemented):** `tether intent review` shows the intent in plain
  language, flags weak spots (whole-folder or whole-repo scope, no non-goals,
  vague acceptance checks), and loops approve / edit / reject. A rejected intent
  keeps its reason so the agent can redraft.
- **Approval hash (implemented):** locking also hashes the content hash together
  with `approved_by`, `approved_at` and `approved_via`. Editing any of them, or
  deleting the hash, makes the intent `TAMPERED`, the same as editing the content.
  Both hashes catch edits, not forgery: anyone who can run Python can recompute
  them. What a forger can't hide is the change to `.tether/intents/` in the diff.
- **Terminal check (implemented, a speed bump):** `approve` and interactive
  `review` refuse to run without a terminal, unless `--non-interactive` is
  passed, which is recorded as `approved_via: non-interactive` and shown as
  `locked*`. This stops an agent from approving by accident. It does **not** stop
  one that tries: `script -q /dev/null tether intent approve X` (or `expect`, or
  a Python pty) fakes a terminal, and the intent then records
  `approved_via: terminal`. Don't read `approved_via` as proof that a person
  approved.
- One active intent per branch (in SQLite, local to the developer).
- **Agent skill (implemented for Claude Code, also a speed bump):**
  `tether skill install` writes `/tether-intent`. It drafts the intent, runs
  `review` to see weak spots, and stops for approval. Its `disallowed-tools` deny
  approving, switching the active intent, overrides, `--no-verify`, and the
  common terminal fakers (`script`, `expect`, `unbuffer`) while it runs. These are
  Claude Code Bash rules, which match the command text Claude writes. Claude
  Code's own docs say they aren't a security boundary: they don't match
  `bash -c '…'`, a full path such as `/path/to/venv/bin/tether`, or
  `python -m tether`. They stop the obvious form and make a workaround
  deliberate and visible in the transcript. A Codex equivalent and pre-filling
  intents from agentsview sessions are planned.

**What actually enforces approval today:** nothing local can, because the agent
runs with your permissions on your machine. tether's job is to make self-approval
visible rather than impossible: intent files are committed, so every approval,
and any edit to one, shows up in the diff and in code review, and the hashes make
hand edits stand out. Making approval impossible to fake needs a step the agent
can't reach: approving in a pull request review on the hosting service, or
signing approvals with a key that needs a person (a passphrase or hardware
prompt), checked in CI. Both are planned (see Status).

### 2. Four drift scores

Each score is 0.0 to 1.0 with findings attached.

| Score | Method | Model? | Status |
|---|---|---|---|
| Scope | Files changed vs. `scope`; new dependencies vs. non-goals | No | Implemented |
| Patterns | New code matched against banned patterns (regex; AST via tree-sitter or `ast` later) | No | Implemented (regex) |
| Behavior | A different model reads only the diff, writes what it believes the change does, and compares that with `goal` + `acceptance` (back-translation, as in Meta's ARCTIC) | Yes | Planned |
| Extra work | Unrequested additions: new abstractions, config flags, refactors outside scope. Heuristics first, model confirms | Partly | Planned |

A commit's overall drift is a weighted combination, configurable per area.

### 3. Pattern registry and ratchet (implemented, regex detection)

- `.tether/patterns.yaml`: each entry has `id`, `status` (approved | banned),
  `regex` (Python syntax, matched per line; required for banned patterns), optional
  `paths` globs, `instead`, `example` (a good file to copy) and `reason`. AST
  queries are planned for patterns a regex can't express.
- `.tether/ratchet.json`: committed count of each banned pattern. **Counts may only
  go down.** `tether ratchet --update` baselines new patterns and lowers limits
  after cleanup, and refuses to raise them.
- **Per commit:** a commit that adds a banned pattern on net gets a high
  `pattern_violation` finding. Removed lines in the same commit cancel added ones,
  so moving code isn't a violation.
- **At push:** for each pushed ref, tether counts banned patterns at the tip and
  compares them with the ratchet and registry from the remote's current commit
  (or the tip itself for a new branch). It blocks if a count is above its limit,
  if `ratchet.json` raises a limit, or if a banned pattern was removed or unbanned.
  Taking the baseline from the remote means a push can't loosen its own rules;
  loosening them takes an override, which is recorded.
- **Don't-copy labels:** `tether context` writes `.tether/AGENTS.md` with approved
  examples, banned patterns and their alternatives, and the files that still
  contain banned patterns, so agents use the approved example instead of the
  nearest legacy file. This breaks the copy-the-nearest-code loop.
- **Learning (planned):** when the same kind of finding appears 3 or more times,
  tether proposes a registry entry, and `tether patterns review` accepts or rejects
  it. Clear-cut patterns graduate into lint rules: a correction should become a
  deterministic check, not another line of instructions.
- **Cleanup agent (later):** opens small PRs that remove banned patterns, lowering
  the ratchet.

### 4. Owner digest (planned)

- `.tether/owners.yaml` defines areas (paths + owners), like CODEOWNERS.
- `tether digest --since 7d` writes a markdown summary per area: intents completed,
  average drift, top findings, overrides, and new or retired patterns.
- Purpose: owners keep a mental model of their area without reading every diff.
  Later: comprehension spot-checks and per-area circuit breakers that tighten the
  threshold when drift or reverts rise.

## Goodhart protections

| Risk | Protection |
|---|---|
| Agent rewrites the intent to match its code | Intent locked and hashed before code; tamper → score 1.0 |
| Agent approves its own intent | Terminal check and skill rules stop the obvious ways; approval details are hashed; every approval is a committed file that shows in review. Not prevented: see "What actually enforces approval today" |
| Agent edits the check that judges it | Checks and registry live in `.tether/` and are reviewed as their own changes; the push gate takes the ratchet and registry from the remote, so a push can't raise a limit or unban a pattern without a recorded override |
| Same model writes and reviews | Reviewer model configured separately from the author; reviewer sees only intent + diff |
| Noisy findings get ignored | Deterministic checks block; model findings need high confidence; track the rejected-finding rate (target < 10%) |
| Overrides become routine | Every override records reason, who and which commits, as git notes pushed to the remote so the team sees them; the digest will report them |
| Registry bloat | Entries must earn their place through repeated findings; unused entries expire |

## Metrics tether optimizes

- Drift per change (down)
- Banned-pattern counts (only down)
- Share of intents refused as too vague (down over time)
- Repeated findings turned into lint rules (up)
- Rejected findings (low)
- Overrides per week (visible, low)

## Status

**Implemented:** intent review and lock, scope drift, hooks, SQLite store,
pattern registry and ratchet (regex detection), don't-copy context file,
overrides in git notes, Claude Code skill, tests.

**Planned, in rough order:**
1. Behavior and extra-work drift via a model adapter (author and reviewer models
   configured separately); cost limits (model checks only on medium/high-risk
   changes).
2. Owner digest, pattern learning, per-area thresholds.
3. Approvals an agent can't fake: approving intents through pull request review,
   or signing them with a key that needs a person, verified in CI. A CI mode so
   checks can't be skipped with `--no-verify`.

## Storage

`.tether/tether.db` (git-ignored) holds `active_intent`, `reports` (one per commit),
`findings` (open/resolved, with the pattern id as `rule`) and `overrides`.
Re-checking a commit replaces its report.

Overrides are also git notes under `refs/notes/tether`: one JSON line per override
on each commit it let through. They're pushed to the remote on override and merged
with `cat_sort_uniq` when two people push notes at once.

## Inspiration

- **roborev** (Wes McKinney): per-commit background review and an agent fix loop.
  It reviews against guidelines, not intent, and deliberately keeps findings out of
  later task intent.
- **agentsview**: local-first SQLite index of agent sessions, which is the raw
  record of intent. It doesn't link sessions to commits.
- tether joins the two: what was asked vs. what was written.
