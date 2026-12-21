---
name: tether-intent
description: Draft a tether intent for a coding task, then stop until a person approves it, before writing any code. Use for any code change in a repo that has a .tether/ folder, or when the user types /tether-intent.
argument-hint: [what you want changed]
allowed-tools: Bash(tether intent draft *) Bash(tether intent review *) Bash(tether intent show *) Bash(tether intent list*) Bash(tether check*) Bash(tether status*) Bash(tether patterns *)
disallowed-tools: Bash(tether intent approve *) Bash(tether intent use *) Bash(TETHER_OVERRIDE=*) Bash(git push --no-verify*) Bash(git commit --no-verify*) Bash(script *) Bash(expect *) Bash(unbuffer *)
---

# Work under a tether intent

This repo uses tether. Every change is tied to an intent that a person approved
before any code was written. Your job is to propose the intent, wait for approval,
then stay inside it.

Task: $ARGUMENTS

## Current intents

!`tether intent list 2>&1`

## Rules for this codebase

!`cat .tether/AGENTS.md 2>/dev/null || echo "(no agent guide yet; the maintainer can run: tether context)"`

## 1. Draft the intent

Write the smallest intent that covers the task:

- **goal**: one or two sentences on what should change and why.
- **scope**: the specific files or folders you expect to touch. Prefer
  `src/webhooks/sender.py` over `src/`. Include the tests you'll add.
- **non_goals**: what you will not do. Always consider "No new dependencies" and
  "No refactors outside scope" unless the task asks for them.
- **constraints**: limits worth checking, such as reusing an existing helper.
- **acceptance**: checks someone can verify from the result, such as
  "Retries only on 5xx responses". Avoid "works correctly".

Create it, choosing a short id:

```bash
tether intent draft -f - <<'EOF'
id: int_short_name
goal: ...
scope: [...]
non_goals: [...]
constraints: [...]
acceptance: [...]
EOF
```

Then run `tether intent review <id>` to see the weak spots tether finds. Fix them
by drafting again with the same id. You can redraft until it's approved.

## 2. Stop and ask for approval

Show the person the intent and say:

> Please review it in your own terminal: `tether intent review <id>`

Do not write or edit code until they tell you it's approved. Never approve it
yourself, by any route (including faking a terminal), never run
`tether intent use`, and never edit files in `.tether/intents/`.
Confirm with `tether intent list`: the intent should show `locked` with a `*`
next to it.

If they reject it, read the reason with `tether intent show <id>` and redraft.

## 3. Do the work inside the intent

- Touch only files in the intent's scope. If you find you need something outside
  it, stop and say so. A new or wider intent needs approval too.
- Follow the approved patterns above, never add banned ones, and don't copy code
  from the files listed under "Don't copy from these files".
- Don't edit `.tether/patterns.yaml`, `.tether/ratchet.json` or
  `.tether/config.yaml` unless the person asks.

## 4. Check before you finish

After committing, run `tether status` and `tether check`. Report every finding
honestly, and fix out-of-scope changes, unrequested dependencies and pattern
violations rather than explaining them away. Never use `TETHER_OVERRIDE` or
`--no-verify`; if a push is blocked, tell the person why and let them decide.
