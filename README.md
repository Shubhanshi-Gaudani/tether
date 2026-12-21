# tether

Keep agent-written code tethered to human intent.

Coding agents now write most of the diff, and nobody reads every line. Review turns
into rubber-stamping, and bad patterns that slip through get copied by the next
agent. tether moves human judgment to where it's cheap and measurable:

1. **Approve intent, not diffs.** An agent drafts a short intent (goal, scope,
   non-goals, constraints, acceptance checks). You approve it, and tether locks it
   with a hash so it can't be quietly rewritten to match the code.
2. **Measure drift.** Every commit is tied to its intent with an `Intent-Id:`
   trailer, and tether scores how far the change strayed from what was asked.
3. **Stop bad patterns from spreading.** A registry names approved patterns to copy
   and banned patterns to stop. A ratchet records how many instances of each banned
   pattern exist, and that number can only go down.
4. **Gate the push.** Commits that drift past a threshold, add dependencies or
   banned patterns nobody asked for, or have no approved intent are blocked at
   `git push`. Overrides are allowed, and recorded in git so the whole team can
   see who overrode what and why.

Everything is local-first: git hooks plus a SQLite database in `.tether/`.

> Status: early. Intent review and locking, scope drift, the pattern registry and
> ratchet, overrides in git, and a Claude Code skill work today. Behavior drift and
> owner digests are designed in [DESIGN.md](DESIGN.md) but not built yet.

**Documentation:** [docs/](docs/README.md) has a getting-started guide, a
tutorial on an example repo, use cases, a testing guide and troubleshooting. To
see every feature run end to end in a throwaway repo: `examples/demo.sh`.

## Install

```bash
pipx install .          # or: pip install .
```

Requires Python 3.11+ and git.

## Quickstart

```bash
cd your-repo
tether init                         # creates .tether/ and installs git hooks

# An agent (or you) drafts the intent
tether intent draft --id int_retry \
  --goal "Add retry with backoff to the webhook sender" \
  --scope src/webhooks/ --scope "tests/**/*.py" \
  --non-goal "No new dependencies" \
  --acceptance "Retries on 5xx only" --acceptance "Gives up after 3 tries"

# You review it in your terminal: approve, edit or reject.
# Approving locks it and makes it active on this branch.
tether intent review int_retry

# Work as usual; commits get an Intent-Id trailer and are checked after commit
git commit -am "Add webhook retries"

tether status                       # open findings
tether check HEAD~3..HEAD           # re-check a range
git push                            # blocked if drift is over the threshold
TETHER_OVERRIDE="hotfix, intent to follow" git push   # recorded override
```

Agents can draft intents from YAML on stdin:

```bash
tether intent draft -f - <<'EOF'
goal: Add retry with backoff to the webhook sender
scope: [src/webhooks/, "tests/**/*.py"]
non_goals: [No new dependencies, No changes to the queue]
constraints: [Max 3 retries, Use the existing backoff util]
acceptance: [Retries on 5xx only, Gives up after 3 tries]
EOF
```

`tether intent review` shows the intent in plain language and points out weak
spots: a scope that covers a whole top-level folder or the whole repo, no
non-goals, acceptance checks too vague to verify. An intent with no scope or no
acceptance checks can't be approved at all.

Approving needs a person at a terminal. Without one (a script, or an agent's
shell), `review` only prints the intent and its weak spots, and `approve` refuses.
Scripts can pass `tether intent approve <id> --non-interactive`; the intent then
records `approved_via: non-interactive`, and `tether intent list` marks it
`locked*`, so approvals that skipped a person stay visible.

## Using it with Claude Code

```bash
tether skill install      # writes .claude/skills/tether-intent/SKILL.md
tether context            # writes .tether/AGENTS.md (see below)
```

Commit both. Then, in Claude Code:

```
/tether-intent add retry with backoff to the webhook sender
```

Claude reads the current intents and `.tether/AGENTS.md`, drafts a narrow intent,
checks it with `tether intent review`, and stops. You review it in your own
terminal. Only then does Claude write code, and afterwards it runs
`tether status` and reports what it finds. While the skill is active, Claude
Code blocks it from approving intents, switching the active intent, setting
`TETHER_OVERRIDE`, or using `--no-verify`.

## Patterns and the ratchet

Add patterns to `.tether/patterns.yaml`:

```yaml
patterns:
  - id: no-print
    status: banned
    regex: '^\s*print\('           # Python regex, matched per line
    paths: ["src/**/*.py"]          # optional globs; default is every file
    instead: "Use log() from src/log.py"
    example: src/log.py
    reason: "print() output is lost in production"
  - id: logger
    status: approved
    example: src/log.py
```

Then record today's counts and generate the agent guide:

```bash
tether ratchet --update    # baseline each banned pattern at its current count
tether context             # write .tether/AGENTS.md for your coding agent
git add .tether && git commit -m "Add pattern registry"
```

From then on:

- A commit that adds a banned pattern on net gets a `pattern_violation` finding.
  Moving existing code between files doesn't count.
- `git push` is blocked if a banned pattern's count is above its ratchet limit, if
  the pushed `ratchet.json` raises a limit, or if a banned pattern was removed or
  unbanned. Limits and bans come from what the remote already has, so a push can't
  loosen its own rules.
- After cleaning up, `tether ratchet --update` lowers the limits. It never raises
  them.
- Counts cover tracked files (committed, or staged with `git add`). New untracked
  files aren't counted, so limits match what's in git; `tether ratchet` and
  `tether patterns scan` list any untracked files that contain banned patterns.
- `.tether/AGENTS.md` lists approved examples to copy, banned patterns with their
  alternatives, and the files that still contain banned patterns, so agents don't
  copy them. Point your agent at it from `CLAUDE.md` or `AGENTS.md`.

## Overrides are shared

`TETHER_OVERRIDE="reason" git push` lets a blocked push through. tether records the
override in your local database and as a git note on each commit it let through
(`refs/notes/tether`), then pushes the notes to the same remote. Notes don't change
commits or history.

```bash
tether overrides            # overrides you have locally
tether overrides --fetch    # fetch everyone's from origin first
```

If two people push notes at the same time, tether merges them before pushing. Set
`share_overrides: false` to keep overrides local.

## Commands

| Command | What it does |
|---|---|
| `tether init [--no-hooks]` | Create `.tether/` and install `commit-msg`, `post-commit`, `pre-push` hooks. Existing hooks are kept as `<hook>.pre-tether` and run first. |
| `tether intent draft` | Draft an intent from flags or YAML (`-f file` or `-f -`). |
| `tether intent review <id> [--no-use]` | Show an intent and its weak spots, then approve, edit or reject it. Approving locks it and makes it active. |
| `tether intent approve <id> [--by NAME] [--no-use] [--non-interactive]` | Lock an intent without the review screen, and make it active. Needs a terminal unless `--non-interactive`, which is recorded. |
| `tether intent show <id>` / `list` | Print one intent / list all (`*` = active, `locked*` = approved non-interactively, `TAMPERED` = edited after locking). |
| `tether intent use <id>` | Make a locked intent the active one for the current branch. |
| `tether check [REV or A..B] [--strict]` | Measure scope drift and store a report. |
| `tether status` | Show open findings. |
| `tether resolve <finding-id>` | Mark a finding resolved. |
| `tether patterns list` | Show approved and banned patterns, with current counts and limits. |
| `tether patterns scan` | Show which files contain each banned pattern. |
| `tether ratchet [--update]` | Compare counts with limits; `--update` baselines new patterns and lowers limits. |
| `tether context` | Write `.tether/AGENTS.md` for coding agents. |
| `tether overrides [--fetch [REMOTE]]` | List overrides recorded in git notes. |
| `tether skill install [--force]` | Write the Claude Code skill to `.claude/skills/tether-intent/`. |

## What tether measures today

Scope drift, from 0.0 (matches the intent) to 1.0 (unrelated or unknown):

```
score = min(1, files_outside_scope / files_changed + 0.25 × new_dependencies)
```

| Finding | Severity |
|---|---|
| `out_of_scope`: a changed file isn't covered by the intent's scope | medium |
| `new_dependency`: a dependency was added to `requirements*.txt`, `pyproject.toml`, `package.json`, `go.mod` or `Cargo.toml` | high if the intent's non-goals or constraints mention dependencies, else medium |
| `missing_intent`, `unapproved_intent`, `unknown_intent`, `intent_tampered` | high (score 1.0) |
| `pattern_violation`: the commit adds a banned pattern on net | high (doesn't change the score) |

Version bumps aren't new dependencies: a name that appears in both the removed and
added lines is ignored. Merge commits are exempt, because the commits being merged
were already checked.

Scope entries and pattern paths can be exact paths, directories (`src/webhooks/`)
or globs, where `**` matches any number of directories (`tests/**/*.py` matches
`tests/a.py` and `tests/x/y/a.py`). Changes under `.tether/` never count as drift.

## Configuration

`.tether/config.yaml`:

```yaml
scope_threshold: 0.2        # pre-push blocks commits above this drift
require_intent: true        # pre-push blocks commits with no Intent-Id
block_on_dependencies: true # pre-push blocks commits that add dependencies
block_on_patterns: true     # pre-push blocks commits that add banned patterns
share_overrides: true       # overrides are pushed to the remote as git notes
```

Commit `.tether/` (intents, config, registry, ratchet, agent guide). `tether.db`
is git-ignored: it's your local history of reports and findings. Overrides are in
both `tether.db` and git notes.

Only pushes of branches are checked. Pushing a tag or notes skips the gate.

## Inspiration

tether borrows ideas from two of Wes McKinney's projects:
[roborev](https://github.com/kenn-io/roborev) (continuous background review of
every commit, with an agent fix loop) and
[agentsview](https://github.com/kenn-io/agentsview) (local-first SQLite indexing of
agent sessions). roborev knows what the code does and agentsview knows what was
asked. tether measures the gap between the two.

## Development

```bash
pip install -e ".[dev]"
pytest
```
