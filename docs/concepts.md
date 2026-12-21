# Concepts

tether has five ideas: **intents**, **drift**, the **push gate**, **patterns and
the ratchet**, and **overrides**. This page explains each, and exactly what tether
checks. Everything here is deterministic: no model calls.

## Intents

An intent is a short, structured description of one change, written and approved
before the code exists. It lives in `.tether/intents/<id>.yaml` and is committed
with the code.

```yaml
id: int_retry
goal: Add retry with backoff to the webhook sender
scope:                       # what the change may touch
  - src/webhooks/sender.py
  - tests/test_sender.py
non_goals:                   # what it must not do
  - No new dependencies
  - No changes to billing
constraints:                 # limits worth checking
  - At most 3 attempts
acceptance:                  # how you'll know it's done
  - Retries only on 5xx responses
  - Gives up after 3 attempts
```

| Field | Required to approve | Checked by tether today |
|---|---|---|
| `goal` | yes | no (read by people and, later, by a model) |
| `scope` | yes | **yes**: every changed file must match an entry |
| `non_goals` | no | only "no new dependencies"; other text needs a model (planned) |
| `constraints` | no | no (planned) |
| `acceptance` | yes | no (planned) |

### Scope entries

- `src/webhooks/sender.py`: that file.
- `src/webhooks/` or `src/webhooks`: that folder and everything under it.
- Globs: `*` stays within one folder, `**` spans any number of folders,
  including none. `src/**/*.py` matches `src/a.py` and `src/x/y/a.py`;
  `src/*.py` matches only `src/a.py`.

### Lifecycle

```
draft ──review/approve──▶ locked
  │  ▲
  │  └── redraft (same id) ──┐
  └──reject──▶ rejected ─────┘
```

- **draft**: freely editable. `tether intent draft` with the same id replaces it.
- **locked**: approved. tether stores two sha256 hashes: `hash`, over the
  content fields (`goal`, `scope`, `non_goals`, `constraints`, `acceptance`), and
  `approval_hash`, over `hash` plus `approved_by`, `approved_at` and
  `approved_via`. A locked intent can't be redrafted. If anyone edits the content
  or the approval details, or removes a hash, `tether intent list` shows
  `TAMPERED` and every commit using it fails the push gate. To change a locked
  intent, draft a new one with a new id. The hashes catch edits, not forgery:
  someone who recomputes them can still change the file, but not without the
  change showing in git.
- **rejected**: a reviewer said no, with a reason the agent can read
  (`tether intent show <id>`). Redraft it to try again.

### Approval

`tether intent review <id>` is the approval step. It shows the intent in plain
language, then lists weak spots:

- a scope that's a whole top-level folder, or the whole repo (`.`, `**`)
- more than 8 scope entries
- no non-goals
- acceptance checks too vague to verify (for example "works correctly")
- a very short goal
- no constraints (information only)

Then it asks **approve / edit / reject / quit**. Edit opens `$VISUAL`, `$EDITOR`
or `vi`. Approve locks the intent and makes it the active intent on your branch.
An intent with no goal, scope or acceptance can't be approved at all.

**Approving needs a person at a terminal.** If there's no terminal (a script, or
an agent's shell), `review` prints the intent and its weak spots and stops, and
`approve` refuses. A script can pass `tether intent approve <id> --non-interactive`;
the intent then records `approved_via: non-interactive`, and `tether intent list`
marks it `locked*`.

The terminal check is a speed bump, not a guarantee. A program can fake a
terminal (for example `script -q /dev/null tether intent approve <id>`), and the
intent then records `approved_via: terminal`. What tether does guarantee is that
approvals are visible: the intent file, with who approved it, when and how, is
committed, and the approval details are hashed like the content, so editing them
by hand makes the intent `TAMPERED`.

### The active intent

Each branch has one active intent, stored locally. The `commit-msg` hook adds it
to every commit as a trailer:

```
Retry webhook sends on 5xx

Intent-Id: int_retry
```

`tether intent review` sets it on approval. To change it, run
`tether intent use <id>`. `tether intent approve` also makes the intent active;
pass `--no-use` to either command to skip that. A new branch
starts with no active intent, so set one there too.

## Drift

After every commit, the `post-commit` hook checks it against its intent and
prints a one-line summary when there are findings. `tether check <commit or A..B>`
does the same on demand.

### Findings

| Finding | Severity | When |
|---|---|---|
| `missing_intent` | high | no `Intent-Id` trailer |
| `unknown_intent` | high | the trailer names an intent that doesn't exist |
| `unapproved_intent` | high | the intent is a draft or rejected |
| `intent_tampered` | high | the locked intent was edited |
| `out_of_scope` | medium | a changed file matches no scope entry |
| `new_dependency` | high if the intent's non-goals or constraints mention dependencies, otherwise medium | a name appears in the added lines of a dependency file but not in its removed lines |
| `pattern_violation` | high | the commit adds a banned pattern on net (see below) |
| `registry_invalid` | medium | `.tether/patterns.yaml` can't be parsed at that commit |

Dependency files checked: `requirements*.txt`, `constraints.txt`,
`pyproject.toml`, `package.json`, `go.mod`, `Cargo.toml`. A version bump
(`requests==2.31.0` to `requests==2.32.3`) isn't a new dependency, because the
name appears on both sides of the diff.

### The score

Each commit gets a scope drift score from 0.0 (matches the intent) to 1.0:

```
score = min(1.0, files outside scope / files changed + 0.25 × new dependencies)
```

A missing, unknown, unapproved or tampered intent scores 1.0. Pattern violations
are separate findings and don't change the score.

### What's exempt

- Changes under `.tether/` never count. A commit that only changes `.tether/`
  needs no intent.
- Merge commits score 0 with no findings. The commits being merged were already
  checked.

`tether status` lists open findings; `tether resolve <id>` closes one once
you've handled it.

## The push gate

The `pre-push` hook re-checks every commit you're pushing that the remote doesn't
have yet, then blocks the push if any of these hold:

| Rule | Setting that turns it off |
|---|---|
| A commit has no `Intent-Id` | `require_intent: false` |
| A commit's intent is tampered, unknown or not locked | (always on) |
| A commit adds a dependency | `block_on_dependencies: false` |
| A commit adds a banned pattern | `block_on_patterns: false` |
| A commit's drift is above `scope_threshold` (default 0.2) | raise `scope_threshold` |
| A banned pattern's count is above its ratchet limit | (always on) |
| The push raises a ratchet limit | (always on) |
| The push removes or unbans a banned pattern | (always on) |

Settings live in `.tether/config.yaml`. Only branch pushes are checked; pushing
tags or notes isn't.

Because every commit is checked, fix a bad commit itself (`git commit --amend`,
or an interactive rebase). A fix in a later commit doesn't clear the earlier one.

## Patterns and the ratchet

Agents copy whatever the codebase already does. The registry,
`.tether/patterns.yaml`, says which patterns to copy and which to stop:

```yaml
patterns:
  - id: no-print
    status: banned
    regex: '^\s*print\('      # Python regex, matched against each line
    paths: ["src/**/*.py"]     # optional; default is every file
    instead: "Use log() from src/log.py"
    example: src/log.py
    reason: "print() output is lost in production"
  - id: structured-logging
    status: approved
    example: src/log.py
```

- **Per commit:** a commit that adds a banned pattern on net gets a
  `pattern_violation`. Lines removed elsewhere in the same commit cancel added
  ones, so moving or renaming legacy code isn't a violation.
- **The ratchet:** `.tether/ratchet.json` holds the allowed count of each banned
  pattern. `tether ratchet --update` sets a new pattern's limit to today's count
  and lowers limits after cleanup. It never raises one.
- **At push:** tether counts banned patterns at the commit being pushed and
  compares them with the limits **the remote already has**. A push can't loosen
  its own rules: raising a limit or unbanning a pattern in the same push is
  blocked.
- **Counts cover tracked files only** (committed, or staged with `git add`), so
  limits match what's in git. `tether ratchet` and `tether patterns scan` list
  untracked files that contain banned patterns.
- **Agent guide:** `tether context` writes `.tether/AGENTS.md` with the approved
  examples, the banned patterns and their alternatives, and a "don't copy from
  these files" list of files that still contain banned patterns.

## Overrides

`TETHER_OVERRIDE="reason" git push` lets a blocked push through. tether records:

- in `.tether/tether.db` (local), and
- as a git note on **every commit in that push**, under `refs/notes/tether`,
  pushed to the same remote.

Each note line is JSON:
`{"at": "2026-12-17T19:03:19+00:00", "by": "Alex Dev", "commits": 3, "reason": "httpx needed for the async client, agreed with Sam", "type": "override"}`.
`git log --notes=tether` shows them next to each commit.
`by` is your git `user.name`.

`tether overrides` lists the overrides you have; `--fetch` gets everyone's from
the remote first. When two people push notes at once, tether merges them before
pushing. `share_overrides: false` keeps them local.

## Where things live

| Path | In git? | What |
|---|---|---|
| `.tether/intents/*.yaml` | yes | intents |
| `.tether/config.yaml` | yes | push-gate settings |
| `.tether/patterns.yaml`, `ratchet.json` | yes | registry and limits |
| `.tether/AGENTS.md` | yes | generated agent guide |
| `.tether/owners.yaml` | yes | placeholder for owner digests (not used yet) |
| `.tether/tether.db` | no | your active intents, reports, findings, overrides |
| `refs/notes/tether` | yes (separate ref) | shared override log |
| `.git/hooks/commit-msg`, `post-commit`, `pre-push` | no | installed by `tether init` |
| `.claude/skills/tether-intent/SKILL.md` | yes | Claude Code skill |

## Limits

- Hooks run locally, so `git push --no-verify` skips them. The Claude Code skill
  blocks that flag for the agent, but a person can still use it. A CI mode is
  planned.
- `--non-interactive` approvals are recorded, not prevented, and a faked
  terminal isn't detected. Approval is made visible (committed files, hashed
  details), not impossible. See DESIGN.md, "What actually enforces approval
  today".
- The Claude Code skill's tool rules match command text. Claude Code documents
  them as not a security boundary: `bash -c '…'` or a full path gets around
  them.
- Free-text non-goals, constraints and acceptance checks aren't verified yet.
  Behavior drift (a second model comparing the diff with the intent) is planned.
