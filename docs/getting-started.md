# Getting started

## Requirements

- Python 3.11 or newer (`python3 --version`)
- git 2.28 or newer (`git --version`)
- macOS or Linux. Windows hasn't been tested.

## Install

From a copy of the tether repo, into a virtual environment:

```bash
cd ~/Documents/repos/tether
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
tether --version        # tether 0.1.0
```

`-e` (editable) means changes to tether's code take effect without reinstalling.
`[dev]` adds pytest, for running tether's own tests.

In every new terminal where you use tether, activate the venv first:

```bash
source ~/Documents/repos/tether/.venv/bin/activate
```

Keep the `.venv` folder where it is. The git hooks tether installs in other repos
call that venv's Python by its full path. If you delete or move it, run
`tether init` again in those repos.

pipx works too (`pipx install -e ~/Documents/repos/tether`) and puts `tether` on
your PATH without activating anything.

## Check it works

```bash
python -m pytest -q          # from the tether repo: 75 passed
examples/demo.sh             # runs every feature on a throwaway example repo
```

The demo takes about 20 seconds and touches nothing outside a new temp folder.
The [tutorial](tutorial.md) explains each step it runs.

## Five minutes on your own repo

Try this on a personal or throwaway repo first, not a shared one.

```bash
cd ~/path/to/your-repo
tether init                                  # creates .tether/ and installs hooks
git add .tether && git commit -m "Add tether"

# Describe the change before anyone writes it.
tether intent draft --id int_first \
  --goal "Add input validation to the signup form" \
  --scope src/signup/form.py --scope tests/test_signup.py \
  --non-goal "No new dependencies" \
  --acceptance "Rejects emails without an @"

tether intent review int_first               # read it, then press a to approve
```

Now make the change yourself, or have your coding agent make it, and commit as
usual. Then:

```bash
git log -1                # the message ends with: Intent-Id: int_first
tether status             # open findings, if the commit drifted
tether check main..HEAD   # drift for every commit on your branch
```

When you push, tether blocks commits that drifted too far, added dependencies or
banned patterns nobody asked for, or have no approved intent. See
[Concepts](concepts.md#the-push-gate) for the exact rules.

## With Claude Code

```bash
tether skill install   # writes .claude/skills/tether-intent/SKILL.md
tether context         # writes .tether/AGENTS.md
git add .claude .tether && git commit -m "Add tether skill and agent guide"
```

In Claude Code:

```
/tether-intent add input validation to the signup form
```

Claude drafts the intent and stops. You run `tether intent review <id>` in your
own terminal and approve it. Then Claude writes the code. Details in
[Use cases](use-cases.md#1-working-with-claude-code).

## Removing tether from a repo

```bash
rm .git/hooks/commit-msg .git/hooks/post-commit .git/hooks/pre-push
```

If tether found existing hooks when it was installed, it kept them as
`<hook>.pre-tether`. Rename those back:

```bash
for h in .git/hooks/*.pre-tether; do [ -e "$h" ] && mv "$h" "${h%.pre-tether}"; done
```

Then delete `.tether/` if you don't want its history.
