# Troubleshooting

## Install and setup

**`tether: command not found`**
The venv isn't active in this terminal:
`source ~/Documents/repos/tether/.venv/bin/activate`. Or install with pipx so
`tether` is always on your PATH.

**Commits or pushes fail with "No such file or directory" pointing to a Python
path**
The hooks call the Python that ran `tether init`, by its full path. If you moved
or deleted that venv, activate the new one and run `tether init` again in the
repo.

**My hooks don't run at all**
Check `git config core.hooksPath`. tether installs into whatever that points to
(for example `.husky`), but if it changed after `tether init`, run
`tether init` again. Also check the hook files are executable:
`ls -l .git/hooks/pre-push`.

**I already had a `pre-push` (or other) hook**
tether keeps it as `pre-push.pre-tether` and runs it first. If yours fails, the
push stops there, before tether's checks.

## Intents

**"intent is too vague to lock"**
It needs a goal, at least one scope entry and at least one acceptance check.
Redraft with the same id.

**"approving an intent needs a person at a terminal"**
You ran `approve` from a script, an agent, or with input redirected. Run
`tether intent review <id>` in a normal terminal. For scripts, pass
`--non-interactive`; the intent records it and the list shows `locked*`.

**`TAMPERED` in `tether intent list`**
The locked intent's file was edited after approval: its content, its approval
details (`approved_by`, `approved_at`, `approved_via`), or a hash.
`tether intent show <id>` says which. Restore it from git
(`git checkout -- .tether/intents/<id>.yaml`), or draft a new intent with a new
id.

**"it has no approval hash"**
The intent was locked by a version of tether from before approval details were
hashed, or the `approval_hash` line was removed. Draft and approve it again under
a new id.

**"tether: no active intent for branch …"**
The commit got no `Intent-Id`. Set one with `tether intent review <id>` or
`tether intent use <id>`. You'll also see this harmless warning on commits that
only change `.tether/`, which don't need an intent.

**I switched branches and commits stopped getting a trailer**
Active intents are per branch. Run `tether intent use <id>` on the new branch.

**`git commit --amend` didn't change the `Intent-Id`**
tether never replaces an existing trailer. Edit it yourself:
`git commit --amend` and change the `Intent-Id:` line. See
[use case 5](use-cases.md#5-the-agent-went-out-of-scope).

## The push gate

**Push blocked for commits from before I installed tether**
They have no `Intent-Id`. Push once with
`TETHER_OVERRIDE="predates tether"`, or see
[use case 3](use-cases.md#3-adding-tether-to-an-existing-repo).

**I fixed the problem in a new commit, but the push is still blocked**
tether checks every commit in the push, not just the last one. Fix the commit
that has the problem: `git commit --amend` if it's the latest, otherwise
`git rebase -i` and edit it.

**"scope drift 0.25 is above threshold 0.20" for a file that is in scope**
That's a new dependency: each one adds 0.25. `tether check HEAD` shows the
`new_dependency` finding.

**"ratchet: '…' count is N, above the ratchet limit of M"**
Somewhere in the repo there are more instances of a banned pattern than the
limit allows. `tether patterns scan` shows where. Remove the new ones.

**"ratchet.json raises the limit" or "was removed or unbanned"**
The push loosens the rules, which a push can't do on its own. If a person really
decided to change them, push with an override and a reason.

**"couldn't share the override with 'origin'"**
The override is recorded locally, but the notes push failed, usually because of
network or permissions. Push them later:
`git push origin refs/notes/tether`.

**I need to push right now**
`TETHER_OVERRIDE="<reason>" git push`. It's recorded.
`git push --no-verify` also skips tether, without recording anything; avoid it.

## Patterns

**`tether ratchet --update` baselined a lower count than I expected**
It only counts tracked files. `git add` new files first. Untracked files with
banned patterns are listed under "note:" in the output.

**A banned pattern matches lines it shouldn't**
Tighten the regex, or use `paths` to limit where it applies. Then run
`tether patterns scan` to check, and `tether ratchet --update` to re-baseline.
Re-baselining can only lower limits, so if the old regex undercounted, the new
counts may be over the limit. In that case clean up, or push the registry change
with an override.

**"patterns.yaml is invalid"**
The message names the pattern and the problem. Common causes: a banned pattern
with no `regex`, a duplicate `id`, or a regex that doesn't compile. In YAML,
single-quote regexes: `regex: '^\s*print\('`.

## Overrides

**`tether overrides` shows nothing, but a teammate overrode something**
Fetch first: `tether overrides --fetch`.

**Where are overrides stored?**
Locally in `.tether/tether.db`, and as git notes under `refs/notes/tether`,
shared with the remote. `git log --notes=tether` shows them next to commits.

## Running the demo

**The demo fails at the first step**
Activate tether's venv first. The demo needs `tether` on your PATH and git 2.28
or newer.

**`examples/verify-demo.sh` fails after I changed tether**
If you changed output on purpose, run `examples/verify-demo.sh --update` and
review `git diff examples/demo-expected-output.txt`. Otherwise the diff shows
what broke, and the demo folder is kept for you to look at.
