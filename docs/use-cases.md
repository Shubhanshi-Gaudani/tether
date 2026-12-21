# Use cases

Workflows for common situations. Each assumes tether is installed and
`tether init` has been run in the repo ([Getting started](getting-started.md)).

1. [Working with Claude Code](#1-working-with-claude-code)
2. [Working with other agents](#2-working-with-other-agents)
3. [Adding tether to an existing repo](#3-adding-tether-to-an-existing-repo)
4. [Cleaning up legacy code with the ratchet](#4-cleaning-up-legacy-code-with-the-ratchet)
5. [The agent went out of scope](#5-the-agent-went-out-of-scope)
6. [The task grew halfway through](#6-the-task-grew-halfway-through)
7. [Rejecting an intent](#7-rejecting-an-intent)
8. [Emergency hotfix](#8-emergency-hotfix)
9. [Rolling out to a team](#9-rolling-out-to-a-team)
10. [Report-only mode: measure first, block later](#10-report-only-mode-measure-first-block-later)
11. [Measuring drift for a report or a talk](#11-measuring-drift-for-a-report-or-a-talk)
12. [Feature branches and merges](#12-feature-branches-and-merges)

---

## 1. Working with Claude Code

**When:** you hand coding tasks to Claude Code and want to approve what it will
do before it writes anything.

**Set up once per repo:**

```bash
tether skill install      # .claude/skills/tether-intent/SKILL.md
tether context            # .tether/AGENTS.md, if you have a pattern registry
git add .claude .tether && git commit -m "Add tether skill"
```

**Each task:**

1. In Claude Code: `/tether-intent <what you want>`.
2. Claude drafts an intent, checks it with `tether intent review`, and stops.
3. In your own terminal: `tether intent review <id>`. Approve, edit or reject.
4. Tell Claude it's approved. It works inside the scope, commits, and runs
   `tether status`.
5. Before pushing: `tether check main..HEAD`.

**What the skill blocks:** while it runs, Claude Code denies the commands
`tether intent approve`, `tether intent use`, `TETHER_OVERRIDE=…`,
`git push --no-verify`, `git commit --no-verify`, and the terminal fakers
`script`, `expect` and `unbuffer`. These rules match the command text, so they
stop the obvious form, not a determined workaround such as `bash -c '…'`. Outside
the skill they don't apply at all. Treat them as guardrails, and keep reviewing
the intent files in each diff: that's where a self-approval would show.

## 2. Working with other agents

**When:** you use Codex, Cursor, Copilot or another agent that has no tether
skill.

tether's checks don't depend on the agent: the hooks run on every commit and
push, whoever made them. What you lose is the agent drafting the intent for you,
and the tool blocking.

1. Write the intent yourself, or ask the agent to write the YAML and run
   `tether intent draft -f -` with it. Tell it not to approve it.
2. `tether intent review <id>` in your terminal.
3. Point the agent at the rules. Most agents read `AGENTS.md` at the repo root,
   so add a line there: "Read `.tether/AGENTS.md` before writing code, and stay
   inside the active tether intent's scope."
4. Watch for `locked*` in `tether intent list`. It means something approved an
   intent with `--non-interactive` rather than a person in a terminal.

## 3. Adding tether to an existing repo

**When:** the repo has history and maybe unpushed work.

- tether only checks commits the remote doesn't have yet. Existing history isn't
  re-judged.
- Unpushed commits made **before** `tether init` have no `Intent-Id`, so your
  first push may be blocked for them. Either push them before installing tether,
  or push once with `TETHER_OVERRIDE="predates tether"`.
- Commit `.tether/` on its own first: commits that only change `.tether/` need no
  intent.
- Everyone else runs `tether init` after pulling, because hooks aren't shared
  through git.

```bash
git push                       # push existing work first, if you can
tether init
git add .tether && git commit -m "Add tether" && git push
```

Consider starting in [report-only mode](#10-report-only-mode-measure-first-block-later).

## 4. Cleaning up legacy code with the ratchet

**When:** old code has patterns you don't want copied, such as `print()`
debugging, bare `except:`, raw SQL or a deprecated client, and agents keep
copying them.

1. **Pick a few patterns**, each with a regex and an approved alternative, in
   `.tether/patterns.yaml`. Start with two or three that are unambiguous. Use
   `paths` so a pattern only applies where it should, for example
   `["src/**/*.py"]` and not tests.
2. **Check the regex** before baselining:
   ```bash
   tether patterns scan          # every match, by file
   ```
   If it matches lines it shouldn't, tighten the regex now. Every false match
   becomes part of the limit.
3. **Baseline and publish:**
   ```bash
   git add -A
   tether ratchet --update       # today's counts become the limits
   tether context                # refresh AGENTS.md's don't-copy list
   git add .tether && git commit -m "Ban print() and bare except" && git push
   ```
4. **Clean up in small steps.** Each cleanup is its own intent and commit. After
   each one:
   ```bash
   git add -A && tether ratchet --update && tether context
   git add .tether && git commit --amend --no-edit   # include the lower limits
   ```
5. **Track progress:** `tether patterns list` shows the count and limit for each
   pattern.

Once a limit is in the remote, nobody can push past it, and nobody can raise it
or unban the pattern in a push, without a recorded override.

## 5. The agent went out of scope

**When:** `tether status` shows `out_of_scope` findings, or the push is blocked
for drift.

Decide whether the extra change belongs in this task.

**It doesn't belong:** undo it in the same commit.

```bash
git checkout HEAD~1 -- src/billing/charge.py   # put the file back
git commit --amend --no-edit
tether check HEAD                              # drift back to 0
```

**It belongs, but in a separate change:** split it out. Undo it here as above,
then draft a new intent for it and make it a separate commit.

**It was needed for this task:** the scope was too narrow. Draft a new intent
that covers it (locked intents can't be changed), approve it, and re-tie the
commit to it. A plain `git commit --amend` keeps the old trailer, so swap it
explicitly:

```bash
tether intent draft -f new-intent.yaml   # wider scope, new id, e.g. int_retry_v2
tether intent review int_retry_v2
git commit --amend -m "$(git log -1 --format=%B | sed 's/^Intent-Id: int_retry$/Intent-Id: int_retry_v2/')"
tether check HEAD
```

Or run `git commit --amend` and edit the `Intent-Id:` line in your editor.

Then `tether resolve <finding id>` closes the old finding.

## 6. The task grew halfway through

**When:** partway through, you realize the change needs to touch more than the
intent allows.

Don't edit the locked intent: tether marks it `TAMPERED` and the push fails.
Instead:

1. Draft a new intent with the wider scope and a new id.
2. Review and approve it. It becomes the active intent, so new commits use it.
3. Commits already made under the old intent keep its trailer. If any of them
   drifted, re-tie them as in [use case 5](#5-the-agent-went-out-of-scope).

Asking for a new approval when scope grows is the point: you see the change in
scope rather than discovering it in the diff.

## 7. Rejecting an intent

**When:** the agent's draft is too broad, misunderstands the task, or skips a
non-goal you care about.

In `tether intent review <id>`, press **r** and give a reason:

```
[a]pprove, [e]dit, [r]eject, [q]uit? r
Reason (shown to the agent so it can redraft): scope should only be sender.py; don't touch tests yet
rejected int_retry: scope should only be sender.py; don't touch tests yet
```

The intent is now `rejected` and can't be approved. Tell the agent. It reads the
reason with `tether intent show <id>` and redrafts with the same id, which turns
it back into a draft. The `/tether-intent` skill does this automatically.

For a small fix, **e** (edit) is faster: change it yourself, then approve.

## 8. Emergency hotfix

**When:** production is down and there's no time to write an intent.

```bash
TETHER_OVERRIDE="hotfix for checkout outage, INC-482" git push
```

The push goes through. The override and its reason are recorded as a git note
on every commit in that push and shared with the remote. Afterwards:

```bash
tether overrides --fetch      # review recent overrides as a team
```

Make the reason specific, like an incident number or who agreed. "fix" tells
nobody anything later.

## 9. Rolling out to a team

1. One person sets it up and commits `.tether/` (config, and any registry,
   ratchet and skill).
2. Everyone else, after pulling:
   ```bash
   tether init                 # installs hooks; keeps any you already have
   ```
3. Agree on a few norms:
   - Approve intents with `tether intent review` in a terminal, not
     `--non-interactive`.
   - Overrides need a reason someone else could act on.
   - Changes to `.tether/patterns.yaml` and `ratchet.json` go through normal code
     review.
4. Review regularly:
   ```bash
   tether overrides --fetch    # who overrode what, and why
   tether intent list          # look for locked* (approved without a terminal)
   ```

Remember that hooks are local: someone can skip them with `--no-verify`. Until
tether has a CI mode, these norms are what make it stick.

## 10. Report-only mode: measure first, block later

**When:** you want to see how much drift there is before blocking anyone's push.

In `.tether/config.yaml`:

```yaml
scope_threshold: 1.0          # never block on drift score
require_intent: false         # don't block commits without an intent
block_on_dependencies: false
block_on_patterns: false
share_overrides: true
```

Every commit is still checked, and findings still show up in `tether status` and
`tether check`. Only the push gate relaxes. Two rules still block: commits whose
intent is tampered, unknown or not locked, and the ratchet rules for banned
patterns. With an empty registry, the ratchet rules don't apply.

Once you've seen the numbers, turn the settings back on one at a time.

## 11. Measuring drift for a report or a talk

**When:** you want numbers, for example "N agent commits checked, X% touched
files outside their scope."

Check the range you care about. This also stores the results:

```bash
tether check main~50..main
```

Then query the local database (`sqlite3` ships with macOS):

```bash
sqlite3 .tether/tether.db "
  SELECT COUNT(*) AS commits,
         SUM(scope_score > 0) AS drifted,
         ROUND(100.0 * SUM(scope_score > 0) / COUNT(*), 1) AS pct_drifted,
         ROUND(AVG(scope_score), 2) AS avg_drift
  FROM reports WHERE intent_id IS NOT NULL;"

sqlite3 .tether/tether.db "
  SELECT kind, COUNT(*) FROM findings GROUP BY kind ORDER BY 2 DESC;"
```

No `sqlite3` command? Python has it built in:

```bash
python3 -c "import sqlite3; print(sqlite3.connect('.tether/tether.db').execute('SELECT COUNT(*), SUM(scope_score > 0), ROUND(AVG(scope_score), 2) FROM reports WHERE intent_id IS NOT NULL').fetchone())"
```

`reports` has one row per checked commit (`scope_score`, `files_changed`,
`intent_id`). `findings` has one row per finding (`kind`, `severity`, `path`,
`rule`).

For comparable numbers, measure commits made under intents
(`intent_id IS NOT NULL`), and note how many intents were approved
`--non-interactive`.

## 12. Feature branches and merges

- Active intents are **per branch**. After `git checkout -b feature`, approve or
  `tether intent use` an intent on that branch, or its commits get no trailer.
- Merge commits get no trailer and aren't checked. The commits being merged were
  checked when they were made.
- Rebasing rewrites commits but keeps their messages, so trailers survive.
- `tether check main..feature` checks everything on a branch before you open a
  PR.
