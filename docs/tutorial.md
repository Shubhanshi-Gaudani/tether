# Tutorial: every feature on an example repo

This walks through `examples/demo.sh` part by part. The script builds the
example service `examples/webhook-service` in a throwaway folder, with a local
"remote" (a bare git repo standing in for GitHub) and later a teammate's clone,
and runs every tether feature against it.

The service is a made-up webhook sender with three parts that matter:

| File | Role in the tutorial |
|---|---|
| `src/webhooks/sender.py` | where most changes happen |
| `src/log.py` | the approved logger agents should copy |
| `src/billing/charge.py` | legacy code with `print()` and a bare `except:` |
| `requirements.txt` | one pinned dependency |

## Run it

```bash
cd ~/Documents/repos/tether
source .venv/bin/activate
examples/demo.sh                 # everything, about 20 seconds
examples/demo.sh --pause         # stop after each command
examples/demo.sh --interactive   # you approve each intent yourself
examples/demo.sh --dir ~/tether-demo   # keep the demo somewhere you choose
```

`--interactive` is the closest to real use: at each approval the script runs
`tether intent review` and waits for you. Without it, the script approves with
`--non-interactive`, which is why those intents show as `locked*` below.

The output shown here comes from a real run, trimmed. Your commit hashes,
timestamps and paths will differ. The full transcript, with those replaced by
placeholders, is `examples/demo-expected-output.txt`.

---

## Part 1: set up

```
$ tether init
tether initialized in /tmp/demo-run/webhook-service/.tether
  hooks installed: commit-msg, post-commit, pre-push
$ ls .tether
config.yaml  intents  owners.yaml  patterns.yaml  ratchet.json  tether.db
```

`tether init` creates `.tether/` and installs three git hooks:

- **commit-msg** adds the active intent to each commit message.
- **post-commit** checks each commit for drift.
- **pre-push** is the gate.

Running `init` again is safe. If you already have hooks, tether keeps them and
runs them first.

```
$ git add .tether && git commit -q -m 'Add tether' && git push -q origin main && echo pushed
tether: no active intent for branch 'main'. Run `tether intent use <id>` so commits are tied to an intent.
pushed
```

The warning is harmless here. Commits that only change `.tether/` don't need an
intent, so the push goes through.

## Part 2: intents

### A vague intent can't be approved

```
$ tether intent draft --id int_vague --goal 'Improve webhooks'
drafted int_vague at .tether/intents/int_vague.yaml
before this can be approved:
  - Which files or directories is this change allowed to touch? (scope is empty)
  - How will we know it's done? List at least one acceptance check. (acceptance is empty)
$ tether intent approve int_vague --non-interactive
tether: intent is too vague to lock:
  ...
```

With no scope and no acceptance checks, there's nothing to check the code
against, so tether asks questions instead of locking it. Narrowing the request
is the cheapest place to prevent drift.

### Review shows the weak spots

The demo drafts an intent from a YAML file, the way an agent would:

```yaml
id: int_retry
goal: Add retry with backoff to the webhook sender
scope: [src/]
acceptance: [works correctly]
```

```
$ tether intent review int_retry
Intent int_retry (draft)

Goal: Add retry with backoff to the webhook sender

May touch (scope):
  - src/
Must not (non-goals):
  (none)
Constraints:
  (none)
Done when (acceptance):
  - works correctly

  [!] Scope 'src/' is a whole top-level folder. Can it be narrower?
  [!] No non-goals. Say what must not change, for example new dependencies, shared modules or refactors.
  [!] Acceptance check 'works correctly' is vague. Could someone verify it from the result?
  [i] No constraints. Add limits worth checking, like a max retry count or an existing util to reuse.

To approve, a person runs `tether intent review int_retry` in their own terminal.
```

This intent *could* be approved, since it has a scope and an acceptance check,
but it wouldn't catch much: any change under `src/` counts as in scope. `[!]`
marks a weak spot; `[i]` is a suggestion.

The script ran this without a terminal, so `review` only showed the intent. An
agent sees exactly this, which lets it fix its own draft before asking you.

### Redraft, then approve

Drafts can be redrafted with the same id until they're approved:

```yaml
id: int_retry
goal: Add retry with backoff to the webhook sender
scope:
  - src/webhooks/sender.py
  - tests/test_sender.py
non_goals:
  - No new dependencies
  - No changes to billing
constraints:
  - At most 3 attempts
acceptance:
  - Retries only on 5xx responses
  - Gives up after 3 attempts
```

`review` now says `No weak spots found.`

**In your own terminal**, `tether intent review int_retry` ends with a prompt:

```
[a]pprove, [e]dit, [r]eject, [q]uit? a
locked int_retry (sha256:aa7452b2…) approved by Alex Dev
active intent for 'main' is now int_retry
```

- **e** opens the intent in your editor, then shows it again.
- **r** asks for a reason. The intent becomes `rejected`, and the agent can read
  the reason with `tether intent show int_retry` and redraft.
- **q** leaves it as a draft.

The demo, running without a terminal, approves with `--non-interactive`
instead. That's recorded on the intent, and the list marks it:

```
$ tether intent list
* int_retry      locked*   Add retry with backoff to the webhook sender
  int_vague      draft     Improve webhooks
locked* = approved with --non-interactive, not by a person at a terminal
```

`*` at the start marks the active intent.

## Part 3: scope drift

### An in-scope commit

The demo changes `sender.py` to retry on 5xx responses and commits:

```
$ git log -1 --format=%B
Retry webhook sends on 5xx

Intent-Id: int_retry

$ tether check HEAD
5fa86d42  Retry webhook sends on 5xx
  intent: int_retry   files: 1   scope drift: 0.00
```

The commit-msg hook added the trailer. The only changed file is in scope, so
drift is 0.

### A commit that wanders out of scope

Now the demo also touches `src/billing/charge.py`, which isn't in the scope:

```
$ git add -A && git commit -q -m 'Tweak log text'
tether: 1 finding(s) on 7fb99c2b (scope drift 0.50). Run `tether status`.
$ tether status
active intent: int_retry
1 open finding(s):
  #1 7fb99c2b [medium] out_of_scope: src/billing/charge.py file is outside the intent's scope
```

One of two files is out of scope, so drift is 0.50. The commit still happened:
tether never blocks commits, only pushes.

Once a finding is handled, for example after reverting that change or agreeing
it was fine, close it:

```
$ tether resolve 1
resolved finding #1
```

(The demo then drops that commit with `git reset --hard HEAD~1`, so the rest of
the run starts clean.)

## Part 4: dependencies

A new intent, `int_deps`, scopes `requirements.txt` and says "No new
dependencies".

```
$ printf 'requests==2.32.3\n' > requirements.txt && git commit -qam 'Bump requests' && tether check HEAD
fd3a68f6  Bump requests
  intent: int_deps   files: 1   scope drift: 0.00
```

A version bump is fine: `requests` is in both the removed and added lines.

```
$ printf 'requests==2.32.3\nhttpx==0.27.0\n' > requirements.txt && git commit -qam 'Add httpx' && tether check HEAD
7106fa22  Add httpx
  intent: int_deps   files: 1   scope drift: 0.25
  [high] new_dependency: requirements.txt adds dependency 'httpx'
```

`httpx` is new. The file is in scope, but each new dependency adds 0.25 to the
score. The finding is high severity because the intent's non-goals mention
dependencies.

## Part 5: the push gate and overrides

```
$ git push origin main
tether: push blocked:
  - 7106fa22: adds a dependency the intent didn't ask for
  - 7106fa22: scope drift 0.25 is above threshold 0.20
Fix the drift, or push with TETHER_OVERRIDE="<reason>" to override (the reason is recorded).
error: failed to push some refs to '/tmp/demo-run/remote.git'
```

Suppose the dependency was agreed with a teammate. Override, with a reason:

```
$ TETHER_OVERRIDE='httpx needed for the async client, agreed with Sam' git push -q origin main
tether: push allowed by override (httpx needed for the async client, agreed with Sam). Recorded in git notes and shared with 'origin'.
$ tether overrides
2026-12-17T19:03:19+00:00  Alex Dev: httpx needed for the async client, agreed with Sam
    3 commit(s): 44f97b47, 5fa86d42, 7106fa22
```

The override is attached to **every commit in the push**, three here, and pushed
to the remote as a git note, so the team can see it (Part 9).

## Part 6: tamper detection

The demo edits the locked `int_retry` file, widening its scope to `src/`:

```
$ tether intent list
* int_deps       locked*   Keep the requests library on a patched release
  int_retry      TAMPERED  Add retry with backoff to the webhook sender
$ tether intent show int_retry
tether: intent int_retry failed verification: its content was edited after it was locked (hash mismatch). Draft a new intent instead of editing a locked one.
```

The content no longer matches the hash taken at approval. The same happens if
someone edits who approved it, when, or how (`approved_by`, `approved_at`,
`approved_via`): those are covered by a second hash. Any commit that uses a
tampered intent fails the push gate. The right way to change a locked intent is
to draft a new one.

## Part 7: patterns and the ratchet

### Register patterns

The demo writes `.tether/patterns.yaml` with two banned patterns and one
approved one:

```yaml
patterns:
  - id: no-print
    status: banned
    regex: '^\s*print\('
    paths: ["src/**/*.py"]
    instead: "Use log() from src/log.py"
    example: src/log.py
    reason: "print() output is lost in production"
  - id: no-bare-except
    status: banned
    regex: '^\s*except\s*:'
    paths: ["src/**/*.py"]
    instead: "Catch a specific exception, e.g. except ValueError:"
    reason: "Bare except swallows real errors"
  - id: structured-logging
    status: approved
    example: src/log.py
    reason: "One JSON line per event"
```

### Baseline the ratchet

```
$ git add -A && tether ratchet --update
  no-bare-except         now    1   limit none   ok
  no-print               now    2   limit none   ok
baselined no-bare-except at 1
baselined no-print at 2
wrote .tether/ratchet.json. Commit it so the new limits apply to everyone.
$ tether patterns scan
no-print: 2 line(s) in 1 file(s)
     2  src/billing/charge.py
no-bare-except: 1 line(s) in 1 file(s)
     1  src/billing/charge.py
```

The legacy billing code has two `print()` calls and one bare `except:`. Those are
today's limits. The ratchet counts tracked files only, which is why the demo runs
`git add` first.

### Generate the agent guide

```
$ tether context
wrote .tether/AGENTS.md (1 approved, 2 banned, 1 file(s) marked don't-copy)
```

`.tether/AGENTS.md` now says:

```markdown
## Approved patterns: copy these

- **structured-logging**: follow `src/log.py`. One JSON line per event

## Banned patterns: never add these

- **no-print**: Use log() from src/log.py (see `src/log.py`). Why: print() output is lost in production
- **no-bare-except**: Catch a specific exception, e.g. except ValueError:. Why: Bare except swallows real errors

## Don't copy from these files

They still contain banned patterns. Use the approved examples above instead.

- `src/billing/charge.py` (no-print, no-bare-except)
```

This is what stops the spread: an agent looking for an example of error handling
is pointed away from `charge.py`.

### A commit that adds a banned pattern

With a new intent (`int_debug`), the demo adds a debug `print()` to `sender.py`:

```
$ git commit -qam 'Debug payload size'
tether: 1 finding(s) on 8cc833bb (scope drift 0.00). Run `tether status`.
$ git push origin main
tether: push blocked:
  - 8cc833bb: adds banned pattern(s): no-print
  - ratchet: 'no-print' count is 3, above the ratchet limit of 2
```

Two separate rules fire: the commit added a banned pattern, and the repo's total
went over the limit. Drift is still 0.00, because the file is in scope; pattern
violations are separate findings.

### Fix the commit itself

tether checks every commit in a push, so a later "remove the print" commit
wouldn't clear this one. Amend it instead:

```
$ git commit -q --amend --no-edit && tether check HEAD && git push -q origin main && echo pushed
ef07c80c  Debug payload size
  intent: int_debug   files: 1   scope drift: 0.00
pushed
```

### Moving legacy code isn't a violation

```
$ git mv src/billing/charge.py src/billing/payments.py && git commit -q -m 'Rename charge to payments' && tether check HEAD
27900dcf  Rename charge to payments
  intent: int_move   files: 2   scope drift: 0.00
```

The new file "adds" two `print()` lines, but the same commit removes them from
the old one, so the net change is zero.

### Cleaning up lowers the limits

The demo replaces the bare `except:` and one `print()` in billing with
`except ValueError:` and `log()`:

```
$ git add -A && tether ratchet --update
  no-bare-except         now    0   limit    1   ok
  no-print               now    1   limit    2   ok
lowered no-bare-except: 1 -> 0
lowered no-print: 2 -> 1
```

From now on, nobody can add a bare `except:` anywhere under `src/`, and at most
one `print()` remains.

### Loosening the rules in a push is blocked

```
$ git commit -q -m 'Loosen the ratchet' && git push origin main     # no-print limit edited to 10
tether: push blocked:
  - ratchet: ratchet.json raises the limit for 'no-print' from 1 to 10

$ git commit -q -m 'Allow print' && git push origin main            # no-print changed to approved
tether: push blocked:
  - ratchet: banned pattern 'no-print' was removed or unbanned in patterns.yaml
```

The push gate reads limits and bans from what the remote already has, not from
the commit being pushed, so an agent can't relax its own rules. If a person
really wants to change them, that takes an override, which is recorded.

## Part 8: branches and merges

```
$ git checkout -b configurable-timeout
$ tether intent approve int_timeout --non-interactive
active intent for 'configurable-timeout' is now int_timeout
$ git commit -qam 'Configurable timeout' && tether check HEAD
362791e8  Configurable timeout
  intent: int_timeout   files: 1   scope drift: 0.00
```

Active intents are per branch: a new branch has none until you set one.

```
$ git checkout main
$ git merge -q --no-ff --no-edit configurable-timeout && tether check HEAD && git push -q origin main && echo pushed
da466c1e  Merge branch 'configurable-timeout'
  intent: no intent   files: 0   scope drift: 0.00
pushed
```

Merge commits get no trailer and are exempt from checks, because the commits
being merged were already checked.

## Part 9: a teammate

Hooks live in `.git/hooks`, which isn't cloned, so a teammate runs `tether init`
once after cloning. `.tether/` comes with the repo.

```
$ git clone <remote> teammate && cd teammate && tether init
$ tether overrides
no overrides recorded
$ tether overrides --fetch
2026-12-17T19:03:19+00:00  Alex Dev: httpx needed for the async client, agreed with Sam
    3 commit(s): 44f97b47, 5fa86d42, 7106fa22
```

The teammate sees Alex's override after fetching. Then they push an empty
commit, which is blocked for having no intent, and override it:

```
$ TETHER_OVERRIDE='release prep, no code change' git push -q origin main
tether: push allowed by override (release prep, no code change). Recorded in git notes and shared with 'origin'.
```

Back in Alex's repo:

```
$ tether overrides --fetch
2026-12-17T19:03:24+00:00  Sam Lee: release prep, no code change
    1 commit(s): 3550b7e9
2026-12-17T19:03:19+00:00  Alex Dev: httpx needed for the async client, agreed with Sam
    3 commit(s): 44f97b47, 5fa86d42, 7106fa22
```

Both people's notes were merged on the remote.

## Part 10: Claude Code

```
$ tether skill install
wrote .claude/skills/tether-intent/SKILL.md
Commit it so everyone's Claude Code gets it. In Claude Code, run /tether-intent <task>.
While the skill runs, Claude can't approve intents, switch the active intent, override tether or skip hooks.
```

The demo stops here, because the next step needs Claude Code. In the demo repo
(or your own), open Claude Code and run:

```
/tether-intent add a max payload size to the webhook sender
```

What should happen:

1. Claude reads the current intents and `.tether/AGENTS.md`.
2. It drafts an intent, for example scoped to `src/webhooks/sender.py` and its
   test, and runs `tether intent review` to see the weak spots.
3. It stops and asks you to review it. Run `tether intent review <id>` in your
   own terminal and approve, edit or reject.
4. After you say it's approved, it writes the code within the scope, commits,
   and runs `tether status` to report any findings.

If Claude tries to run `tether intent approve`, set `TETHER_OVERRIDE`, or use
`--no-verify` while the skill is active, Claude Code blocks it.
[Testing](testing.md#the-claude-code-skill) has a checklist for this.

## Clean up

The demo prints where it built everything. Delete that folder when you're done:

```bash
rm -rf /tmp/tether-demo.XXXXXX    # the path the demo printed
```
