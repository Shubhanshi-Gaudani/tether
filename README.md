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
3. **Gate the push.** Commits that drift past a threshold, add dependencies nobody
   asked for, or have no approved intent are blocked at `git push`, with an
   override that records who overrode it and why.

Everything is local-first: git hooks plus a SQLite database in `.tether/`.

> Status: early. Intent locking and deterministic scope drift work today.
> Behavior drift, the pattern registry and ratchet, and owner digests are designed
> in [DESIGN.md](DESIGN.md) but not built yet.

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

# You review and lock it, and make it active on this branch
tether intent approve int_retry --use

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

If an intent is too vague to check (no scope or no acceptance checks), `approve`
refuses and asks a clarifying question instead.

## Commands

| Command | What it does |
|---|---|
| `tether init [--no-hooks]` | Create `.tether/` and install `commit-msg`, `post-commit`, `pre-push` hooks. Existing hooks are kept as `<hook>.pre-tether` and run first. |
| `tether intent draft` | Draft an intent from flags or YAML (`-f file` or `-f -`). |
| `tether intent approve <id> [--by NAME] [--use]` | Validate and lock an intent with a sha256 hash. |
| `tether intent show <id>` / `list` | Print one intent / list all (`*` = active, `TAMPERED` = edited after locking). |
| `tether intent use <id>` | Make a locked intent the active one for the current branch. |
| `tether check [REV or A..B] [--strict]` | Measure scope drift and store a report. |
| `tether status` | Show open findings. |
| `tether resolve <finding-id>` | Mark a finding resolved. |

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

Scope entries can be exact paths, directories (`src/webhooks/`) or globs
(`tests/**/*.py`). Changes under `.tether/` never count as drift.

## Configuration

`.tether/config.yaml`:

```yaml
scope_threshold: 0.2        # pre-push blocks commits above this drift
require_intent: true        # pre-push blocks commits with no Intent-Id
block_on_dependencies: true # pre-push blocks commits that add dependencies
```

Commit `.tether/` (intents, config, registry). `tether.db` is git-ignored: it's
your local history of reports, findings and overrides.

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
